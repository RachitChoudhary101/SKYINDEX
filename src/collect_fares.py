"""
collect_fares.py
================
Collect real fares for the whole CPI basket and append them to
data/raw/live_fares.csv.

Run `python -m src.probe_fare_api` FIRST. This script assumes the URL shape and
the parser are already known to work; the probe is what establishes that, for one
call instead of eighteen.

HOW THE CALL BUDGET IS SPENT — the ordering matters
--------------------------------------------------
There are two ways to spend a small budget across 6 routes x 3 booking windows:

    breadth-first : every route at one depth   <- what we do
    depth-first   : one route at every depth

Breadth-first wins, and not by a little. The headline index is a weighted average
across routes, so a day with all six routes at one depth produces a genuine
(if single-window) headline reading. Depth-first gives you three lovely
observations of Delhi-Mumbai and nothing at all for the other 70% of the basket
by expenditure weight — which cannot be aggregated into anything.

So the loop is: all routes at the highest-weighted window, then all routes at the
next window, and so on until the budget runs out. Stopping early therefore
degrades the *resolution* of the data, never its *coverage*.

USAGE
-----
    python -m src.collect_fares              # collect within the budget
    python -m src.collect_fares --dry-run    # show the plan, spend nothing
    python -m src.collect_fares --route DEL-BOM
    python -m src.collect_fares --max-calls 3
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date, timedelta

import pandas as pd

import config
from src import fare_source

SOURCE_NAME = "fare_api"

# Currencies we can convert into rupees with a documented rate.
#
# Anything outside this set is REFUSED rather than guessed at. The reason is the
# specific silent failure in standardize.parse_price: it recognises "USD" and
# "INR" prefixes, and treats every other number as if it were already rupees. So
# a fare returned as "EUR 58.20" would enter the index as Rs 58 — which is below
# MIN_PLAUSIBLE_FARE, so it gets quietly binned, and the day's sample shrinks
# for no visible reason. Refusing loudly here is much cheaper to debug.
SUPPORTED_CURRENCIES = {"INR", "USD"}


def build_plan(routes: list[str], max_calls: int) -> list[tuple[str, str, int]]:
    """Decide which (route, window, days_ahead) triples to fetch.

    Breadth-first across routes, for the reason in the module docstring.

    Returns:
        A list of (route_code, window_key, days_ahead), no longer than max_calls.
    """
    depths = config.probe_depths()
    plan: list[tuple[str, str, int]] = []

    for window_key in config.FARE_API_WINDOW_PRIORITY:
        for route_code in routes:
            if len(plan) >= max_calls:
                return plan
            plan.append((route_code, window_key, depths[window_key]))

    return plan


def offers_to_rows(offers: list[dict], route_code: str,
                   travel_date: date, search_date: date) -> list[dict]:
    """Convert parsed offers into the shared raw-CSV schema.

    Same seven columns the simulator and the scraper emit, plus data_origin.
    That sameness is the point: standardize.py has no idea one of its inputs is
    real.
    """
    date_format = config.SOURCES[SOURCE_NAME]["quirks"]["date_format"]
    rows = []
    rejected: dict[str, int] = {}

    for offer in offers:
        currency = str(offer.get("currency") or "INR").upper()

        if currency not in SUPPORTED_CURRENCIES:
            rejected[currency] = rejected.get(currency, 0) + 1
            continue

        # Written WITH the currency prefix on purpose, so that
        # standardize.parse_price does the conversion. Currency logic belongs in
        # exactly one place, and that place is the standardizer — the same rule
        # that keeps the index formula out of the dashboard.
        rows.append({
            "source": SOURCE_NAME,
            "search_date": search_date.strftime(date_format),
            "travel_date": travel_date.strftime(date_format),
            "route": route_code,
            "airline": offer["airline"],
            "flight_no": offer["flight_no"],
            "price": f"{currency} {offer['price']:.2f}",
            "data_origin": "live_api",
        })

    for currency, count in rejected.items():
        print(f"    ! Rejected {count} offers priced in {currency}: no "
              f"conversion rate is defined for it, and treating the number as "
              f"rupees would corrupt the index.")
        print(f"      Fix config.FARE_API_CURRENCY, or add {currency} to "
              "SUPPORTED_CURRENCIES with a documented rate.")

    return rows


def save(rows: list[dict]) -> int:
    """Append to live_fares.csv, deduplicating. Returns rows newly added.

    Appending is what makes a daily run accumulate genuine history — the whole
    "real-time" claim rests on this file growing every day.

    But a blind append is not idempotent, and you WILL run this twice while
    rehearsing. So we drop repeats of (source, search_date, travel_date,
    flight_no), keeping the newest observation of each flight.
    """
    config.ensure_dirs()
    fresh = pd.DataFrame(rows)

    if config.LIVE_FARES_FILE.exists():
        existing = pd.read_csv(config.LIVE_FARES_FILE, dtype=str)
        before_existing = len(existing)
        combined = pd.concat([existing, fresh], ignore_index=True)
    else:
        before_existing = 0
        combined = fresh

    combined = combined.drop_duplicates(
        subset=["source", "search_date", "travel_date", "flight_no"],
        keep="last",
    )

    combined.to_csv(config.LIVE_FARES_FILE, index=False)
    added = len(combined) - before_existing

    print(f"\n  {config.LIVE_FARES_FILE.name}: {len(combined):,} total rows "
          f"({added:+,} this run)")
    return added


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Collect real fares for the CPI basket."
    )
    parser.add_argument("--route", help="Collect one route only, e.g. DEL-BOM.")
    parser.add_argument("--max-calls", type=int, default=None,
                        help="Override the per-run cap (still bounded by the "
                             "lifetime budget).")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print the plan and spend nothing.")
    args = parser.parse_args()

    routes = list(config.ROUTES)
    if args.route:
        if args.route not in config.ROUTES:
            print(f"! '{args.route}' is not in the CPI basket.")
            print(f"  Valid routes: {', '.join(config.ROUTES)}")
            return 1
        routes = [args.route]

    search_date = date.today()

    print("=" * 70)
    print("LIVE FARE COLLECTION")
    print("=" * 70)
    print(f"  Provider     : {config.FARE_API_PROVIDER}")
    print(f"  Collected on : {search_date}")
    print(f"  Routes       : {', '.join(routes)}")

    budget = fare_source.get_budget()
    allowance = args.max_calls or budget.allowance_for_this_run()
    allowance = min(allowance, budget.remaining)

    print(f"  Budget       : {budget.summary()}")
    print(f"  This run     : up to {allowance} calls")

    if allowance < 1:
        print()
        print("  ! No calls available, so nothing was sent.")
        print("    Either the lifetime budget is spent "
              f"({config.FARE_API_CALL_LOG_FILE.name}), or "
              "FARE_API_MAX_CALLS_PER_RUN is 0.")
        return 1

    plan = build_plan(routes, allowance)

    print(f"\n  Plan ({len(plan)} calls, breadth-first across routes):")
    for route_code, window_key, days in plan:
        print(f"    {route_code}  {window_key:<8} "
              f"travel {search_date + timedelta(days=days)} (+{days}d)")

    windows_covered = {w for _, w, _ in plan}
    missing = set(config.BOOKING_WINDOWS) - windows_covered
    if missing:
        print(f"\n  Note: this run covers {len(windows_covered)} of "
              f"{len(config.BOOKING_WINDOWS)} booking windows "
              f"(missing {', '.join(sorted(missing))}).")
        print("  Every route is still covered, so the headline index remains")
        print("  computable — it just rests on fewer advance-purchase depths.")

    if args.dry_run:
        print("\n  --dry-run: no calls made, no budget spent.")
        return 0

    try:
        source = fare_source.get_source()
    except RuntimeError as exc:
        print()
        print(exc)
        return 1
    except ValueError as exc:
        print(f"\n! {exc}")
        return 1

    print(f"  API key      : {fare_source.mask_key(source.api_key)}")
    print()

    all_rows: list[dict] = []
    failures: list[str] = []

    for position, (route_code, window_key, days) in enumerate(plan, start=1):
        travel_date = search_date + timedelta(days=days)
        print(f"  [{position}/{len(plan)}] {route_code} {window_key} "
              f"-> {travel_date}")

        offers, status = source.fetch(route_code, travel_date, budget)

        if not offers:
            print(f"    no offers: {status}")
            failures.append(f"{route_code}/{window_key}: {status}")
        else:
            rows = offers_to_rows(offers, route_code, travel_date, search_date)
            all_rows.extend(rows)
            prices = [o["price"] for o in offers]
            print(f"    {len(rows)} fares, "
                  f"{min(prices):,.0f}-{max(prices):,.0f} "
                  f"{offers[0]['currency']}")

        # Space out the calls. Politeness to the vendor, and it keeps us clear of
        # per-second rate limits that would waste budget on 429s.
        if position < len(plan):
            time.sleep(config.FARE_API_SECONDS_BETWEEN_CALLS)

    print()
    print("-" * 70)
    print(f"  Collected {len(all_rows)} fare rows from "
          f"{len(plan) - len(failures)}/{len(plan)} successful calls")
    print(f"  Budget now: {budget.summary()}")

    if failures:
        print(f"\n  {len(failures)} call(s) returned nothing:")
        for line in failures[:10]:
            print(f"    - {line}")

    if not all_rows:
        print()
        print("  Nothing collected, so live_fares.csv was left untouched.")
        print("  Diagnose with:  python -m src.probe_fare_api --offline")
        return 1

    save(all_rows)

    print()
    print("  Next: fold these into the index with")
    print("      python run_pipeline.py --skip-generate")
    print("  The clean data will then show data_origin='live_api' rows.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
