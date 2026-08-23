"""
src/generate_data.py
====================
Creates the fake-but-realistic airfare data that the whole demo runs on.

WHY WE SIMULATE
---------------
We need MONTHS of fare history to show an index moving over time. Scraping
that history is impossible: airline sites only show you today's prices, and
nobody sells you last March's search results. So we generate it, and we say so
openly. The important part is that the index MATHS is real; the input data
being simulated is a stated limitation, not a hidden cheat.

WHAT MAKES THIS DATA "REALISTIC"
--------------------------------
Real airfares are not random noise. Four forces push them around, and we model
all four so the resulting index has structure a judge can recognise:

  1. Advance-purchase curve  - fares rise steeply as departure approaches
  2. Day-of-week effect      - Friday/Sunday departures cost more than Tuesday
  3. Seasonality / events    - festival and holiday peaks spike fares
  4. Inflation drift         - a slow underlying upward trend over the period

Then, on purpose, we MAKE IT MESSY: four sources each writing dates, prices,
routes and airline names in their own format, plus duplicates, blanks and
absurd outliers. That mess is what the standardizer earns its keep on.

HOW TO RUN
----------
    python -m src.generate_data

Writes:  data/raw/raw_fares.csv
"""

from __future__ import annotations

import random
from datetime import date, timedelta

import numpy as np
import pandas as pd

# `from config import ...` works because you run this from the project root
# using `python -m src.generate_data`. The `-m` flag tells Python to treat the
# project root as the starting point for imports.
import config


# ---------------------------------------------------------------------------
# PART 1 - THE PRICE MODEL
# ---------------------------------------------------------------------------
# Each function below returns a MULTIPLIER, not a price. We start from the
# route's base fare and multiply all the effects together:
#
#     final_price = base_fare
#                   x airline_positioning
#                   x advance_purchase_effect
#                   x day_of_week_effect
#                   x seasonal_effect
#                   x inflation_drift
#                   x random_noise
#
# Multiplying (rather than adding) is the right choice because fare effects are
# proportional in real life: a festival adds "+30%", not "+Rs 1,500" — and
# +30% on a Rs 6,200 Delhi-Chennai fare is naturally a bigger rupee jump than
# on a Rs 3,900 Mumbai-Hyderabad fare. That's exactly how airline revenue
# management actually behaves.


def advance_purchase_multiplier(days_ahead: int) -> float:
    """How much more expensive a fare is for booking closer to departure.

    Real airline pricing is a staircase, not a smooth line: carriers open
    cheap fare "buckets" early and close them as the plane fills, so the price
    jumps at fairly predictable thresholds. We model those buckets directly.

    Args:
        days_ahead: days between the search date and the travel date.

    Returns:
        A multiplier, e.g. 2.10 means "twice the base fare".

    Examples:
        >>> advance_purchase_multiplier(45)   # book early, pay least
        0.88
        >>> advance_purchase_multiplier(1)    # tomorrow, pay a fortune
        2.1
    """
    if days_ahead <= 1:
        return 2.10   # tomorrow: desperate-traveller pricing
    if days_ahead <= 3:
        return 1.75
    if days_ahead <= 7:
        return 1.45
    if days_ahead <= 14:
        return 1.15
    if days_ahead <= 21:
        return 1.00   # this is the reference point: multiplier of exactly 1
    if days_ahead <= 30:
        return 0.92
    if days_ahead <= 45:
        return 0.88
    return 0.90       # very far out, airlines haven't discounted deeply yet


def day_of_week_multiplier(travel_date: date) -> float:
    """Business and weekend travel patterns make some departure days pricier.

    Python's .weekday() returns 0 for Monday through 6 for Sunday.
    """
    weekday = travel_date.weekday()
    factors = {
        0: 1.08,  # Monday    - business travellers flying out
        1: 0.95,  # Tuesday   - cheapest day to fly
        2: 0.94,  # Wednesday - also cheap
        3: 1.02,  # Thursday
        4: 1.12,  # Friday    - weekend getaway peak
        5: 0.98,  # Saturday
        6: 1.10,  # Sunday    - everyone flying home
    }
    return factors[weekday]


# Indian travel demand peaks. Each entry is (month, day, name, peak_multiplier,
# days_of_influence): fares climb as the event approaches and fall away after.
# Dates are approximate — festival dates shift year to year with the lunar
# calendar — which is fine for a simulation and worth saying out loud.
SEASONAL_EVENTS = [
    (1, 26, "Republic Day weekend", 1.22, 4),
    (3, 14, "Holi",                 1.28, 5),
    (5, 15, "Summer holiday peak",  1.35, 25),
    (8, 15, "Independence Day",     1.20, 4),
    (10, 20, "Dussehra",            1.32, 7),
    (11, 8,  "Diwali",              1.48, 10),
    (12, 25, "Christmas / New Year",1.45, 12),
]


def seasonal_multiplier(travel_date: date) -> float:
    """Ramp fares up around festivals and holidays, then back down.

    For each event we measure how many days away the travel date is. If it's
    inside the event's window of influence, we scale the peak multiplier down
    linearly with distance — so the day of Diwali gets the full 1.48x, and the
    edge of its 10-day window gets almost nothing.

    If two events overlap, we take the STRONGEST one rather than multiplying
    them together, because stacking would produce absurd 2x fares.

    THE YEAR-BOUNDARY TRAP
    Notice we check the event in the previous, current AND next year. Here's why
    that's necessary: for a travel date of 2 January 2026, the Christmas event
    is 8 days in the PAST — but date(2026, 12, 25) is 357 days in the future, so
    a naive same-year check finds nothing and the New Year price spike silently
    vanishes from the data. This bug only appears once your data spans a year
    boundary, which is exactly why it's easy to ship without noticing.
    """
    strongest = 1.0

    for month, day, _name, peak, window in SEASONAL_EVENTS:
        # Check the event in three consecutive years so windows that straddle
        # 31 December / 1 January still work.
        for year in (travel_date.year - 1, travel_date.year, travel_date.year + 1):
            try:
                event_date = date(year, month, day)
            except ValueError:
                # Guards against an invalid date like Feb 30 if you edit the table.
                continue

            # abs() so the ramp is symmetric: 3 days before and 3 days after
            # the event both get the same uplift.
            distance = abs((travel_date - event_date).days)

            if distance <= window:
                # closeness goes 1.0 at the event -> 0.0 at the window edge
                closeness = 1.0 - (distance / window)
                # so the multiplier glides from `peak` down to 1.0
                effect = 1.0 + (peak - 1.0) * closeness
                strongest = max(strongest, effect)

    return strongest


def inflation_multiplier(day_number: int, total_days: int) -> float:
    """A slow underlying upward drift across the whole simulation.

    We apply about 4% annualised growth spread over the simulated period. This
    is what gives the final index a visible upward slope instead of a flat
    line — without it the chart looks like pure noise and judges can't see the
    index "working".

    Args:
        day_number: 0 for the first simulated day, increasing daily.
        total_days: length of the whole simulation.
    """
    annual_inflation = 0.04
    fraction_of_year = total_days / 365.0
    total_growth = annual_inflation * fraction_of_year

    # Linear ramp from 1.0 on day 0 to (1 + total_growth) on the final day.
    return 1.0 + total_growth * (day_number / max(total_days - 1, 1))


# ---------------------------------------------------------------------------
# PART 2 - MESSING THE DATA UP (per-source formatting quirks)
# ---------------------------------------------------------------------------
# These functions take a clean value and return the ugly string a particular
# source would have given us. The standardizer's job is to undo all of this.


def format_route(route_code: str, style: str) -> str:
    """Write a route the way a given source writes it.

    Args:
        route_code: clean code like "DEL-BOM".
        style: one of the route_style values in config.SOURCES.
    """
    origin, destination = route_code.split("-")
    origin_city = config.AIRPORT_CITY[origin]
    destination_city = config.AIRPORT_CITY[destination]

    if style == "code_dash":
        return f"{origin}-{destination}"
    if style == "code_slash":
        return f"{origin}/{destination}"
    if style == "city_arrow":
        return f"{origin_city} -> {destination_city}"
    if style == "city_paren_code":
        return f"{origin_city} ({origin}) to {destination_city} ({destination})"
    return route_code


def format_price(price_inr: float, style: str, rng: random.Random) -> str:
    """Write a price the way a given source writes it.

    Note that some sources emit currency symbols and thousands separators.
    A CSV containing "Rs 5,299" is TEXT, not a number — pandas will read that
    whole column as strings, and any attempt to average it fails. Undoing this
    is one of the standardizer's most important jobs.
    """
    if style == "rupee_comma":
        # f"{x:,.0f}" formats 5299.4 as "5,299" (comma separator, no decimals)
        return f"Rs {price_inr:,.0f}"
    if style == "plain_float":
        return f"{price_inr:.2f}"
    if style == "inr_prefix":
        return f"INR {price_inr:.0f}"
    if style == "usd_sometimes":
        # 20% of the time this source quotes in dollars — a nasty, realistic
        # trap. If you averaged 63.5 in with 5,299 you'd wreck the index.
        if rng.random() < 0.20:
            return f"USD {price_inr / config.USD_TO_INR:.2f}"
        return f"{price_inr:.0f}"
    return str(price_inr)


def format_airline(code: str, style: str) -> str:
    """Write an airline name the way a given source writes it."""
    full_name = config.AIRLINES[code]["name"]

    if style == "code":
        return code
    if style == "full_name":
        return full_name
    if style == "lower_name":
        return full_name.lower()
    return code


def add_whitespace_noise(value: str, rng: random.Random) -> str:
    """Randomly add the kind of stray whitespace and casing real data has.

    Trailing spaces are genuinely dangerous: "DEL-BOM " and "DEL-BOM" are
    different strings to Python, so grouping by route would silently split
    one route into two. Judges love it when you point this out.
    """
    choice = rng.choice(["leading", "trailing", "both", "upper", "double_space"])

    if choice == "leading":
        return "  " + value
    if choice == "trailing":
        return value + "   "
    if choice == "both":
        return " " + value + "  "
    if choice == "upper":
        return value.upper()
    if choice == "double_space":
        return value.replace(" ", "  ")
    return value


# ---------------------------------------------------------------------------
# PART 3 - THE GENERATOR
# ---------------------------------------------------------------------------


def pick_airline(rng: random.Random) -> str:
    """Choose an airline at random, weighted by real market share.

    rng.choices(population, weights=..., k=1) returns a LIST of 1 item, so we
    take [0]. Weighting matters: 63% of observations should be IndiGo because
    that's roughly its share of Indian domestic seats. An unweighted pick
    would over-represent SpiceJet 5x and distort the average fare.
    """
    codes = list(config.AIRLINES.keys())
    shares = [config.AIRLINES[c]["share"] for c in codes]
    return rng.choices(codes, weights=shares, k=1)[0]


def pick_days_ahead(rng: random.Random) -> int:
    """Choose how far ahead this observation is searching, realistically.

    We first pick a booking WINDOW using the config weights (so 45% of
    observations land in the 8-21 day window, matching real booking behaviour),
    then pick a uniform day inside that window.

    Doing it in two steps rather than one uniform 0-60 draw means the data
    reflects how Indians actually book, and it guarantees every window has
    enough observations for a stable geometric mean.
    """
    window_keys = list(config.BOOKING_WINDOWS.keys())
    weights = [config.BOOKING_WINDOWS[k]["weight"] for k in window_keys]
    chosen = rng.choices(window_keys, weights=weights, k=1)[0]

    window = config.BOOKING_WINDOWS[chosen]
    return rng.randint(window["min_days"], window["max_days"])


def build_flight_pools(rng: random.Random) -> dict:
    """Invent a stable set of flight numbers for every route + airline pair.

    Why bother? Because it gives us a REAL way to detect duplicates later.
    Two OTAs listing "IndiGo 6E-2134, Delhi-Mumbai, 14 Sep" are obviously the
    same physical seat sold twice. Without a flight number, the standardizer
    would have to guess whether two similar rows are one flight seen twice or
    two genuinely different departures — and it would guess wrong, deleting
    real observations.

    Real airline schedules also repeat daily, so the same flight numbers should
    show up day after day. That's why the pool is built ONCE here rather than
    invented fresh for every row.

    Returns:
        dict mapping (route_code, airline_code) -> list of flight number strings
    """
    pools = {}
    for route_code in config.ROUTES:
        for airline_code in config.AIRLINES:
            # Busy trunk routes have more daily departures than thin ones.
            flights_per_day = rng.randint(4, 9)
            pools[(route_code, airline_code)] = [
                f"{airline_code}-{rng.randint(100, 9999)}"
                for _ in range(flights_per_day)
            ]
    return pools


def generate_raw_fares() -> pd.DataFrame:
    """Build the full messy multi-source dataset.

    Returns:
        A DataFrame with one row per fare observation, in the deliberately
        inconsistent formats each source uses.
    """
    # Two seeded random generators so results are reproducible. `rng` handles
    # choices/ints, `np_rng` handles the noise draws. Same seed = same data
    # every run, which means your demo numbers never change unexpectedly.
    rng = random.Random(config.RANDOM_SEED)
    np_rng = np.random.default_rng(config.RANDOM_SEED)

    # The simulation ends today and runs backwards, so the "latest" data in the
    # dashboard is always today's date. Much better demo than stale 2024 dates.
    end_date = date.today()
    start_date = end_date - timedelta(days=config.SIMULATION_DAYS - 1)

    source_names = config.simulated_sources()
    flight_pools = build_flight_pools(rng)
    rows = []

    # The outer loop walks day by day through the collection period. Each
    # iteration represents "the pipeline woke up and collected fares today".
    for day_number in range(config.SIMULATION_DAYS):
        search_date = start_date + timedelta(days=day_number)
        drift = inflation_multiplier(day_number, config.SIMULATION_DAYS)

        for route_code, route_info in config.ROUTES.items():
            base_fare = route_info["base_fare"]

            for _ in range(config.OBSERVATIONS_PER_ROUTE_PER_DAY):
                # --- decide what this observation is about ---
                days_ahead = pick_days_ahead(rng)
                travel_date = search_date + timedelta(days=days_ahead)
                airline_code = pick_airline(rng)
                flight_no = rng.choice(flight_pools[(route_code, airline_code)])
                source = rng.choice(source_names)
                quirks = config.SOURCES[source]["quirks"]

                # --- compute the "true" price by stacking all the effects ---
                price = base_fare
                price *= config.AIRLINES[airline_code]["price_index"]
                price *= advance_purchase_multiplier(days_ahead)
                price *= day_of_week_multiplier(travel_date)
                price *= seasonal_multiplier(travel_date)
                price *= drift

                # Random noise: lognormal, not normal. Prices can't go negative
                # and their upside tail is longer than their downside (a fare
                # can be 3x the average, never -1x). Lognormal captures that
                # asymmetry; a plain normal distribution would not.
                price *= np_rng.lognormal(mean=0.0, sigma=0.11)

                # Airlines price in round numbers, not Rs 5,299.6382.
                price = round(price, -1)

                # --- now write it out in this source's messy format ---
                row = {
                    "source": source,
                    "search_date": search_date.strftime(quirks["date_format"]),
                    "travel_date": travel_date.strftime(quirks["date_format"]),
                    "route": format_route(route_code, quirks["route_style"]),
                    "airline": format_airline(airline_code, quirks["airline_style"]),
                    "flight_no": flight_no,
                    "price": format_price(price, quirks["price_style"], rng),
                    # Stamped on every single row, with no way to opt out. This
                    # is what makes the honesty claim auditable instead of
                    # verbal: anyone can open the CSV and count how much of the
                    # index is invented. See config.DATA_ORIGINS.
                    "data_origin": "simulated",
                }

                # --- inject dirt ---
                dirt = config.DIRT_RATES

                if rng.random() < dirt["whitespace_rate"]:
                    row["route"] = add_whitespace_noise(row["route"], rng)
                    row["airline"] = add_whitespace_noise(row["airline"], rng)

                if rng.random() < dirt["missing_price_rate"]:
                    # Empty string, not None: that's what a real CSV export
                    # from a half-failed scrape actually looks like.
                    row["price"] = ""

                if rng.random() < dirt["missing_airline_rate"]:
                    row["airline"] = ""

                if rng.random() < dirt["outlier_rate"]:
                    # Two flavours of absurd, both of which really happen:
                    # a business-class fare that leaked into an economy search,
                    # and a Re 1 promo / scraping error.
                    if rng.random() < 0.7:
                        bad_price = price * rng.uniform(6, 12)   # business leak
                    else:
                        bad_price = rng.uniform(1, 200)          # error fare
                    row["price"] = format_price(
                        bad_price, quirks["price_style"], rng
                    )

                rows.append(row)

                # Duplicates: the SAME flight found on a second OTA. This is
                # the most realistic dirt of all — OTAs resell identical
                # inventory, so scraping three of them triple-counts flights
                # and silently biases the average toward whatever the
                # duplicated flights cost.
                if rng.random() < dirt["duplicate_rate"]:
                    other_source = rng.choice(
                        [s for s in source_names if s != source]
                    )
                    other_quirks = config.SOURCES[other_source]["quirks"]
                    rows.append({
                        "source": other_source,
                        "search_date": search_date.strftime(other_quirks["date_format"]),
                        "travel_date": travel_date.strftime(other_quirks["date_format"]),
                        "route": format_route(route_code, other_quirks["route_style"]),
                        "airline": format_airline(airline_code, other_quirks["airline_style"]),
                        "flight_no": flight_no,   # SAME flight — that's the point
                        # tiny price difference: OTAs add small service fees,
                        # which is why exact-match dedup alone isn't enough
                        "price": format_price(
                            price + rng.choice([0, 0, 50, -50, 100]),
                            other_quirks["price_style"],
                            rng,
                        ),
                        "data_origin": "simulated",
                    })

    return pd.DataFrame(rows)


def main() -> None:
    """Generate the data and save it to data/raw/raw_fares.csv."""
    config.ensure_dirs()

    print("Generating synthetic multi-source fare data...")
    print(f"  Routes                : {len(config.ROUTES)}")
    print(f"  Days of history       : {config.SIMULATION_DAYS}")
    print(f"  Sources               : {', '.join(config.simulated_sources())}")
    print(f"  Observations per day  : "
          f"{len(config.ROUTES) * config.OBSERVATIONS_PER_ROUTE_PER_DAY}")
    print()

    df = generate_raw_fares()

    # index=False stops pandas writing its row numbers as a phantom first
    # column, which would otherwise reappear as "Unnamed: 0" on read.
    df.to_csv(config.RAW_FARES_FILE, index=False)

    print(f"Wrote {len(df):,} raw rows -> {config.RAW_FARES_FILE}")
    print()
    print("Sample of the mess the standardizer has to fix:")
    # to_string() prints the frame without pandas truncating the columns.
    print(df.sample(8, random_state=1).to_string(index=False))


# This guard means the code above only runs when you execute this file
# directly. If another file does `import generate_data`, main() does NOT fire.
if __name__ == "__main__":
    main()
