"""
fare_source.py
==============
The boundary between "our pipeline" and "somebody else's API".

WHY THIS FILE EXISTS AS A SEPARATE LAYER
----------------------------------------
The obvious way to write a collector is one script that knows the vendor's URL,
the vendor's JSON shape, and how to write our CSV, all mixed together. Don't.

This project's first choice of fare vendor was the Amadeus Self-Service API. It
was **decommissioned on 17 July 2026**, in the middle of the build, with no
replacement on the self-service tier. Everything written against it became
worthless in an afternoon.

So the vendor lives behind an adapter. `FareSource` defines what the pipeline
needs — "given a route and a date, return some fares" — and each vendor gets a
subclass that knows how to satisfy it. Swapping vendors means writing one new
subclass. The standardizer, the index maths and the dashboard never learn the
vendor's name.

If a judge asks about resilience, that is the answer, and it isn't theoretical:
it already happened once.

WHAT THIS FILE DELIBERATELY DOES NOT DO
---------------------------------------
It does not trust remembered API documentation. The response parser below is
marked UNVERIFIED because it was written from prior knowledge of this vendor's
response shape, not from a response we have actually seen. Run
`python -m src.probe_fare_api` first: it spends exactly one API call, saves the
raw reply, and tells you whether the parser understood it.

Once that saved reply exists, fixing the parser costs **zero** API calls
(`--offline`). On a free trial that property is worth more than clever code.
"""

from __future__ import annotations

import json
import os
import re
import time
from abc import ABC, abstractmethod
from datetime import date, datetime
from pathlib import Path

import requests

import config


# ---------------------------------------------------------------------------
# CREDENTIALS
# ---------------------------------------------------------------------------
# The key is read from the environment, or from a .env file in the project root.
# It is NEVER written into a source file. config.py is committed to git, and a
# key committed to git is a key you have to go and revoke.


def load_dotenv(path: Path | None = None) -> dict:
    """Read simple KEY=value pairs out of a .env file.

    We parse this by hand in fifteen lines rather than adding the python-dotenv
    package. One less dependency to install on a strange laptop the night before
    a demo, and the behaviour is obvious enough to explain in one sentence.

    Ignores blank lines and #comments. Strips surrounding quotes, because people
    naturally write KEY="value" and then wonder why the quotes are in their key.

    Returns:
        dict of everything found, or {} if there's no .env file at all.
    """
    path = path or (config.PROJECT_ROOT / ".env")

    if not path.exists():
        return {}

    values = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def get_api_key() -> str | None:
    """Find the fare API key, or return None.

    A real environment variable wins over the .env file. That ordering matters
    for deployment: a hosting platform injects secrets as environment variables,
    and you want those to override whatever stale value is sitting in a local
    file.
    """
    from_env = os.environ.get(config.FARE_API_KEY_ENV, "").strip()
    if from_env:
        return from_env

    from_file = load_dotenv().get(config.FARE_API_KEY_ENV, "").strip()
    return from_file or None


def mask_key(key: str) -> str:
    """Render a key safe to print: 'abcd...wxyz'.

    Every diagnostic message in this file goes through here. Logs get pasted
    into chat windows, screen-shared during demos, and committed to repos by
    accident. A masked key still lets you confirm *which* key was used, which is
    all a log needs to tell you.
    """
    if not key:
        return "(none)"
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:4]}...{key[-4:]}"


def credentials_help() -> str:
    """The message shown when there's no key. Actionable, not just an error."""
    return (
        f"No fare API key found.\n\n"
        f"Set it one of two ways:\n\n"
        f"  1. A file named .env in {config.PROJECT_ROOT}, containing:\n"
        f"         {config.FARE_API_KEY_ENV}=your_key_here\n\n"
        f"  2. Or an environment variable:\n"
        f"         Windows : set {config.FARE_API_KEY_ENV}=your_key_here\n"
        f"         mac/Linux: export {config.FARE_API_KEY_ENV}=your_key_here\n\n"
        f".env is already in .gitignore, so it cannot be committed by accident.\n"
        f"The pipeline runs fine without a key — it just has no live data to add."
    )


# ---------------------------------------------------------------------------
# THE CALL BUDGET — the thing that protects a free trial
# ---------------------------------------------------------------------------


class CallBudget:
    """Counts API calls across runs and refuses to overspend.

    WHY A PERSISTENT COUNTER AND NOT JUST A PER-RUN LIMIT:
    A free trial is normally a fixed *lifetime* number of calls. So the thing
    that kills you is not one greedy run — it's twenty reasonable ones while you
    rehearse the demo. A per-run cap cannot see that coming; only a counter that
    survives between runs can.

    The count lives in a small JSON file next to the data. Delete that file and
    the count resets, which is fine: it's a guard rail for honest mistakes, not
    a security control.
    """

    def __init__(self, path: Path, total_budget: int, per_run_cap: int):
        self.path = Path(path)
        self.total_budget = total_budget
        self.per_run_cap = per_run_cap
        self._state = self._load()

    def _load(self) -> dict:
        if not self.path.exists():
            return {"calls_made": 0, "first_call": None,
                    "last_call": None, "runs": []}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            # A corrupt counter must not stop the pipeline, but it must also not
            # silently reset to zero and hand back a full budget it can't
            # vouch for. Assume the worst: budget already spent.
            print(f"  ! Could not read {self.path.name}; assuming the budget is "
                  "spent. Delete that file if you're certain it's safe to.")
            return {"calls_made": self.total_budget, "first_call": None,
                    "last_call": None, "runs": []}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(self._state, indent=2), encoding="utf-8"
        )

    @property
    def spent(self) -> int:
        return int(self._state.get("calls_made", 0))

    @property
    def remaining(self) -> int:
        return max(0, self.total_budget - self.spent)

    def allowance_for_this_run(self) -> int:
        """How many calls this run may make: the smaller of the two caps."""
        return min(self.per_run_cap, self.remaining)

    def record(self, count: int = 1, note: str = "") -> None:
        """Bank calls as spent.

        Call this when a request is *attempted*, not when it succeeds. A request
        that comes back 401 or 429 still reached the vendor and, on most
        metered APIs, still counts. Counting optimistically is how you discover
        on demo day that the quota ran out a week ago.
        """
        now = datetime.now().isoformat(timespec="seconds")
        self._state["calls_made"] = self.spent + count
        self._state["last_call"] = now
        if not self._state.get("first_call"):
            self._state["first_call"] = now

        runs = self._state.setdefault("runs", [])
        runs.append({"at": now, "calls": count, "note": note})
        # Keep the tail only. This file is a guard rail, not an audit log, and
        # it should never grow without bound.
        self._state["runs"] = runs[-20:]

        self._save()

    def summary(self) -> str:
        return (f"{self.spent} of {self.total_budget} lifetime calls used, "
                f"{self.remaining} left")


# ---------------------------------------------------------------------------
# THE ADAPTER INTERFACE
# ---------------------------------------------------------------------------
# Every vendor subclass returns the SAME dict shape, so nothing downstream has
# to care who supplied the data:
#
#     {
#       "airline":   "6E",         # whatever the vendor calls the carrier
#       "flight_no": "6E-2134",
#       "price":     5299.0,       # a number, in `currency`
#       "currency":  "INR",
#       "stops":     0,
#     }
#
# Note this is the *raw* shape, not the clean one. Normalising airline spellings
# and converting currency is standardize.py's job, and it must stay there — the
# whole argument of the project is that one cleaning path handles every source.


class FareSource(ABC):
    """What the pipeline needs from a fare vendor. Nothing more."""

    name: str = "abstract"

    @abstractmethod
    def build_url(self, route_code: str, travel_date: date) -> str:
        """The request URL. Keep the key out of any version you print."""

    @abstractmethod
    def parse_offers(self, payload) -> list[dict]:
        """Turn the vendor's JSON into our list-of-dicts shape."""

    def fetch_raw(self, route_code: str, travel_date: date,
                  budget: CallBudget) -> tuple[object | None, str]:
        """Make one HTTP call. Returns (parsed_json_or_None, status_message).

        Shared by every vendor because retry policy, timeouts and budget
        accounting have nothing to do with which vendor you picked.
        """
        url = self.build_url(route_code, travel_date)

        for attempt in range(config.FARE_API_MAX_RETRIES + 1):
            # Banked before the request goes out, for the reason in
            # CallBudget.record: an attempt that fails may still be metered.
            budget.record(1, note=f"{self.name} {route_code} {travel_date}")

            try:
                response = requests.get(
                    url, timeout=config.FARE_API_TIMEOUT_SECONDS
                )
            except requests.RequestException as exc:
                return None, f"network error: {type(exc).__name__}: {exc}"

            if response.status_code == 200:
                try:
                    return response.json(), "ok"
                except ValueError:
                    return None, (
                        "HTTP 200 but the body isn't JSON. First 200 chars:\n"
                        f"    {response.text[:200]!r}"
                    )

            # 429 = rate limited, 5xx = their problem. Both are worth retrying.
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < config.FARE_API_MAX_RETRIES:
                    wait = config.FARE_API_SECONDS_BETWEEN_CALLS * (2 ** attempt)
                    print(f"    HTTP {response.status_code}, retrying in "
                          f"{wait:.0f}s...")
                    time.sleep(wait)
                    continue

            # Every other 4xx is OUR fault and retrying just burns quota:
            #   401/403 -> the key is wrong
            #   402     -> the trial is exhausted
            #   404     -> the URL shape is wrong (see build_url)
            return None, (
                f"HTTP {response.status_code}. Body (first 300 chars):\n"
                f"    {response.text[:300]}"
            )

        return None, "exhausted retries"

    def fetch(self, route_code: str, travel_date: date,
              budget: CallBudget) -> tuple[list[dict], str]:
        """Fetch and parse. Returns (offers, status_message)."""
        payload, status = self.fetch_raw(route_code, travel_date, budget)
        if payload is None:
            return [], status
        return self.parse_offers(payload), status


# ---------------------------------------------------------------------------
# FLIGHTAPI.IO
# ---------------------------------------------------------------------------


class FlightApiIoSource(FareSource):
    """Adapter for flightapi.io.

    !!! UNVERIFIED — READ BEFORE TRUSTING !!!
    Both the URL shape and the parser below were written from prior knowledge of
    this vendor, NOT from a response anybody has looked at. They are a starting
    hypothesis. `python -m src.probe_fare_api` exists precisely to test that
    hypothesis for the price of one API call.

    If the probe reports HTTP 404, the URL template is wrong — check the
    vendor's docs for the correct path segments and fix URL_TEMPLATE.
    If it reports HTTP 200 but zero offers parsed, the URL is right and the
    PARSER is wrong — the probe will have saved the real JSON, and the parser can
    then be fixed for free.
    """

    name = "flightapi"

    # This vendor puts its parameters in the URL path rather than in a query
    # string, so the order of segments matters and a wrong guess gives 404.
    URL_TEMPLATE = (
        "https://api.flightapi.io/onewaytrip/{key}/{origin}/{destination}/"
        "{travel_date}/1/0/0/Economy/{currency}"
    )

    def __init__(self, api_key: str):
        self.api_key = api_key

    def build_url(self, route_code: str, travel_date: date) -> str:
        origin, destination = route_code.split("-")
        return self.URL_TEMPLATE.format(
            key=self.api_key,
            origin=origin,
            destination=destination,
            travel_date=travel_date.strftime("%Y-%m-%d"),
            currency=config.FARE_API_CURRENCY,
        )

    def safe_url(self, route_code: str, travel_date: date) -> str:
        """The URL with the key masked, for printing."""
        return self.build_url(route_code, travel_date).replace(
            self.api_key, mask_key(self.api_key)
        )

    def parse_offers(self, payload) -> list[dict]:
        """Extract fares from the vendor's reply.

        The expected shape is the Skyscanner-style set of cross-referenced
        lists: `legs` point at `segments`, `itineraries` point at `legs` and
        carry the prices. So we build lookup tables first, then walk the
        itineraries.

        Every lookup is defensive (`.get`, `or []`) because a half-understood
        response should yield zero offers and a clear message, never a
        KeyError traceback that looks like a bug in the pipeline.
        """
        if not isinstance(payload, dict):
            return []

        segments = {
            str(seg.get("id")): seg
            for seg in (payload.get("segments") or [])
            if isinstance(seg, dict)
        }
        legs = {
            str(leg.get("id")): leg
            for leg in (payload.get("legs") or [])
            if isinstance(leg, dict)
        }
        carriers = {
            str(car.get("id")): car
            for car in (payload.get("carriers") or [])
            if isinstance(car, dict)
        }

        offers: list[dict] = []
        skipped_connections = 0

        for itinerary in (payload.get("itineraries") or []):
            if not isinstance(itinerary, dict):
                continue

            price, currency = self._extract_price(itinerary)
            if price is None:
                continue

            leg_ids = itinerary.get("leg_ids") or []
            # A one-way search should return exactly one leg per itinerary.
            if len(leg_ids) != 1:
                continue
            leg = legs.get(str(leg_ids[0]))
            if not leg:
                continue

            segment_ids = leg.get("segment_ids") or []

            # METHODOLOGY, not laziness: we keep NONSTOP flights only. A
            # Delhi-Mumbai routed via Bengaluru is a different product from a
            # direct Delhi-Mumbai — different duration, different convenience,
            # different price. Mixing them would make the index partly a measure
            # of how many connections happened to show up in the search results
            # that day. The simulated series is nonstop-only too, so this keeps
            # real and backfilled observations comparable.
            if len(segment_ids) != 1:
                skipped_connections += 1
                continue

            segment = segments.get(str(segment_ids[0])) or {}
            flight_no, airline = self._extract_flight(segment, carriers)
            if not flight_no:
                continue

            offers.append({
                "airline": airline or flight_no[:2],
                "flight_no": flight_no,
                "price": price,
                "currency": currency or config.FARE_API_CURRENCY,
                "stops": 0,
            })

        if skipped_connections:
            print(f"    (skipped {skipped_connections} connecting itineraries — "
                  "the index tracks nonstop fares only)")

        return offers

    @staticmethod
    def _extract_price(itinerary: dict) -> tuple[float | None, str | None]:
        """Find the cheapest price on an itinerary, whichever way it's nested.

        Vendors express this three or four different ways, so try the known ones
        in order rather than betting everything on one path.
        """
        candidates: list[tuple[float, str | None]] = []

        # Shape A: pricing_options -> [{price: {amount, currency}}]
        for option in (itinerary.get("pricing_options") or []):
            if not isinstance(option, dict):
                continue
            price_block = option.get("price")
            if isinstance(price_block, dict):
                amount = price_block.get("amount", price_block.get("total"))
                value = _as_float(amount)
                if value is not None:
                    candidates.append((value, price_block.get("currency")))

        # Shape B: price sitting directly on the itinerary.
        price_block = itinerary.get("price")
        if isinstance(price_block, dict):
            value = _as_float(price_block.get("amount", price_block.get("total")))
            if value is not None:
                candidates.append((value, price_block.get("currency")))
        else:
            value = _as_float(price_block)
            if value is not None:
                candidates.append((value, None))

        if not candidates:
            return None, None

        # Cheapest, to match the dedup rule standardize.py already applies.
        return min(candidates, key=lambda pair: pair[0])

    @staticmethod
    def _extract_flight(segment: dict,
                        carriers: dict) -> tuple[str | None, str | None]:
        """Get a '6E-2134' style flight number and the carrier code."""
        number = (segment.get("marketing_flight_number")
                  or segment.get("flight_number")
                  or segment.get("flightNumber")
                  or segment.get("operating_flight_number"))

        carrier_id = (segment.get("marketing_carrier_id")
                      or segment.get("operating_carrier_id")
                      or segment.get("carrier_id"))
        carrier = carriers.get(str(carrier_id)) or {}
        code = (carrier.get("display_code") or carrier.get("iata")
                or carrier.get("code") or carrier.get("name"))

        if not number:
            return None, code

        number = str(number).strip()
        code = str(code).strip() if code else None

        # Vendors variously return "2134", "6E2134" or "6E 2134". Normalise to
        # the "6E-2134" form the rest of the project uses, because the
        # deduplication step matches on flight_no and an inconsistent format
        # there would let the same physical flight through twice.
        if code and not number.upper().startswith(code.upper()):
            return f"{code}-{number}", code

        match = re.match(r"^([A-Z0-9]{2})[\s-]?(\d{1,4})$", number.upper())
        if match:
            return f"{match.group(1)}-{match.group(2)}", match.group(1)

        return number, code


def _as_float(value) -> float | None:
    """Best-effort number conversion. Returns None rather than raising.

    Handles the '5,299' and '₹5299' cases too, because APIs that promise numbers
    sometimes send strings.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        cleaned = re.sub(r"[^\d.]", "", value)
        if cleaned.count(".") <= 1 and cleaned not in ("", "."):
            try:
                return float(cleaned)
            except ValueError:
                return None
    return None


# ---------------------------------------------------------------------------
# THE FACTORY
# ---------------------------------------------------------------------------

PROVIDERS = {
    "flightapi": FlightApiIoSource,
}


def get_source(api_key: str | None = None,
               provider: str | None = None) -> FareSource:
    """Build the configured vendor adapter.

    Raises:
        RuntimeError: with actionable instructions when no key is available.
        ValueError: when config names a provider that doesn't exist.
    """
    provider = provider or config.FARE_API_PROVIDER

    if provider not in PROVIDERS:
        raise ValueError(
            f"Unknown FARE_API_PROVIDER {provider!r}. "
            f"Registered providers: {sorted(PROVIDERS)}.\n"
            "Adding one means writing a FareSource subclass in this file — the "
            "rest of the pipeline does not need to change."
        )

    key = api_key or get_api_key()
    if not key:
        raise RuntimeError(credentials_help())

    return PROVIDERS[provider](key)


def get_budget() -> CallBudget:
    """The shared call counter, configured from config.py."""
    return CallBudget(
        path=config.FARE_API_CALL_LOG_FILE,
        total_budget=config.FARE_API_TOTAL_CALL_BUDGET,
        per_run_cap=config.FARE_API_MAX_CALLS_PER_RUN,
    )


# ---------------------------------------------------------------------------
# DIAGNOSTICS — used by the probe script
# ---------------------------------------------------------------------------
# These do not parse anything. Their job is to help a human (or an AI reading
# the output) work out what the real response looks like, so the parser above
# can be corrected from evidence instead of from memory.


def describe_json(value, path: str = "$", depth: int = 0,
                  max_depth: int = 4, lines: list | None = None) -> list:
    """Summarise a JSON structure: paths, types, and sizes — not values.

    Printing a whole API response is useless (thousands of lines) and printing
    only the top-level keys is too little. What you actually need is the shape:
    which keys exist, which are lists, and how long those lists are.
    """
    lines = [] if lines is None else lines
    indent = "  " * depth

    if isinstance(value, dict):
        lines.append(f"{indent}{path}  (object, {len(value)} keys)")
        if depth < max_depth:
            for key in list(value)[:25]:
                describe_json(value[key], f"{path}.{key}", depth + 1,
                              max_depth, lines)
    elif isinstance(value, list):
        lines.append(f"{indent}{path}  (array, {len(value)} items)")
        if value and depth < max_depth:
            # One representative element is enough to learn the element shape.
            describe_json(value[0], f"{path}[0]", depth + 1, max_depth, lines)
    else:
        shown = repr(value)
        if len(shown) > 60:
            shown = shown[:57] + "..."
        lines.append(f"{indent}{path}  ({type(value).__name__}) = {shown}")

    return lines


FLIGHT_NO_RE = re.compile(r"^[A-Z0-9]{2}[\s-]?\d{1,4}$")
PRICE_KEY_RE = re.compile(r"price|amount|fare|total|cost", re.IGNORECASE)
FLIGHT_KEY_RE = re.compile(r"flight|number|carrier|airline", re.IGNORECASE)


def find_candidate_fields(value, path: str = "$",
                          found: dict | None = None) -> dict:
    """Hunt for the JSON paths that probably hold prices and flight numbers.

    This is a *suggestion engine*, not a parser. When the response shape turns
    out to differ from what parse_offers expects, this points at where the
    interesting numbers actually live, which turns "rewrite the parser by trial
    and error" into a single targeted edit.

    Returns:
        {"prices": [(path, value), ...], "flights": [(path, value), ...]}
    """
    found = found or {"prices": [], "flights": []}

    if isinstance(value, dict):
        for key, item in value.items():
            child = f"{path}.{key}"
            if isinstance(item, (int, float)) and not isinstance(item, bool):
                if PRICE_KEY_RE.search(key) and 100 <= float(item) <= 500000:
                    found["prices"].append((child, item))
            elif isinstance(item, str):
                if FLIGHT_NO_RE.match(item.strip().upper()):
                    found["flights"].append((child, item))
                elif FLIGHT_KEY_RE.search(key) and len(item) <= 30:
                    found["flights"].append((child, item))
            else:
                find_candidate_fields(item, child, found)

    elif isinstance(value, list):
        # Only the first two elements: a 500-item list of identical shapes
        # produces 500 identical hints, which is noise.
        for position, item in enumerate(value[:2]):
            find_candidate_fields(item, f"{path}[{position}]", found)

    return found
