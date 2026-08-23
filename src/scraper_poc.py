"""
src/scraper_poc.py
==================
A live fare collector — proof that the pipeline works on REAL scraped data,
not only on the simulator.

WHAT THIS IS AND ISN'T
----------------------
This is a deliberately small, well-behaved, single-route collector. Its job is
to prove one claim: that a real web page can be fetched, parsed, and pushed
through the exact same standardization pipeline as everything else. It writes
into `data/raw/scraped_fares.csv` using the same schema as the simulator, so
`standardize.py` needs zero changes to accept it. That interchangeability IS the
architectural point.

What it deliberately does NOT do, and why you should say so out loud:

  * It does not defeat CAPTCHAs, rotate proxies, spoof browser fingerprints, or
    evade bot detection. Those are the actual barriers to scraping airline sites
    at scale, they take weeks, and working around them would be both fragile and
    inappropriate for a government statistics pipeline. A real MoSPI deployment
    would use negotiated data-sharing agreements or paid GDS/aggregator API
    access (Amadeus, Sabre, or direct airline feeds) — not adversarial scraping.
    Saying this shows judges you understand the problem rather than that you
    failed at it.

  * It does not run unless you explicitly ask it to. See "TWO MODES" below.

TWO MODES
---------
OFFLINE (default) — parses a bundled sample HTML page saved on disk. No network
request is made at all. This exists so the scraping component ALWAYS demos
successfully: you can show the parser correctly extracting flights, prices and
airlines from real HTML structure without depending on a live site, your
conference wifi, or a rate limit. Run it like this:

    python -m src.scraper_poc

LIVE — actually fetches a URL you supply, after checking robots.txt.

    python -m src.scraper_poc --live --url "https://example.com/fares" --route DEL-BOM

BEFORE YOU USE LIVE MODE, read the target site's robots.txt and Terms of
Service. This script checks robots.txt for you and refuses to fetch a
disallowed path, but robots.txt is not the same thing as legal permission, and
that judgement is yours to make.

Writes:  data/raw/scraped_fares.csv  (or nothing at all, on failure)
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import date, timedelta
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import pandas as pd

import config

# Identify yourself honestly. A real User-Agent string with a contact route is
# basic web citizenship: it lets a site operator tell your research crawler
# apart from an attack, and contact you instead of just blocking you. Pretending
# to be Chrome is exactly the kind of thing that gets whole IP ranges banned.
USER_AGENT = (
    "SIH-AirfareCPI-Research/1.0 "
    "(Smart India Hackathon academic project; contact: your-email@example.com)"
)

# Seconds to wait between requests. Slow on purpose. One request every three
# seconds is invisible to a commercial site's infrastructure; hammering it is
# both rude and the fastest way to get blocked.
POLITE_DELAY_SECONDS = 3.0

REQUEST_TIMEOUT_SECONDS = 20


# ---------------------------------------------------------------------------
# A SAMPLE PAGE FOR OFFLINE MODE
# ---------------------------------------------------------------------------
# Structurally representative of how OTA fare listings are actually marked up:
# a repeated card element per flight, with the airline, flight number and price
# in nested tags, and the price containing a currency symbol and a comma. Note
# the last card is deliberately malformed (missing price) so you can see the
# parser skip it instead of crashing.

SAMPLE_HTML = """
<html><body>
  <div class="flight-list">
    <div class="flight-card">
      <span class="airline-name">IndiGo</span>
      <span class="flight-number">6E-2134</span>
      <span class="depart">06:15</span>
      <div class="fare-wrapper"><span class="fare">&#8377;5,299</span></div>
    </div>
    <div class="flight-card">
      <span class="airline-name">Air India</span>
      <span class="flight-number">AI-865</span>
      <span class="depart">08:40</span>
      <div class="fare-wrapper"><span class="fare">&#8377;6,145</span></div>
    </div>
    <div class="flight-card">
      <span class="airline-name">Akasa Air</span>
      <span class="flight-number">QP-1102</span>
      <span class="depart">11:20</span>
      <div class="fare-wrapper"><span class="fare">&#8377;4,870</span></div>
    </div>
    <div class="flight-card">
      <span class="airline-name">SpiceJet</span>
      <span class="flight-number">SG-8169</span>
      <span class="depart">14:05</span>
      <div class="fare-wrapper"><span class="fare">&#8377;5,020</span></div>
    </div>
    <div class="flight-card">
      <span class="airline-name">Air India Express</span>
      <span class="flight-number">IX-1088</span>
      <span class="depart">19:30</span>
      <div class="fare-wrapper"><span class="fare">Sold out</span></div>
    </div>
  </div>
</body></html>
"""

# CSS selectors describing where the data lives in the page. Keeping these in a
# dict rather than hardcoding them inside the parser is what makes the scraper
# retargetable: point it at a different site and you edit this dict, not the
# logic. Every real scraper you maintain long-term ends up structured this way,
# because sites redesign and selectors are the only part that has to change.
SAMPLE_SELECTORS = {
    "card": ".flight-card",
    "airline": ".airline-name",
    "flight_no": ".flight-number",
    "price": ".fare",
}


# ---------------------------------------------------------------------------
# POLITENESS
# ---------------------------------------------------------------------------


def robots_allows(url: str) -> bool:
    """Ask the site's robots.txt whether we're allowed to fetch this path.

    robots.txt is a file at the root of a domain listing which paths automated
    clients may request. Honouring it is the minimum bar for ethical scraping,
    and checking it programmatically (rather than claiming you did) is a
    genuinely good detail to have in a government-data project.

    IMPORTANT CAVEAT to state honestly: robots.txt permission is not legal
    permission. A site can allow crawling in robots.txt while its Terms of
    Service forbid commercial reuse of the data. This function checks the former
    only. The latter is a human judgement.

    Returns:
        True if allowed (or if robots.txt can't be reached — the convention is
        to treat an unreachable robots.txt as permissive, though we warn).
    """
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"

    parser = RobotFileParser()
    parser.set_url(robots_url)

    try:
        parser.read()
    except Exception as error:
        print(f"  ! Could not read {robots_url} ({error}).")
        print("    Proceeding, but verify the site's Terms of Service yourself.")
        return True

    allowed = parser.can_fetch(USER_AGENT, url)
    print(f"  robots.txt check: {'ALLOWED' if allowed else 'DISALLOWED'} for {url}")
    return allowed


def fetch_page(url: str) -> str | None:
    """Fetch one page politely. Returns the HTML, or None on any failure.

    Note the import sits INSIDE the function. That's intentional: it means
    offline mode never needs `requests` installed at all, so the default demo
    path has one fewer thing that can break on a fresh machine.
    """
    try:
        import requests
    except ImportError:
        print("  ! The 'requests' library isn't installed.")
        print("    Install it with:  pip install requests")
        return None

    print(f"  Fetching {url}")
    print(f"  Waiting {POLITE_DELAY_SECONDS}s first (rate limiting)...")
    time.sleep(POLITE_DELAY_SECONDS)

    try:
        response = requests.get(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": "en-IN,en;q=0.9",
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        # raise_for_status() turns a 403/404/500 into an exception so we handle
        # all failures in one place rather than checking status codes by hand.
        response.raise_for_status()
        print(f"  Got {len(response.text):,} bytes (HTTP {response.status_code})")
        return response.text

    except Exception as error:
        # Catching broad Exception is usually poor practice, but here it's the
        # right call: this is a best-effort component whose failure must never
        # take the demo down with it. We report clearly and return None.
        print(f"  ! Fetch failed: {type(error).__name__}: {error}")
        return None


# ---------------------------------------------------------------------------
# PARSING
# ---------------------------------------------------------------------------

PRICE_PATTERN = re.compile(r"([\d,]+(?:\.\d+)?)")


def parse_fare_cards(html: str, selectors: dict) -> list[dict]:
    """Pull airline / flight number / price out of every flight card in the HTML.

    Args:
        html: the page source.
        selectors: CSS selectors — see SAMPLE_SELECTORS for the shape.

    Returns:
        A list of dicts, one per successfully parsed flight. Cards that are
        missing data are SKIPPED rather than guessed at: a scraper that silently
        invents values is far more dangerous than one that returns less data,
        because you can't see the damage in the output.
    """
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        print("  ! beautifulsoup4 isn't installed.")
        print("    Install it with:  pip install beautifulsoup4 lxml")
        return []

    # "html.parser" is Python's built-in parser — no extra dependency needed.
    # "lxml" is faster and more forgiving of broken markup; we prefer it when
    # available and fall back silently when it isn't.
    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:
        soup = BeautifulSoup(html, "html.parser")

    results = []
    cards = soup.select(selectors["card"])
    print(f"  Found {len(cards)} flight cards")

    for card in cards:
        # select_one() returns the first match, or None if there's no match —
        # which is why every access below is guarded.
        airline_tag = card.select_one(selectors["airline"])
        flight_tag = card.select_one(selectors["flight_no"])
        price_tag = card.select_one(selectors["price"])

        if not (airline_tag and flight_tag and price_tag):
            continue

        # get_text(strip=True) pulls the visible text out of the tag and trims
        # surrounding whitespace.
        price_text = price_tag.get_text(strip=True)
        match = PRICE_PATTERN.search(price_text)

        if not match:
            # This is the "Sold out" card in the sample. Correctly skipped.
            print(f"    - skipped {flight_tag.get_text(strip=True)}: "
                  f"no price in '{price_text}'")
            continue

        results.append({
            "airline": airline_tag.get_text(strip=True),
            "flight_no": flight_tag.get_text(strip=True),
            # We keep the price as the RAW string, symbols and commas intact.
            # It is not this module's job to clean it — standardize.py does that
            # for every source identically. Cleaning here would mean two
            # different cleaning implementations that can drift apart.
            "price": price_text,
        })

    return results


# ---------------------------------------------------------------------------
# OUTPUT
# ---------------------------------------------------------------------------


def to_raw_schema(
    fares: list[dict],
    route_code: str,
    travel_date: date,
    search_date: date,
    origin: str,
) -> pd.DataFrame:
    """Shape the scraped fares into the same columns the simulator produces.

    This function is the whole architectural argument of the project in fifteen
    lines. Because the scraper emits identical columns in an identical format,
    standardize.py cleans real scraped data and simulated data with exactly the
    same code. Adding a genuine new source costs you a config entry and a
    selector dict — not a new pipeline.

    We tag source as "cleartrip" so it inherits that source's declared date
    format from config.SOURCES. In production you'd add a proper entry per real
    source; this keeps the demo honest and working without special cases.

    Args:
        origin: MUST be "live_scrape" for a real network fetch, or
            "sample_html" when parsing the bundled fixture.

            This argument is not optional and has no default, deliberately.
            Provenance used to be implicit here, and the result was that
            fixture rows were indistinguishable from collected ones — the
            project claimed to include real fares when it included none. A
            required argument makes it impossible to add rows without stating,
            at the call site, whether they are real. See config.DATA_ORIGINS.
    """
    if origin not in config.DATA_ORIGINS:
        raise ValueError(
            f"Unknown data_origin {origin!r}. "
            f"Valid values: {sorted(config.DATA_ORIGINS)}"
        )

    source_name = "cleartrip"
    date_format = config.SOURCES[source_name]["quirks"]["date_format"]

    rows = [{
        "source": source_name,
        "search_date": search_date.strftime(date_format),
        "travel_date": travel_date.strftime(date_format),
        "route": route_code,
        "airline": fare["airline"],
        "flight_no": fare["flight_no"],
        "price": fare["price"],
        "data_origin": origin,
    } for fare in fares]

    return pd.DataFrame(rows)


def save(df: pd.DataFrame) -> None:
    """Append to the scraped-fares file, creating it if needed.

    Appending rather than overwriting means running the scraper daily builds up
    genuine collected history over time — which is exactly what a real
    continuous pipeline does.

    But appending blindly makes the operation non-idempotent: run it twice in one
    day and you've double-counted every flight. So we drop exact duplicates of
    (source, search_date, travel_date, flight_no) on write. Now the scraper is
    safe to re-run as many times as you like — which matters, because you WILL
    re-run it while rehearsing the demo.
    """
    config.ensure_dirs()

    if config.SCRAPED_FARES_FILE.exists():
        existing = pd.read_csv(config.SCRAPED_FARES_FILE, dtype=str)

        # Rows written before the data_origin column existed. Every one of them
        # came from an offline run — the scraper has no other way to have
        # produced them, because a --live run that reached a page would have been
        # a notable event. So label them as the fixture rows they are.
        #
        # We do NOT fall back to config.DEFAULT_DATA_ORIGIN ("simulated") here:
        # that would be a different lie. Guessing provenance is only acceptable
        # when the guess is both defensible and stated out loud, as below.
        if "data_origin" not in existing.columns:
            existing["data_origin"] = "sample_html"
            print(f"  (labelled {len(existing)} pre-existing rows as "
                  "data_origin='sample_html' — they predate provenance "
                  "tracking and were produced offline)")

        df = pd.concat([existing, df], ignore_index=True)

    before = len(df)
    df = df.drop_duplicates(
        subset=["source", "search_date", "travel_date", "flight_no"],
        keep="last",   # keep the most recent observation of that flight
    )
    if before != len(df):
        print(f"  (dropped {before - len(df)} re-scraped duplicate rows)")

    df.to_csv(config.SCRAPED_FARES_FILE, index=False)
    print(f"\n  Wrote {len(df)} total scraped rows -> {config.SCRAPED_FARES_FILE}")
    print("  Re-run 'python -m src.standardize' to fold these into the index.")


# ---------------------------------------------------------------------------
# ENTRY POINT
# ---------------------------------------------------------------------------


def main() -> int:
    """Run the collector. Returns a shell exit code: 0 = success, 1 = failure."""
    # argparse builds a proper command-line interface, including --help for free.
    parser = argparse.ArgumentParser(
        description="Live airfare collector (proof-of-concept)."
    )
    parser.add_argument(
        "--live", action="store_true",
        help="Actually hit the network. Without this, runs offline on sample HTML.",
    )
    parser.add_argument("--url", help="Target URL (required with --live).")
    parser.add_argument(
        "--route", default="DEL-BOM",
        help="Route code the page is showing, e.g. DEL-BOM.",
    )
    parser.add_argument(
        "--days-ahead", type=int, default=14,
        help="How far ahead the searched travel date is (default 14).",
    )
    args = parser.parse_args()

    search_date = date.today()
    travel_date = search_date + timedelta(days=args.days_ahead)

    print("=" * 66)
    print("LIVE FARE COLLECTOR (proof-of-concept)")
    print("=" * 66)
    print(f"  Mode        : {'LIVE NETWORK' if args.live else 'OFFLINE (sample HTML)'}")
    print(f"  Route       : {args.route}")
    print(f"  Travel date : {travel_date} ({args.days_ahead} days ahead)")
    print()

    if args.route not in config.ROUTES:
        print(f"  ! '{args.route}' is not in the CPI basket. Valid routes:")
        print(f"    {', '.join(config.ROUTES)}")
        return 1

    # --- get the HTML ---
    if args.live:
        if not args.url:
            print("  ! --live requires --url")
            return 1

        print("  Reminder: verify this site's Terms of Service permit automated")
        print("  collection. robots.txt permission is not legal permission.\n")

        if not robots_allows(args.url):
            print("\n  Refusing to fetch: robots.txt disallows this path.")
            print("  This is the correct outcome, not a bug.")
            return 1

        html = fetch_page(args.url)
        selectors = SAMPLE_SELECTORS   # retarget these for a real site

        if html is None:
            print("\n  Live collection failed. This is EXPECTED on most")
            print("  commercial airline and OTA sites: they use JavaScript")
            print("  rendering and bot detection that a simple HTTP GET cannot")
            print("  handle. The pipeline is unaffected — it runs on the")
            print("  simulated dataset. Try offline mode to see the parser work:")
            print("      python -m src.scraper_poc")
            return 1
    else:
        print("  Using bundled sample HTML — no network request made.")
        html = SAMPLE_HTML
        selectors = SAMPLE_SELECTORS

    # --- parse it ---
    print("\n  Parsing...")
    fares = parse_fare_cards(html, selectors)

    if not fares:
        print("\n  Parsed 0 fares. The selectors probably don't match this page.")
        print("  Update SAMPLE_SELECTORS to match the site's actual HTML.")
        return 1

    print(f"\n  Extracted {len(fares)} fares:")
    for fare in fares:
        print(f"    {fare['flight_no']:<10} {fare['airline']:<20} {fare['price']}")

    # --- save in the shared schema ---
    # The origin is derived from the mode we actually ran in, not from an
    # argument the caller could get wrong. Offline means the fares came from
    # SAMPLE_HTML, which means they are a parser fixture and not market prices —
    # and the CSV will say so.
    origin = "live_scrape" if args.live else "sample_html"
    df = to_raw_schema(fares, args.route, travel_date, search_date, origin)

    if origin == "sample_html":
        print()
        print("  NOTE: these rows are tagged data_origin='sample_html'.")
        print("  They prove the parser works. They are NOT collected fares, and")
        print("  the dashboard will not count them as real data. Only a --live")
        print("  run against a real page produces 'live_scrape'.")

    save(df)

    return 0


if __name__ == "__main__":
    # sys.exit() with the return code lets other tools (and run_pipeline.py)
    # detect whether this succeeded, which a bare print() would not.
    sys.exit(main())
