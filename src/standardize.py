"""
src/standardize.py
==================
Turns the messy multi-source raw data into ONE clean, trustworthy table.

This file is the heart of the "standardization" half of the problem statement,
and it is the part judges can most easily poke at — so every rule it applies is
counted and written to an audit log (data/clean/cleaning_log.csv). When someone
asks "how do you know your cleaning didn't throw away good data?", you open the
log and show them exactly how many rows each rule removed and why.

THE NINE STEPS
--------------
    1. Parse dates      - per source, because formats are ambiguous
    2. Normalize routes  - "Delhi -> Mumbai" and "DEL/BOM" become "DEL-BOM"
    3. Normalize airlines- "indigo", "IndiGo", "6E" all become "6E"
    4. Parse prices      - "Rs 5,299" and "USD 63.46" both become 5299.0 INR
    5. Drop unusable     - rows missing a price, date, route or airline
    6. Derive fields     - days_ahead and booking_window
    7. Filter to basket  - only our 6 routes, only 0-60 days ahead
    8. Deduplicate       - same physical flight seen on multiple OTAs
    9. Remove outliers   - hard bounds, then robust MAD per route/day/window

HOW TO RUN
----------
    python -m src.standardize

Reads:   data/raw/raw_fares.csv  (+ data/raw/scraped_fares.csv if it exists)
Writes:  data/clean/clean_fares.csv, data/clean/cleaning_log.csv
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

import config


# ---------------------------------------------------------------------------
# THE AUDIT LOG
# ---------------------------------------------------------------------------
# A tiny class that remembers "rule X removed N rows". Using a class rather
# than scattered print() calls means the numbers end up in a CSV the dashboard
# can display, instead of vanishing into your terminal.


class CleaningLog:
    """Records what each cleaning rule did.

    Two kinds of entry, distinguished by the "type" column:

      "transform" - a step that CONVERTED values without deleting rows.
                    e.g. collapsing 4 route spellings into 1 canonical code.
      "filter"    - a step that REMOVED rows, with a count and a reason.

    Keeping both matters for the demo. If you only log filters, your four
    hardest steps (dates, routes, airlines, currency) show "0 rows removed" and
    look like they do nothing — when in fact they're the entire point of
    standardization. The transform entries make that invisible work visible.
    """

    def __init__(self, starting_rows: int):
        self.starting_rows = starting_rows
        self.entries: list[dict] = []

    def record(self, step: str, rows_before: int, rows_after: int, why: str) -> None:
        """Log a step that removed rows."""
        removed = rows_before - rows_after
        self.entries.append({
            "type": "filter",
            "step": step,
            "rows_before": rows_before,
            "rows_after": rows_after,
            "rows_removed": removed,
            # Guard against dividing by zero if a step somehow gets an empty frame.
            "pct_removed": round(100 * removed / rows_before, 2) if rows_before else 0.0,
            "detail": why,
        })
        print(f"  {step:<24} {rows_before:>7,} -> {rows_after:>7,} "
              f"({removed:>6,} removed)  {why}")

    def record_transform(self, step: str, detail: str) -> None:
        """Log a step that converted values rather than deleting rows."""
        self.entries.append({
            "type": "transform",
            "step": step,
            "rows_before": None,
            "rows_after": None,
            "rows_removed": 0,
            "pct_removed": 0.0,
            "detail": detail,
        })
        print(f"  {step:<24} {'':>7}    {'':>7}  {'':>16}  {detail}")

    def to_frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.entries)


# ---------------------------------------------------------------------------
# STEP 1 - DATES
# ---------------------------------------------------------------------------


def parse_dates(df: pd.DataFrame) -> pd.DataFrame:
    """Convert every source's date strings into real datetime values.

    THIS IS THE MOST DANGEROUS STEP IN THE WHOLE PIPELINE, and it's worth
    understanding why, because it's the kind of bug that produces a
    plausible-looking-but-wrong index.

    Look at these two strings:

        makemytrip     : "05/12/2026"  means 5 December  (day/month/year)
        airline_direct : "05/12/2026"  means 12 May      (month/day/year)

    They are character-for-character identical and mean different things. No
    amount of clever guessing can tell them apart from the string alone. If you
    let pandas auto-detect, it picks ONE interpretation for the whole column and
    silently mangles half your data — and because both readings are valid dates,
    nothing errors out. You'd just get a wrong index.

    The fix: we know which source each row came from, and we recorded each
    source's format in config.SOURCES. So we split the data by source and parse
    each group with its OWN explicit format string.

    Rule to remember: never parse dates without specifying the format when you
    control the source. Ambiguity is not your friend.
    """
    parsed_parts = []

    # groupby("source") splits the table into one sub-table per source.
    for source_name, group in df.groupby("source"):
        # .get() with a default keeps the pipeline alive if a new source shows
        # up that we forgot to add to config (e.g. the live scraper).
        source_config = config.SOURCES.get(source_name)
        date_format = (
            source_config["quirks"]["date_format"] if source_config else None
        )

        # .copy() prevents pandas' SettingWithCopyWarning. Without it we'd be
        # writing to a view of the original frame, which is unreliable.
        group = group.copy()

        for column in ("search_date", "travel_date"):
            # .str.strip() removes the stray whitespace the generator injected.
            cleaned = group[column].astype(str).str.strip()

            # errors="coerce" turns anything unparseable into NaT ("Not a Time")
            # instead of raising. We drop those rows later and COUNT them, which
            # is far better than crashing mid-demo.
            group[column] = pd.to_datetime(
                cleaned, format=date_format, errors="coerce"
            )

        parsed_parts.append(group)

    # Stitch the per-source pieces back into one table.
    return pd.concat(parsed_parts, ignore_index=True)


# ---------------------------------------------------------------------------
# STEP 2 - ROUTES
# ---------------------------------------------------------------------------

# A precompiled regular expression that finds a 3-letter airport code inside
# parentheses, e.g. the "DEL" in "Delhi (DEL) to Mumbai (BOM)".
#   \(   = a literal opening bracket
#   ([A-Z]{3}) = capture exactly 3 capital letters
#   \)   = a literal closing bracket
# Compiling once at module level is faster than recompiling on every row.
PAREN_CODE_PATTERN = re.compile(r"\(([A-Z]{3})\)")


def normalize_route(raw_value: object) -> str | None:
    """Turn any of the four route spellings into one canonical "XXX-YYY" code.

    Handles:
        "DEL-BOM"                          -> "DEL-BOM"
        "DEL/BOM"                          -> "DEL-BOM"
        "  Delhi -> Mumbai  "              -> "DEL-BOM"
        "Delhi (DEL) to Mumbai (BOM)"      -> "DEL-BOM"
        "DELHI -> MUMBAI"  (upper-cased)   -> "DEL-BOM"

    Returns:
        The clean route code, or None if it couldn't be understood. Returning
        None rather than guessing is deliberate: a wrong route silently
        corrupts the index, whereas a None gets counted in the audit log.
    """
    # pd.isna() catches both None and pandas' NaN.
    if pd.isna(raw_value):
        return None

    text = str(raw_value).strip()
    if not text:
        return None

    # --- Attempt A: are there airport codes in parentheses? ---
    # We try this FIRST because "Delhi (DEL) to Mumbai (BOM)" also contains
    # city names, and the bracketed codes are the more reliable signal.
    codes = PAREN_CODE_PATTERN.findall(text.upper())
    if len(codes) == 2:
        return f"{codes[0]}-{codes[1]}"

    # --- Attempt B: split on whichever separator this source used ---
    # We normalize all the separator styles to a single "|" first so we only
    # have to split once. Order matters: "->" must be replaced before "-",
    # otherwise "Delhi -> Mumbai" would split into three pieces.
    working = text.upper()
    for separator in ("->", " TO ", "/", "-", "_"):
        working = working.replace(separator, "|")

    parts = [p.strip() for p in working.split("|") if p.strip()]
    if len(parts) != 2:
        return None

    resolved = []
    for part in parts:
        # Collapse any run of whitespace to a single space, so the
        # "double_space" noise the generator added doesn't break the lookup.
        part = re.sub(r"\s+", " ", part).strip()

        if len(part) == 3 and part in config.AIRPORT_CITY:
            # It's already an airport code.
            resolved.append(part)
        elif part.lower() in config.CITY_TO_AIRPORT:
            # It's a city name (or a known alias like "Bombay").
            resolved.append(config.CITY_TO_AIRPORT[part.lower()])
        else:
            return None

    return f"{resolved[0]}-{resolved[1]}"


# ---------------------------------------------------------------------------
# STEP 3 - AIRLINES
# ---------------------------------------------------------------------------


def normalize_airline(raw_value: object) -> str | None:
    """Turn "indigo" / "IndiGo" / "6E" / "INDI GO" into the code "6E".

    Same philosophy as routes: look it up in a table of known aliases and
    return None if it isn't recognised, rather than guessing.
    """
    if pd.isna(raw_value):
        return None

    # Lowercase and collapse whitespace so casing and stray spaces stop
    # mattering. This one line handles "  AIR  INDIA " -> "air india".
    text = re.sub(r"\s+", " ", str(raw_value).strip().lower())
    if not text:
        return None

    return config.AIRLINE_ALIASES.get(text)


# ---------------------------------------------------------------------------
# STEP 4 - PRICES
# ---------------------------------------------------------------------------

# Finds the first number in a string, with or without decimals and commas.
#   [\d,]+     = one or more digits or commas
#   (?:\.\d+)? = optionally a dot followed by digits (?: means "don't capture")
NUMBER_PATTERN = re.compile(r"([\d,]+(?:\.\d+)?)")


def parse_price(raw_value: object) -> float | None:
    """Convert any price format into a plain float in Indian Rupees.

    Handles:
        "Rs 5,299"   -> 5299.0
        "INR 5299"   -> 5299.0
        "5299.00"    -> 5299.0
        "USD 63.46"  -> 5299.0   (converted at config.USD_TO_INR)
        ""           -> None

    The currency conversion is the subtle one. If a source quotes 63.46 and you
    treat it as rupees, you've recorded a Rs 63 flight — which then either drags
    your average down or gets thrown out as an outlier. Either way the index is
    wrong, and nothing errored. Currency detection has to happen BEFORE the
    number is extracted, which is why we check for "USD" first.
    """
    if pd.isna(raw_value):
        return None

    text = str(raw_value).strip()
    if not text:
        return None

    upper = text.upper()

    # Detect the currency from the symbol/prefix before touching the digits.
    is_usd = "USD" in upper or "$" in upper

    match = NUMBER_PATTERN.search(upper.replace(" ", ""))
    if not match:
        return None

    # Strip the thousands separators before float() — float("5,299") raises.
    number_text = match.group(1).replace(",", "")

    try:
        value = float(number_text)
    except ValueError:
        return None

    if is_usd:
        value *= config.USD_TO_INR

    return value


# ---------------------------------------------------------------------------
# STEP 6 - DERIVED FIELDS
# ---------------------------------------------------------------------------


def assign_booking_window(days_ahead: int) -> str | None:
    """Label an observation with its advance-purchase window.

    This is what lets the index compare like with like later: we only ever
    compare a 30-days-ahead fare against another 30-days-ahead fare.
    """
    for window_key, window in config.BOOKING_WINDOWS.items():
        if window["min_days"] <= days_ahead <= window["max_days"]:
            return window_key
    return None  # outside every window -> filtered out in step 7


# ---------------------------------------------------------------------------
# STEP 9 - OUTLIERS
# ---------------------------------------------------------------------------


def flag_mad_outliers(prices: pd.Series, threshold: float) -> pd.Series:
    """Flag prices that are implausibly far from their group's median.

    WHY MAD AND NOT MEAN +/- 3 STANDARD DEVIATIONS?
    Because the mean and standard deviation are themselves dragged around by
    the very outliers you're trying to catch. One Rs 60,000 business-class leak
    in a group of 50 economy fares pulls the mean up and inflates the standard
    deviation so much that the bad value now sits comfortably inside "3 sigma"
    and survives. The outlier hides itself. This is called masking.

    The median and the MAD (Median Absolute Deviation) don't have that problem:
    you'd have to corrupt more than half the data before the median moves.

    The recipe:
        1. median      = the middle price of the group
        2. deviations  = how far each price is from that median
        3. MAD         = the median of those deviations
        4. scale by 1.4826 so MAD becomes comparable to a standard deviation
           (that constant is the value that makes them equal for normally
           distributed data — it's a fixed statistical convention, not a
           number we tuned)
        5. flag anything more than `threshold` scaled-MADs away

    Args:
        prices: the prices of ONE group (one route, one day, one window).
        threshold: how many scaled MADs is too far. 3.5 is the usual choice.

    Returns:
        A boolean Series: True means "this is an outlier, drop it".
    """
    median = prices.median()
    absolute_deviations = (prices - median).abs()
    mad = absolute_deviations.median()

    # Edge case: if more than half the group has the identical price, MAD is 0
    # and every single other value would look infinitely far away. Dividing by
    # zero would flag almost the whole group. So we keep everything instead.
    if mad == 0 or pd.isna(mad):
        return pd.Series(False, index=prices.index)

    robust_std = mad * 1.4826
    return absolute_deviations > (threshold * robust_std)


# ---------------------------------------------------------------------------
# THE PIPELINE
# ---------------------------------------------------------------------------


def standardize(df: pd.DataFrame) -> tuple[pd.DataFrame, CleaningLog]:
    """Run all nine cleaning steps and return the clean table plus the log."""
    log = CleaningLog(len(df))
    print(f"Standardizing {len(df):,} raw rows...\n")

    # Measure how varied the INPUT was, so we can prove afterwards how much
    # variation we collapsed. .nunique() counts distinct values in a column.
    raw_route_spellings = df["route"].nunique()
    raw_airline_spellings = df["airline"].nunique()
    raw_date_formats = len({
        config.SOURCES[s]["quirks"]["date_format"]
        for s in df["source"].unique() if s in config.SOURCES
    })
    # .str.contains(..., na=False) tests every row; na=False treats blanks as
    # "no match" instead of returning NaN and breaking the sum.
    usd_rows = int(df["price"].astype(str).str.upper()
                   .str.contains("USD|\\$", na=False, regex=True).sum())

    # --- Step 1: dates ---
    rows_before = len(df)
    df = parse_dates(df)
    # subset=[...] means "only drop the row if THESE columns are null".
    df = df.dropna(subset=["search_date", "travel_date"])
    log.record_transform(
        "1. parse dates",
        f"{raw_date_formats} source-specific date formats -> 1 datetime type "
        f"(parsed per source to avoid DD/MM vs MM/DD ambiguity)",
    )
    log.record("   drop bad dates", rows_before, len(df),
               "unparseable date strings")

    # --- Step 2: routes ---
    rows_before = len(df)
    # .apply(fn) runs fn on every value in the column and collects the results.
    df["route_code"] = df["route"].apply(normalize_route)
    df = df.dropna(subset=["route_code"])
    log.record_transform(
        "2. normalize routes",
        f"{raw_route_spellings} distinct raw route spellings -> "
        f"{df['route_code'].nunique()} canonical codes",
    )
    log.record("   drop bad routes", rows_before, len(df),
               "unrecognised route names")

    # --- Step 3: airlines ---
    rows_before = len(df)
    df["airline_code"] = df["airline"].apply(normalize_airline)
    df = df.dropna(subset=["airline_code"])
    log.record_transform(
        "3. normalize airlines",
        f"{raw_airline_spellings} distinct raw airline spellings -> "
        f"{df['airline_code'].nunique()} IATA codes",
    )
    log.record("   drop bad airlines", rows_before, len(df),
               "missing/unknown airline")

    # --- Step 4 & 5: prices ---
    rows_before = len(df)
    df["price_inr"] = df["price"].apply(parse_price)
    df = df.dropna(subset=["price_inr"])
    # Round to paise. USD conversion produces long decimal tails like
    # 3070.29491... which are meaningless precision and make the CSV ugly.
    df["price_inr"] = df["price_inr"].round(2)
    log.record_transform(
        "4. parse prices",
        f"4 price formats -> float INR; {usd_rows:,} USD rows converted "
        f"at {config.USD_TO_INR}",
    )
    log.record("   drop bad prices", rows_before, len(df),
               "blank or unparseable price")

    # --- Step 6: derived fields ---
    # Subtracting two datetime columns gives a timedelta; .dt.days extracts the
    # whole number of days as an integer.
    df["days_ahead"] = (df["travel_date"] - df["search_date"]).dt.days
    df["booking_window"] = df["days_ahead"].apply(assign_booking_window)

    # --- Step 7: filter to the CPI basket ---
    rows_before = len(df)
    df = df[df["route_code"].isin(config.ROUTES.keys())]
    # Negative days_ahead would mean travelling before you searched — a data
    # error. And we cap at 60 because that's the edge of our widest window.
    df = df[(df["days_ahead"] >= 0) & (df["days_ahead"] <= 60)]
    df = df.dropna(subset=["booking_window"])
    log.record("5. filter to basket", rows_before, len(df),
               "route or booking window outside CPI basket")

    # --- Step 8: deduplicate ---
    rows_before = len(df)
    # The same physical flight (same flight number, same travel date, seen on
    # the same collection day) listed by two OTAs is ONE observation, not two.
    # Left uncorrected this triple-counts whichever flights happen to be widely
    # resold, quietly biasing the average toward their price.
    #
    # route_code IS PART OF THE KEY, and leaving it out was a latent bug. A
    # flight number is only unique *within* a route in this schema: the
    # simulator draws from a per-route pool, and a fare API returns whatever the
    # airline actually publishes. So a route-blind key treats "6E-2134 on
    # DEL-BOM" and "6E-2134 on DEL-CCU" as the same observation and deletes one
    # of them. On today's simulated data that costs nothing, because the pools
    # happen not to overlap across routes — which is exactly what makes it
    # dangerous: it is invisible until real flight numbers arrive, and then it
    # silently discards collected fares. Adding route_code can never wrongly
    # *keep* a duplicate either, because the same flight resold on two OTAs
    # carries the same route.
    dedup_keys = ["search_date", "travel_date", "route_code", "flight_no"]

    # We keep the CHEAPEST listing for each flight. Justification: that's the
    # price a rational consumer actually faces. And because the index is a
    # RATIO against the base period, a consistent selection rule like this
    # mostly cancels out — it shifts the price LEVEL but barely touches the
    # index MOVEMENT, which is what we're measuring.
    #
    # BUT CHEAPEST ALONE IS NOT ENOUGH ONCE REAL DATA ARRIVES, and this is easy
    # to miss. Suppose the fare API returns 6E-2134 at Rs 5,299 and the
    # simulator independently invented that same flight number on that same date
    # at Rs 5,100. Sorting on price alone keeps the simulated row and throws the
    # *real observation* away — silently, with no log line, destroying the very
    # data the project exists to collect.
    #
    # So provenance outranks price: a genuinely collected observation always
    # beats a synthetic one for the same flight, and cheapest only decides
    # between rows of equal standing. That is also the statistically correct
    # preference — a measured price is evidence, a generated one is a placeholder.
    is_real = df["data_origin"].map(
        lambda origin: origin in config.real_origins()
    )
    # ascending=[False, True] => real rows first (True sorts above False when
    # descending), then cheapest first within each group.
    df = df.assign(_is_real=is_real).sort_values(
        ["_is_real", "price_inr"], ascending=[False, True]
    ).drop_duplicates(
        subset=dedup_keys, keep="first"
    ).drop(columns="_is_real")
    log.record("6. deduplicate", rows_before, len(df),
               "same flight listed on multiple sources "
               "(collected observations kept over simulated ones)")

    # --- Step 9a: hard bounds ---
    rows_before = len(df)
    df = df[
        (df["price_inr"] >= config.MIN_PLAUSIBLE_FARE)
        & (df["price_inr"] <= config.MAX_PLAUSIBLE_FARE)
    ]
    log.record("7. plausibility bounds", rows_before, len(df),
               f"outside Rs {config.MIN_PLAUSIBLE_FARE:,}-"
               f"{config.MAX_PLAUSIBLE_FARE:,}")

    # --- Step 9b: robust statistical outliers ---
    rows_before = len(df)
    # We group by route + day + window because that's the finest slice where
    # all the fares SHOULD be comparable. Comparing a 45-day-ahead fare against
    # a same-day fare would make the legitimately expensive one look like an
    # outlier, and we'd delete perfectly good data.
    #
    # groupby(...)["price_inr"].transform(fn) applies fn to each group and
    # returns a result aligned back to the ORIGINAL row order — which is what
    # makes it usable as a boolean mask.
    outlier_mask = df.groupby(
        ["route_code", "search_date", "booking_window"]
    )["price_inr"].transform(
        lambda group: flag_mad_outliers(group, config.MAD_THRESHOLD)
    )
    # The tilde ~ means "not", so this keeps the rows that are NOT outliers.
    # .astype(bool) guards against the mask coming back as object dtype.
    df = df[~outlier_mask.astype(bool)]
    log.record("8. MAD outliers", rows_before, len(df),
               f"beyond {config.MAD_THRESHOLD} robust SDs of route/day median")

    # --- Final tidy: keep only the columns downstream code needs ---
    clean = df[[
        "source", "search_date", "travel_date", "route_code",
        "airline_code", "flight_no", "days_ahead", "booking_window",
        "price_inr", "data_origin",
    ]].copy()

    # Sort chronologically so the CSV is readable and the index code can assume
    # ascending dates. reset_index(drop=True) renumbers rows 0..N and throws
    # away the old scrambled index left over from all the filtering.
    clean = clean.sort_values(["search_date", "route_code"]).reset_index(drop=True)

    kept_pct = 100 * len(clean) / log.starting_rows
    print(f"\nKept {len(clean):,} of {log.starting_rows:,} rows "
          f"({kept_pct:.1f}%)")

    return clean, log


def _read_source_file(path, expected_origin: str, description: str):
    """Read one raw CSV and guarantee it has a usable data_origin column.

    Every input file must declare, per row, whether its fares are real. Files
    written before provenance tracking existed don't have the column, so we add
    it — but we add the origin that is *true for that file*, not a global
    default, and we say on stdout that we did it.

    Args:
        path: the CSV to read.
        expected_origin: what rows in this file are, if they don't say.
        description: human-readable name for the console message.

    Returns:
        A DataFrame read entirely as strings, with a data_origin column.
    """
    # dtype=str forces pandas to read EVERY column as text. This is deliberate:
    # we want to do all the type conversion ourselves, explicitly, rather than
    # let pandas guess. Pandas' guesses are usually right and occasionally
    # catastrophic (it loves turning ID codes into numbers and dropping
    # leading zeros).
    frame = pd.read_csv(path, dtype=str)

    if "data_origin" not in frame.columns:
        frame["data_origin"] = expected_origin
        print(f"  {description}: no data_origin column, labelled all "
              f"{len(frame):,} rows as '{expected_origin}'. Re-run the "
              "generator to write it properly.")
    else:
        # A blank in an existing column is different from a missing column: it
        # means something wrote a row and failed to label it. Never guess
        # optimistically here — fall back to the pessimistic default so an
        # unlabelled row can never be counted as real.
        blanks = frame["data_origin"].isna().sum()
        if blanks:
            frame["data_origin"] = frame["data_origin"].fillna(
                config.DEFAULT_DATA_ORIGIN
            )
            print(f"  {description}: {blanks:,} rows had a blank data_origin, "
                  f"defaulted to '{config.DEFAULT_DATA_ORIGIN}'.")

    unknown = set(frame["data_origin"].unique()) - set(config.DATA_ORIGINS)
    if unknown:
        raise ValueError(
            f"{path} contains unknown data_origin values: {sorted(unknown)}.\n"
            f"Valid values are {sorted(config.DATA_ORIGINS)} "
            "(see config.DATA_ORIGINS)."
        )

    return frame


def load_raw() -> pd.DataFrame:
    """Read the generated data, plus any collected data, into one frame.

    Three possible inputs, all optional except the first:
      raw_fares.csv     - the simulated backfill (required)
      scraped_fares.csv - the scraper POC's output
      live_fares.csv    - the fare API collector's output

    They all share one schema, so they all get cleaned by one code path. That is
    the whole point of standardization: a new source costs a config entry, not a
    new codebase.
    """
    if not config.RAW_FARES_FILE.exists():
        raise FileNotFoundError(
            f"{config.RAW_FARES_FILE} not found.\n"
            "Run this first:  python -m src.generate_data"
        )

    frames = [_read_source_file(
        config.RAW_FARES_FILE, "simulated", "raw_fares.csv"
    )]

    # The scraper POC. Offline runs produce parser fixtures, not real fares, so
    # its rows are usually tagged 'sample_html' — the file itself records which.
    if config.INCLUDE_SCRAPED_DATA and config.SCRAPED_FARES_FILE.exists():
        scraped = _read_source_file(
            config.SCRAPED_FARES_FILE, "sample_html", "scraped_fares.csv"
        )
        if not scraped.empty:
            frames.append(scraped)
            counts = scraped["data_origin"].value_counts().to_dict()
            print(f"Including {len(scraped)} scraper rows {counts}.")
    elif config.SCRAPED_FARES_FILE.exists():
        print("Skipping scraped data (config.INCLUDE_SCRAPED_DATA is False).")

    # The fare API collector. THESE are the genuinely real observations.
    if config.INCLUDE_LIVE_API_DATA and config.LIVE_FARES_FILE.exists():
        live = _read_source_file(
            config.LIVE_FARES_FILE, "live_api", "live_fares.csv"
        )
        if not live.empty:
            frames.append(live)
            print(f"Including {len(live)} live API rows.")
    elif config.LIVE_FARES_FILE.exists():
        print("Skipping live API data (config.INCLUDE_LIVE_API_DATA is False).")

    combined = pd.concat(frames, ignore_index=True)

    real = combined["data_origin"].isin(config.real_origins()).sum()
    print(f"\n{len(combined):,} raw rows loaded — {real:,} genuinely collected "
          f"({100 * real / len(combined):.3f}%), the rest simulated backfill.\n")

    return combined


def build_quality_summary(clean: pd.DataFrame) -> pd.DataFrame:
    """Roll the clean table up into the handful of counts the dashboard shows.

    WHY THIS EXISTS
    ---------------
    clean_fares.csv is about 6 MB. The dashboard never displays a single row of
    it — it displays six aggregates of it, then a 200-row sample. So the app was
    parsing six megabytes on every cold start to compute numbers that fit in a
    10 KB file, and worse, it could only do that on a machine where the 6 MB file
    existed. A public deploy is a git checkout, and .gitignore correctly keeps
    generated CSVs out of git, so the deployed app had nothing to read.

    Precomputing here fixes both at once, and puts the aggregation next to the
    code that produced the data rather than in the presentation layer.

    THE SHAPE: long, not wide
    -------------------------
    One row per (dimension, key) pair:

        dimension       key           observations
        total           all           79802
        source          makemytrip    20431
        booking_window  8-21d         26902
        data_origin     simulated     79798
        search_date     2025-08-23    214
        real_by_date    2026-08-22    6

    Long format means adding a seventh breakdown later needs no new file, no new
    config path and no new loader in the dashboard — just another dimension name.
    The app filters with df[df.dimension == "source"].

    Row order within each dimension is the order the dashboard displays, so the
    app never has to re-sort. Counted dimensions keep value_counts()' descending
    order (biggest bar first); the two date dimensions stay chronological.

    A dimension may be absent entirely rather than present with zeroes — see the
    real_by_date block below for why that is the more honest encoding.
    """
    blocks = [
        pd.DataFrame({"dimension": ["total"], "key": ["all"],
                      "observations": [len(clean)]})
    ]

    for column in ("source", "data_origin", "booking_window", "route_code"):
        if column not in clean.columns:
            continue
        counts = clean[column].value_counts()
        blocks.append(pd.DataFrame({
            "dimension": column,
            # .astype(str) because the key column mixes dates, route codes and
            # source names in one column; a single dtype keeps the CSV honest.
            "key": counts.index.astype(str),
            "observations": counts.values,
        }))

    daily = clean.groupby("search_date").size().sort_index()
    blocks.append(pd.DataFrame({
        "dimension": "search_date",
        # ISO dates, so the string sort and the date sort agree. Anything
        # DD/MM would sort 01/12 before 02/01 and silently scramble the chart.
        "key": daily.index.strftime("%Y-%m-%d"),
        "observations": daily.values,
    }))

    # Per-date count of genuinely collected rows. The data_origin block above
    # answers "how much of the whole table is real"; this answers "which days",
    # which is a different and more useful question for the chart: it is what
    # lets the dashboard draw the backfilled stretch of the index differently
    # from the stretch that has real fares underneath it.
    #
    # Only dates with at least one real row are emitted. That is deliberate --
    # it means that with no live data the dimension is simply absent, the
    # dashboard's filter returns nothing, and the chart falls back to a single
    # undifferentiated line. The alternative (365 rows of zero) would cost more
    # space and still need the same emptiness check.
    real = clean[clean["data_origin"].isin(config.real_origins())]
    if not real.empty:
        real_daily = real.groupby("search_date").size().sort_index()
        blocks.append(pd.DataFrame({
            "dimension": "real_by_date",
            "key": real_daily.index.strftime("%Y-%m-%d"),
            "observations": real_daily.values,
        }))

    return pd.concat(blocks, ignore_index=True)


def main() -> None:
    config.ensure_dirs()

    raw = load_raw()
    clean, log = standardize(raw)

    clean.to_csv(config.CLEAN_FARES_FILE, index=False)
    log.to_frame().to_csv(config.CLEANING_LOG_FILE, index=False)

    summary = build_quality_summary(clean)
    summary.to_csv(config.QUALITY_SUMMARY_FILE, index=False)

    # The sample is taken from the END of the table, not the head. The clean
    # table is sorted by date, so .head() would show the oldest backfilled rows
    # and never any live ones — a "sample of the data" that structurally cannot
    # contain the most interesting rows in it.
    sample = clean.tail(config.QUALITY_SAMPLE_ROWS)
    sample.to_csv(config.CLEAN_SAMPLE_FILE, index=False)

    print(f"\nWrote clean data -> {config.CLEAN_FARES_FILE}")
    print(f"Wrote audit log  -> {config.CLEANING_LOG_FILE}")

    summary_kb = config.QUALITY_SUMMARY_FILE.stat().st_size / 1024
    clean_kb = config.CLEAN_FARES_FILE.stat().st_size / 1024
    print(f"Wrote quality summary -> {config.QUALITY_SUMMARY_FILE} "
          f"({summary_kb:,.0f} KB, vs {clean_kb:,.0f} KB for the full table — "
          "this is what the dashboard reads)")
    print(f"Wrote sample     -> {config.CLEAN_SAMPLE_FILE} "
          f"({len(sample)} rows)")

    print("\nSample of the clean table:")
    print(clean.head(6).to_string(index=False))


if __name__ == "__main__":
    main()
