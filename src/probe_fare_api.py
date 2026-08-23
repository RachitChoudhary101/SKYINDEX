"""
probe_fare_api.py
=================
Spend exactly ONE API call, then tell the truth about what came back.

WHY THIS SCRIPT EXISTS
----------------------
`src/fare_source.py` contains a parser written from prior knowledge of the
vendor's response format. Prior knowledge is not evidence. This script converts
one into the other for the price of a single call.

That matters more than usual here because the budget is a free trial. The
expensive mistake is not "the parser was wrong" — it's "the parser was wrong and
we discovered it after spending forty calls finding out". So:

    First run   : one call, saves the raw reply to disk.
    Every run after: --offline re-reads that file and re-runs the parser for FREE.

Fixing a parser against a saved response costs nothing and can be repeated all
afternoon. Never iterate against the live endpoint.

USAGE
-----
    python -m src.probe_fare_api                 # one live call on DEL-BOM
    python -m src.probe_fare_api --route DEL-BLR
    python -m src.probe_fare_api --offline       # re-parse the saved reply, free
    python -m src.probe_fare_api --show-url      # print the URL, no call at all
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta

import config
from src import fare_source


def print_header(title: str) -> None:
    print()
    print("=" * 70)
    print(title)
    print("=" * 70)


def save_response(payload, meta: dict) -> None:
    """Write the raw reply plus context to data/raw/_probe_response.json.

    The metadata matters as much as the body: six weeks from now, "which route
    and which date produced this?" is the first question you'll have, and the
    body alone often can't answer it.
    """
    config.ensure_dirs()
    document = {"_meta": meta, "response": payload}
    config.PROBE_RESPONSE_FILE.write_text(
        json.dumps(document, indent=2)[:5_000_000], encoding="utf-8"
    )
    size_kb = config.PROBE_RESPONSE_FILE.stat().st_size / 1024
    print(f"\n  Saved raw reply -> {config.PROBE_RESPONSE_FILE} ({size_kb:,.0f} KB)")
    print("  Re-parse it for free with:  python -m src.probe_fare_api --offline")


def load_saved_response():
    """Read back a previously saved reply. Returns (payload, meta)."""
    if not config.PROBE_RESPONSE_FILE.exists():
        print(f"  ! No saved reply at {config.PROBE_RESPONSE_FILE}")
        print("    Run once without --offline to fetch one (costs 1 API call).")
        return None, {}

    document = json.loads(
        config.PROBE_RESPONSE_FILE.read_text(encoding="utf-8")
    )
    # Tolerate a hand-pasted file that is just the raw body with no wrapper.
    if isinstance(document, dict) and "response" in document:
        return document["response"], document.get("_meta", {})
    return document, {}


def report_structure(payload) -> None:
    """Print the response's shape, so a human can see where the data lives."""
    print_header("RESPONSE STRUCTURE")
    print("  Paths, types and array lengths — not values.\n")
    for line in fare_source.describe_json(payload)[:70]:
        print("  " + line)


def report_candidates(payload) -> None:
    """Print guesses at where prices and flight numbers are hiding."""
    hints = fare_source.find_candidate_fields(payload)

    print_header("WHERE THE INTERESTING FIELDS PROBABLY ARE")

    if not hints["prices"] and not hints["flights"]:
        print("  Found nothing price-like or flight-like anywhere.")
        print("  That usually means the response is an error object rather than")
        print("  fare data. Read the structure above — there is often a")
        print("  'message' or 'error' key explaining what the vendor rejected.")
        return

    print(f"  Price-like numbers ({len(hints['prices'])} found):")
    for path, value in hints["prices"][:12]:
        print(f"    {path} = {value}")

    print(f"\n  Flight-like strings ({len(hints['flights'])} found):")
    for path, value in hints["flights"][:12]:
        print(f"    {path} = {value!r}")


def try_parser(source: fare_source.FareSource, payload) -> list[dict]:
    """Run the real parser and report honestly on whether it worked."""
    print_header("PARSER CHECK")

    try:
        offers = source.parse_offers(payload)
    except Exception as exc:                      # noqa: BLE001 - diagnostic
        print(f"  The parser raised {type(exc).__name__}: {exc}")
        print("  That's a bug in parse_offers(), not a problem with the data.")
        return []

    if not offers:
        print("  Parser returned 0 offers.")
        print()
        print("  If the HTTP call succeeded, the URL is RIGHT and the PARSER is")
        print("  WRONG — which is good news, because the saved reply above means")
        print("  fixing it costs no further API calls. Compare the real paths in")
        print("  the structure dump against what parse_offers() expects in")
        print("  src/fare_source.py.")
        return []

    print(f"  Parsed {len(offers)} nonstop offers. Sample:\n")
    print(f"    {'flight':<12} {'airline':<10} {'price':>12}  currency")
    print(f"    {'-' * 12} {'-' * 10} {'-' * 12}  --------")
    for offer in offers[:10]:
        print(f"    {offer['flight_no']:<12} {offer['airline']:<10} "
              f"{offer['price']:>12,.2f}  {offer['currency']}")

    prices = [o["price"] for o in offers]
    print(f"\n  Price range: {min(prices):,.0f} - {max(prices):,.0f} "
          f"{offers[0]['currency']}")

    currencies = {o["currency"] for o in offers}
    if currencies != {config.FARE_API_CURRENCY}:
        print(f"\n  ! Heads up: you asked for {config.FARE_API_CURRENCY} but got "
              f"{sorted(currencies)}.")
        print("    Some vendors ignore the currency parameter on trial tiers.")
        print("    standardize.py must convert these, or the index will treat a")
        print("    foreign-currency number as if it were rupees.")

    return offers


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Probe the fare API with a single call."
    )
    parser.add_argument("--route", default="DEL-BOM",
                        help="Route code from the CPI basket (default DEL-BOM).")
    parser.add_argument("--days-ahead", type=int, default=None,
                        help="Departure this many days out. Default: the "
                             "midpoint of the highest-weighted booking window.")
    parser.add_argument("--offline", action="store_true",
                        help="Re-parse the saved reply. Costs NO API calls.")
    parser.add_argument("--show-url", action="store_true",
                        help="Print the request URL (key masked) and exit.")
    args = parser.parse_args()

    if args.route not in config.ROUTES:
        print(f"! '{args.route}' is not in the CPI basket.")
        print(f"  Valid routes: {', '.join(config.ROUTES)}")
        return 1

    # Default depth: the midpoint of the window carrying the most booking
    # weight, so a single probe samples the most representative fare we have.
    days_ahead = args.days_ahead
    if days_ahead is None:
        days_ahead = config.probe_depths()[config.FARE_API_WINDOW_PRIORITY[0]]

    travel_date = date.today() + timedelta(days=days_ahead)

    print_header("FARE API PROBE")
    print(f"  Provider    : {config.FARE_API_PROVIDER}")
    print(f"  Route       : {args.route}")
    print(f"  Travel date : {travel_date} ({days_ahead} days ahead)")
    print(f"  Mode        : {'OFFLINE (no API call)' if args.offline else 'LIVE (1 API call)'}")

    # --- offline: re-parse a saved reply, no key or network needed ---
    if args.offline:
        payload, meta = load_saved_response()
        if payload is None:
            return 1
        if meta:
            print(f"\n  Saved reply is from {meta.get('fetched_at', '?')} "
                  f"({meta.get('route', '?')}, travel {meta.get('travel_date', '?')})")
            print(f"  HTTP status was {meta.get('status', '?')}")

        report_structure(payload)
        source_class = fare_source.PROVIDERS[config.FARE_API_PROVIDER]
        # A placeholder key: offline parsing never builds a URL.
        offers = try_parser(source_class("offline-no-key"), payload)
        if not offers:
            report_candidates(payload)
        return 0 if offers else 1

    # --- live: needs a key ---
    try:
        source = fare_source.get_source()
    except RuntimeError as exc:
        print()
        print(exc)
        return 1
    except ValueError as exc:
        print(f"\n! {exc}")
        return 1

    print(f"  API key     : {fare_source.mask_key(source.api_key)}")

    if args.show_url:
        print(f"\n  Request URL (key masked):")
        print(f"    {source.safe_url(args.route, travel_date)}")
        print("\n  No call was made. Drop --show-url to actually fetch.")
        return 0

    budget = fare_source.get_budget()
    print(f"  Budget      : {budget.summary()}")

    if budget.remaining < 1:
        print()
        print("  ! Lifetime call budget is spent, so nothing was sent.")
        print(f"    Counter file: {config.FARE_API_CALL_LOG_FILE}")
        print("    Raise config.FARE_API_TOTAL_CALL_BUDGET if your real quota is")
        print("    larger, or delete that file to reset the count.")
        return 1

    print(f"\n  Requesting {source.safe_url(args.route, travel_date)}")
    print("  (one call, and one only)")

    payload, status = source.fetch_raw(args.route, travel_date, budget)

    print(f"\n  Result: {status}")
    print(f"  Budget now: {budget.summary()}")

    if payload is None:
        print()
        print("  Nothing usable came back. Common causes, in order of")
        print("  likelihood:")
        print("    HTTP 401/403 - the key is wrong or not activated yet")
        print("    HTTP 402     - the free trial is exhausted")
        print("    HTTP 404     - the URL path shape is wrong. Check the")
        print("                   vendor's docs against URL_TEMPLATE in")
        print("                   src/fare_source.py and fix that one string.")
        print("    HTTP 429     - rate limited; wait and retry")
        return 1

    save_response(payload, {
        "fetched_at": date.today().isoformat(),
        "provider": config.FARE_API_PROVIDER,
        "route": args.route,
        "travel_date": travel_date.isoformat(),
        "days_ahead": days_ahead,
        "requested_currency": config.FARE_API_CURRENCY,
        "status": status,
    })

    report_structure(payload)
    offers = try_parser(source, payload)
    if not offers:
        report_candidates(payload)
        return 1

    print_header("VERDICT")
    print("  The URL shape and the parser are both correct.")
    print("  Collect the whole basket with:")
    print("      python -m src.collect_fares")
    return 0


if __name__ == "__main__":
    sys.exit(main())
