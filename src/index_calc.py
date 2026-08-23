"""
src/index_calc.py
=================
Turns clean fare observations into a CPI-style index number.

This is the intellectual core of the project. Everything else is plumbing;
THIS is the part that makes it a statistics project rather than a scraping
project. Read this file properly — if you can explain this file, you can
defend the whole submission.

THE GOAL
--------
Produce a single number per day where the base period equals exactly 100, so
that "112.4" means "air travel costs 12.4% more than in the base period".
That's the same convention MoSPI uses for CPI, so the output is directly
comparable to official statistics.

THE FIVE LEVELS OF AGGREGATION
------------------------------
You cannot just average all the fares. Averaging Rs 3,000 Mumbai-Hyderabad
fares together with Rs 12,000 last-minute Delhi-Chennai fares gives you a
number that moves when your SAMPLE MIX changes, not when PRICES change. That's
the classic way to build a broken index.

So we aggregate in careful stages, comparing like with like at every step:

  Level 1  Elementary aggregate
           For each (route, day, booking window): the GEOMETRIC mean of all
           fares in that cell. This is the smallest group where all the fares
           are genuinely comparable.

  Level 2  Base price
           The same geometric mean, computed over the base period only. This
           is the denominator everything is measured against.

  Level 3  Price relative
           current elementary price / base elementary price. A pure ratio:
           1.05 means "5% dearer than base". Units cancel out, which is what
           lets us combine routes with wildly different fare levels.

  Level 4  Route index
           Combine a route's three booking windows using the booking-window
           weights, giving one index per route per day.

  Level 5  Headline index
           Combine the six routes using base-period EXPENDITURE weights
           (Laspeyres). This is the published number.

HOW TO RUN
----------
    python -m src.index_calc

Reads:   data/clean/clean_fares.csv
Writes:  data/output/airfare_index.csv, data/output/route_index.csv
"""

from __future__ import annotations

import contextlib
import io

import numpy as np
import pandas as pd

import config


# ---------------------------------------------------------------------------
# THE GEOMETRIC MEAN
# ---------------------------------------------------------------------------


def geometric_mean(values: pd.Series) -> float:
    """Average prices multiplicatively rather than additively.

    WHY NOT JUST USE THE ORDINARY (ARITHMETIC) AVERAGE?
    This is the single best question a judge can ask you, so know the answer.

    Three reasons, in order of importance:

    1. IT'S WHAT STATISTICAL AGENCIES ACTUALLY USE. Both the US BLS and
       Eurostat use a geometric mean at the elementary level for most CPI
       items. The reason is SUBSTITUTION: when IndiGo raises its Delhi-Mumbai
       fare, travellers don't all pay it — some switch to Akasa. A geometric
       mean implicitly assumes consumers shift away from what got expensive,
       which is closer to real behaviour than assuming everyone buys the same
       basket regardless of price.

    2. IT'S SYMMETRIC IN PERCENTAGE TERMS. A fare doubling (+100%) and a fare
       halving (-50%) are equal and opposite moves in reality. The arithmetic
       mean of 2.0 and 0.5 is 1.25 — it claims prices rose 25% when nothing
       actually happened on average. The geometric mean of 2.0 and 0.5 is
       exactly 1.0, which is correct. Airfares swing this violently all the
       time, so this genuinely matters here.

    3. IT'S LESS SENSITIVE TO EXTREME HIGH VALUES, giving a second line of
       defence behind the outlier filter.

    THE MATHS: the geometric mean is the nth root of the product of n values.
    Computing it that way overflows instantly (multiply 500 fares of ~5000 and
    you get a number with 1800 digits). So we use the log identity:

        geometric_mean = exp( mean( log(values) ) )

    Taking logs turns multiplication into addition, we average safely in log
    space, then exp() brings us back. Same answer, no overflow.

    Args:
        values: a Series of prices, all strictly positive.

    Returns:
        The geometric mean, or np.nan if there's nothing usable.
    """
    # .dropna() removes blanks; the > 0 filter is essential because log(0) is
    # negative infinity and log(negative) is undefined. Our upstream cleaning
    # already enforces prices >= 1200, so this is belt-and-braces.
    clean = values.dropna()
    clean = clean[clean > 0]

    if len(clean) == 0:
        return np.nan

    return float(np.exp(np.log(clean).mean()))


# ---------------------------------------------------------------------------
# LEVEL 1 - ELEMENTARY AGGREGATES
# ---------------------------------------------------------------------------


def flag_real_observations(df: pd.DataFrame) -> pd.Series:
    """True for rows whose fares were actually observed, False for fabricated.

    Which origins count as real is config's decision, not ours — see
    DATA_ORIGINS there. Today that means live_api and live_scrape are real
    while simulated and sample_html are not.

    A frame with no data_origin column is treated as entirely not-real. That is
    not laziness: the test fixtures build tiny hand-written price tables to
    check the mathematics, and they should exercise the ordinary single-regime
    path rather than being forced to carry provenance they do not care about.
    """
    if "data_origin" not in df.columns:
        return pd.Series(False, index=df.index)
    return df["data_origin"].isin(config.real_origins())


def compute_elementary_prices(df: pd.DataFrame) -> pd.DataFrame:
    """Collapse individual fares into one price per route/day/booking window.

    An "elementary aggregate" is CPI jargon for the smallest bucket where you
    average actual prices. Ours is (route, collection day, booking window) —
    for example "all Delhi-Mumbai fares collected on 12 June for travel 8-21
    days out". Every fare in that bucket is genuinely comparable, so averaging
    them is meaningful.

    We deliberately average ACROSS airlines inside the bucket. That's correct:
    the index should measure the cost of flying Delhi-Mumbai, not the cost of
    flying one specific carrier. If everyone abandons an expensive airline for
    a cheap one, the real cost of the journey fell, and the index should show
    that.

    We do NOT average across data origins inside the bucket. Simulated backfill
    and collected fares are two different measurement systems that happen to
    describe the same journey, and on this project's first real collection day
    the collected fares came in 1.2x to 1.9x above the simulated level for the
    same booking window. Pooling them would bury that step inside a geometric
    mean and quietly report it as a price movement. So the regime is part of the
    grouping key, and compute_base_prices() links the two series instead.

    Returns:
        DataFrame with columns: route_code, search_date, booking_window,
        is_real, elementary_price, n_observations
    """
    df = df.copy()
    df["is_real"] = flag_real_observations(df)

    cell_keys = ["route_code", "search_date", "booking_window"]
    grouped = df.groupby(cell_keys + ["is_real"])

    # .agg() applies several summary functions at once and names the outputs.
    # Passing our own function to it means each group's price column gets fed
    # into geometric_mean() one group at a time.
    elementary = grouped.agg(
        elementary_price=("price_inr", geometric_mean),
        n_observations=("price_inr", "size"),
    ).reset_index()   # turn the group keys back into normal columns

    # Thin cells are unreliable: a "geometric mean" of 2 fares is noise, not a
    # price signal, and it makes the index chart jump around for no reason.
    # Real agencies enforce a minimum sample size per elementary aggregate too.
    #
    # The threshold lives in config.py rather than here because it is a business
    # decision, not an implementation detail — the same reason the weights and
    # the outlier threshold live there. It was hardcoded to 5 in this function
    # for a while, which meant METHODOLOGY.md documented a rule that config.py,
    # the file everyone is told to read first, said nothing about.
    min_observations = config.MIN_OBSERVATIONS_PER_CELL
    before = len(elementary)
    elementary = elementary[elementary["n_observations"] >= min_observations]
    dropped = before - len(elementary)

    if dropped:
        print(f"  Dropped {dropped} thin cells with < {min_observations} "
              f"observations (unreliable averages)")

    # Each regime had to clear the threshold on its own strength above. That is
    # the strict reading and the right one: three collected fares do not become
    # trustworthy by sitting in a bucket next to two hundred invented ones.
    #
    # Where both regimes survive for the same cell, the collected fares win and
    # the simulated ones are discarded — backfill exists to cover days we could
    # not observe, so it has no business competing with a day we did.
    both = elementary.duplicated(subset=cell_keys, keep=False).sum()
    if both:
        elementary = (elementary
                      .sort_values(cell_keys + ["is_real"])
                      .drop_duplicates(subset=cell_keys, keep="last"))
        print(f"  {both // 2} cells had both collected and simulated fares; "
              f"kept the collected ones")

    return elementary.reset_index(drop=True)


# ---------------------------------------------------------------------------
# LEVEL 2 - BASE PERIOD PRICES
# ---------------------------------------------------------------------------


def link_collected_series(elementary: pd.DataFrame,
                          base: pd.DataFrame) -> pd.DataFrame:
    """Give each collected-fare series its own base price, linked at the changeover.

    THE PROBLEM THIS SOLVES
    Simulated backfill and collected fares are not on the same level. On the
    first real collection day here (23 August 2026) observed fares sat between
    1.2x and 1.9x above the simulated base for the identical booking window,
    because the simulator's starting fares were guesses and some were badly
    low. Indexing both regimes against one base price made the headline jump
    47% in a day. Nothing in the arithmetic was wrong; the mistake was
    comparing price *levels* across a change of measurement system at all.

    THE STANDARD FIX
    Statistical agencies hit this constantly — a shop closes, a product is
    replaced, a survey moves from clipboards to a website — and the answer is
    always linking (also called splicing, or chaining at the overlap). You
    accept that the two segments' levels are not comparable, and you carry only
    the *movements* measured inside each segment across the join. The new
    segment is anchored so that at the changeover it continues the old series
    rather than stepping away from it.

    THE ALGEBRA, AND WHY IT LANDS HERE
    Linking means multiplying the collected segment's relatives by
        f = relative_simulated(last simulated day) / relative_raw(first real day)
    Expand both relatives and the shared base price cancels:
        f = P_simulated(last day) / P_collected(first day)
    So instead of post-processing the index we can hand the collected regime its
    own base price:
        base_collected = base_simulated x P_collected(D0) / P_simulated(D_last)
    and every level above this function stays exactly as it was. That is worth
    more than the tidiness: the linked series is then a first-class citizen of
    the same five-level pipeline, so the renormalisation, the contributions and
    the dashboard all keep working without knowing linking happened.

    We link per (route, booking window), not per route or per day, because that
    is the granularity at which the source actually changes. Linking one level
    up would mix a collected 8-21d relative with simulated 0-7d relatives
    inside the same day and reintroduce the same break.

    THE ASSUMPTION, STATED
    With no overlap period — we cannot go back and collect yesterday — the link
    compares adjacent observations and therefore assumes no genuine price change
    between the last simulated day and the first collected one. That is
    acceptable here precisely because the earlier series is fabricated: there is
    no true movement to lose. It would be a real limitation if both segments
    were observed.

    Returns:
        DataFrame with columns route_code, booking_window, is_real, base_price,
        holding one row per collected series that could be linked. Empty when
        there are no collected fares yet.
    """
    columns = ["route_code", "booking_window", "is_real", "base_price"]
    if not elementary["is_real"].any():
        return pd.DataFrame(columns=columns)

    anchors = base.set_index(["route_code", "booking_window"])["base_price"]
    linked, unlinkable = [], []

    print("  Collected fares present — linking each series onto the simulated "
          "level at its changeover:")

    for (route, window), cell in elementary.groupby(["route_code",
                                                     "booking_window"]):
        real = cell[cell["is_real"]].sort_values("search_date")
        if real.empty:
            continue

        changeover = real["search_date"].iloc[0]
        prior = cell[(~cell["is_real"]) &
                     (cell["search_date"] < changeover)].sort_values("search_date")

        if prior.empty or (route, window) not in anchors.index:
            # No simulated history to link onto. Cannot be indexed, and must not
            # be silently indexed against the wrong level either — say so.
            unlinkable.append(f"{route} {window}")
            continue

        last_simulated = float(prior["elementary_price"].iloc[-1])
        first_collected = float(real["elementary_price"].iloc[0])
        factor = first_collected / last_simulated

        linked.append({
            "route_code": route,
            "booking_window": window,
            "is_real": True,
            "base_price": float(anchors.loc[(route, window)]) * factor,
        })
        print(f"    {route} {window}: linked at {changeover.date()} — "
              f"collected {first_collected:,.0f} against simulated "
              f"{last_simulated:,.0f}, a {(factor - 1) * 100:+.1f}% level "
              f"difference absorbed into the link")

    if unlinkable:
        print(f"  WARNING: no simulated history to link onto for "
              f"{', '.join(unlinkable)} — those collected cells cannot be "
              f"indexed and are excluded from the index")

    return pd.DataFrame(linked, columns=columns)


def compute_base_prices(elementary: pd.DataFrame) -> pd.DataFrame:
    """Work out the base-period price for each route + booking window.

    The base period is the first config.BASE_PERIOD_DAYS days of collection.
    We average the elementary prices across those days to get one stable
    reference price per (route, window).

    Using a fortnight rather than a single day matters: pick one day and you
    might accidentally anchor the whole index to a public holiday, which would
    make every subsequent day look artificially cheap. Averaging washes that
    out. A real CPI uses a full base YEAR for exactly the same reason.

    Collected-fare series get a second, linked base price on top of this — see
    link_collected_series() for why they cannot share one.

    Returns:
        DataFrame with columns: route_code, booking_window, is_real, base_price
    """
    # The base period runs from the earliest collection date forwards.
    first_date = elementary["search_date"].min()
    base_end = first_date + pd.Timedelta(days=config.BASE_PERIOD_DAYS - 1)

    base_rows = elementary[elementary["search_date"] <= base_end]

    print(f"  Base period: {first_date.date()} to {base_end.date()} "
          f"({config.BASE_PERIOD_DAYS} days, {len(base_rows)} elementary cells)")

    base = base_rows.groupby(["route_code", "booking_window"]).agg(
        base_price=("elementary_price", "mean")
    ).reset_index()

    # The base period predates collection by a year here, so it is entirely
    # backfill and this label is honest. Should collection ever begin inside the
    # base period, that series needs no link — it would be observed from the
    # start — and link_collected_series() correctly declines to invent one.
    base["is_real"] = False

    linked = link_collected_series(elementary, base)
    if not linked.empty:
        base = pd.concat([base, linked], ignore_index=True)

    return base[["route_code", "booking_window", "is_real", "base_price"]]


# ---------------------------------------------------------------------------
# LEVELS 3 & 4 - PRICE RELATIVES AND THE ROUTE INDEX
# ---------------------------------------------------------------------------


def compute_route_index(elementary: pd.DataFrame, base: pd.DataFrame) -> pd.DataFrame:
    """Build one index number per route per day.

    Level 3: divide each elementary price by its matching base price to get a
    pure ratio (a "price relative").

    Level 4: combine a route's three booking windows into one number using the
    booking-window weights from config, then multiply by 100.

    THE RE-NORMALISATION SUBTLETY
    If one booking window has no data on some day (all its cells were too thin,
    say), we must NOT just add up the weights we have — they'd sum to less than
    1 and the index would dip for a purely mechanical reason, looking exactly
    like a genuine price fall. Instead we rescale the available weights so they
    sum to 1 again. This is what "weighted average over available cells" means,
    and handling it is the difference between an index that's robust to missing
    data and one that lies to you.

    Returns:
        DataFrame with columns: search_date, route_code, route_index
    """
    # merge() is a SQL-style join. how="inner" keeps only rows that matched on
    # ALL keys, so any elementary cell with no base price is dropped (it can't
    # be indexed against anything).
    #
    # is_real is a join key, not a passenger: it is what makes each regime
    # divide by its own base price. Because the collected regime's base was
    # linked at the changeover (see link_collected_series), the ratio below is
    # already on the simulated series' scale, and every level above this line
    # can stay ignorant of the whole business.
    merged = elementary.merge(
        base, on=["route_code", "booking_window", "is_real"], how="inner"
    )

    # Level 3: the price relative.
    merged["price_relative"] = merged["elementary_price"] / merged["base_price"]

    # Attach each window's weight by looking it up in config.
    # .map() on a Series replaces each value using a dict.
    window_weights = {k: v["weight"] for k, v in config.BOOKING_WINDOWS.items()}
    merged["window_weight"] = merged["booking_window"].map(window_weights)

    def weighted_route_index(group: pd.DataFrame) -> float:
        """Weighted mean of price relatives, re-normalised, scaled to 100."""
        weights = group["window_weight"]
        relatives = group["price_relative"]

        total_weight = weights.sum()
        if total_weight == 0:
            return np.nan

        # Dividing by total_weight is the re-normalisation described above.
        return 100.0 * float((relatives * weights).sum() / total_weight)

    # include_groups=False is needed on pandas 2.2+ to stop it warning about
    # passing the grouping columns into the function. We only use the value
    # columns inside, so excluding them changes nothing.
    try:
        route_index = merged.groupby(["search_date", "route_code"]).apply(
            weighted_route_index, include_groups=False
        )
    except TypeError:
        # Older pandas doesn't accept include_groups. Fall back gracefully so
        # this runs on whatever version is on the demo machine.
        route_index = merged.groupby(["search_date", "route_code"]).apply(
            weighted_route_index
        )

    # .rename() names the resulting column; reset_index() flattens the group
    # keys back into ordinary columns.
    return route_index.rename("route_index").reset_index()


# ---------------------------------------------------------------------------
# LEVEL 5 - THE HEADLINE INDEX
# ---------------------------------------------------------------------------


def compute_headline_index(route_index: pd.DataFrame) -> pd.DataFrame:
    """Combine the six route indices into the single published number.

    THE FORMULA (Laspeyres, weighted price-relative form):

        Index_t = SUM over routes of ( w_i  x  I_i,t )

    where w_i is route i's share of base-period expenditure, and I_i,t is that
    route's index on day t.

    WHY EXPENDITURE WEIGHTS?
    Because the index should reflect what actually happens to travellers'
    wallets. A 10% rise on Delhi-Mumbai (383k passengers a month at Rs 5,200)
    hurts far more in aggregate than a 10% rise on Mumbai-Hyderabad (100k at
    Rs 3,900). Weighting by passengers x fare = money spent captures that.

    Weighting by passengers alone would under-count expensive long routes;
    weighting by fare alone would ignore how many people actually fly. The
    product is the right quantity, and it's what MoSPI and the BLS both use.

    We also compute each route's CONTRIBUTION to the total change, which is how
    real CPI releases explain themselves ("of the 4.1 point rise, 1.8 points
    came from Delhi-Mumbai"). It's the most quotable output of the whole
    project.

    Returns:
        DataFrame with the headline index plus changes and contributions.
    """
    weights = config.expenditure_weights()

    # .pivot() reshapes long data into wide: one row per date, one column per
    # route, index values in the cells. That makes the weighted sum a simple
    # column-wise operation.
    wide = route_index.pivot(
        index="search_date", columns="route_code", values="route_index"
    )

    # Only weight the routes that actually appear in the data.
    present_routes = [r for r in wide.columns if r in weights]
    weight_series = pd.Series({r: weights[r] for r in present_routes})

    # Re-normalise for the same reason as before: if a route is missing on some
    # day, we must not let the weights sum to less than 1.
    weight_series = weight_series / weight_series.sum()

    # Multiply every route column by its weight, then sum across the row.
    # axis=1 means "sum across columns, giving one number per row (per date)".
    # min_count=1 stops pandas returning 0.0 for an all-missing row; we want
    # NaN there, because 0 would look like a catastrophic price collapse.
    weighted = wide[present_routes].mul(weight_series, axis=1)
    headline = weighted.sum(axis=1, min_count=1)

    result = pd.DataFrame({
        "date": headline.index,
        "index_value": headline.values,
    })

    # --- Derived reporting columns ---

    # A 7-day rolling mean. Daily fare data is genuinely noisy, and an official
    # CPI is monthly, so the smoothed line is the fairer comparison to official
    # statistics. We show BOTH: raw proves the pipeline is live and reactive,
    # smoothed proves the underlying trend. min_periods=1 means the first six
    # days still get a value instead of being blank.
    result["index_smoothed"] = (
        result["index_value"].rolling(window=7, min_periods=1).mean()
    )

    # .pct_change() computes (today - yesterday) / yesterday. x100 for percent.
    #
    # fill_method=None is not optional here, for two separate reasons. First,
    # pandas' historical default was fill_method="pad", which forward-fills gaps
    # BEFORE differencing: a day with no collection would inherit yesterday's
    # index and then report a 0.00% change, which asserts "fares did not move"
    # on a day we know nothing about. NaN is the honest answer. Second, that
    # default is deprecated and slated for removal, so leaving it implicit means
    # the deployed app starts emitting warnings and then breaks outright on a
    # pandas upgrade we do not control.
    result["dod_change_pct"] = result["index_value"].pct_change(
        fill_method=None) * 100

    # Change vs the base period. Because base == 100 by construction, the
    # inflation rate is just the index minus 100.
    result["change_vs_base_pct"] = result["index_value"] - 100.0

    # 30-day change: how much has it moved over the last month? Same
    # fill_method=None reasoning as the day-over-day column above.
    result["mom_change_pct"] = result["index_value"].pct_change(
        periods=30, fill_method=None) * 100

    # Round for presentation. Two decimals matches how CPI is published.
    for column in ("index_value", "index_smoothed", "dod_change_pct",
                   "change_vs_base_pct", "mom_change_pct"):
        result[column] = result[column].round(2)

    return result


def compute_contributions(route_index: pd.DataFrame) -> pd.DataFrame:
    """Work out how many index points each route contributed to the total move.

    This answers "WHY did the index move?", which is the question every judge
    asks after "how does it work?".

        contribution_i = w_i  x  (I_i,latest - 100)

    The contributions sum to the headline index's total change from base, which
    is a nice property: it means the explanation is exact, not approximate.

    Returns:
        DataFrame with one row per route, sorted by contribution.
    """
    weights = config.expenditure_weights()
    latest_date = route_index["search_date"].max()
    latest = route_index[route_index["search_date"] == latest_date].copy()

    latest["weight"] = latest["route_code"].map(weights)
    latest["route_change_pct"] = latest["route_index"] - 100.0
    latest["contribution_points"] = latest["weight"] * latest["route_change_pct"]
    latest["route_name"] = latest["route_code"].map(
        {code: info["name"] for code, info in config.ROUTES.items()}
    )

    columns = ["route_code", "route_name", "weight", "route_index",
               "route_change_pct", "contribution_points"]

    return (latest[columns]
            .sort_values("contribution_points", ascending=False)
            .round(3)
            .reset_index(drop=True))


def describe_changeover(elementary: pd.DataFrame, base: pd.DataFrame,
                        headline: pd.DataFrame) -> dict | None:
    """Decompose the index step on the first day of collected fares.

    Linking removes the price-LEVEL break between the two data sources, but it
    cannot remove a change in what the basket contains. The free-tier call
    budget affords one travel date per route per day, so a collection day holds
    exactly one booking window while a simulated day holds all three. The day's
    route index therefore renormalises onto that single window — working as
    designed, but not composition-comparable with the day before it.

    Rather than hide that, this measures it: recompute the previous day using
    only the windows the changeover day actually contains, which is the one
    like-for-like comparison available. A correct link makes that comparison
    read zero, and whatever is left is the composition step, reported as such.

    Returned as data rather than printed text so the tests can assert on the
    decomposition itself.

    Returns:
        None when no fares have been collected yet, otherwise a dict of
        changeover date, the windows collected, and the published, like-for-like
        and composition changes in percent.
    """
    real = elementary[elementary["is_real"]]
    if real.empty:
        return None

    changeover = real["search_date"].min()
    earlier = headline[headline["date"] < changeover]
    if earlier.empty:
        return None            # collection started on day one; nothing to link

    previous = earlier["date"].max()
    published_prev = float(
        headline.loc[headline["date"] == previous, "index_value"].iloc[0])
    published_now = float(
        headline.loc[headline["date"] == changeover, "index_value"].iloc[0])

    windows = sorted(real.loc[real["search_date"] == changeover,
                              "booking_window"].unique())
    narrowed = elementary[elementary["booking_window"].isin(windows)]
    with contextlib.redirect_stdout(io.StringIO()):
        narrow_headline = compute_headline_index(
            compute_route_index(narrowed, base))
    row = narrow_headline.loc[narrow_headline["date"] == previous, "index_value"]
    if row.empty:
        return None
    narrow_prev = float(row.iloc[0])

    return {
        "changeover": changeover,
        "previous": previous,
        "windows": windows,
        "published_change_pct": (published_now / published_prev - 1) * 100,
        "like_for_like_pct": (published_now / narrow_prev - 1) * 100,
        "composition_pct": (narrow_prev / published_prev - 1) * 100,
    }


# ---------------------------------------------------------------------------
# ORCHESTRATION
# ---------------------------------------------------------------------------


def build_index() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Run the whole calculation and return (headline_index, route_index)."""
    if not config.CLEAN_FARES_FILE.exists():
        raise FileNotFoundError(
            f"{config.CLEAN_FARES_FILE} not found.\n"
            "Run this first:  python -m src.standardize"
        )

    # parse_dates=[...] tells pandas to read that column as datetimes rather
    # than strings, so date arithmetic works immediately.
    df = pd.read_csv(config.CLEAN_FARES_FILE, parse_dates=["search_date",
                                                           "travel_date"])
    print(f"Loaded {len(df):,} clean observations.\n")

    print("Level 1 - elementary aggregates (geometric mean per route/day/window)")
    elementary = compute_elementary_prices(df)
    print(f"  Built {len(elementary):,} elementary cells\n")

    print("Level 2 - base period prices")
    base = compute_base_prices(elementary)
    print(f"  Established {len(base)} base prices\n")

    print("Levels 3 & 4 - price relatives and route indices")
    route_index = compute_route_index(elementary, base)
    print(f"  Built {len(route_index):,} route-day index values\n")

    print("Level 5 - headline Laspeyres index")
    headline = compute_headline_index(route_index)
    print(f"  Built {len(headline)} daily index values\n")

    step = describe_changeover(elementary, base, headline)
    if step:
        print(f"Changeover on {step['changeover'].date()} — decomposing the step")
        print(f"  Booking windows collected that day: "
              f"{', '.join(step['windows'])}")
        print(f"  Published day-over-day             : "
              f"{step['published_change_pct']:+.2f}%")
        print(f"  Of which price movement            : "
              f"{step['like_for_like_pct']:+.2f}%   "
              f"(like-for-like on the same windows; a correct link reads 0.00)")
        print(f"  Of which basket composition        : "
              f"{step['composition_pct']:+.2f}%   "
              f"(the basket narrows to the collected window)\n")

    return headline, route_index


def main() -> None:
    config.ensure_dirs()

    headline, route_index = build_index()

    headline.to_csv(config.INDEX_FILE, index=False)
    route_index.to_csv(config.ROUTE_INDEX_FILE, index=False)

    print(f"Wrote headline index -> {config.INDEX_FILE}")
    print(f"Wrote route indices  -> {config.ROUTE_INDEX_FILE}")

    # --- A readable summary, and a set of sanity checks ---
    print("\n" + "=" * 66)
    print("AIRFARE CPI INDEX - SUMMARY")
    print("=" * 66)

    base_mean = headline["index_value"].head(config.BASE_PERIOD_DAYS).mean()
    latest = headline.iloc[-1]

    print(f"Base period mean      : {base_mean:.2f}   (must be ~100.00)")
    print(f"Latest index          : {latest['index_value']:.2f}  "
          f"on {latest['date'].date()}")
    print(f"Change vs base        : {latest['change_vs_base_pct']:+.2f}%")
    print(f"Day-over-day          : {latest['dod_change_pct']:+.2f}%")
    print(f"Highest              : {headline['index_value'].max():.2f}")
    print(f"Lowest               : {headline['index_value'].min():.2f}")

    print("\nRoute contributions to the latest reading:")
    print(compute_contributions(route_index).to_string(index=False))

    # This assertion is your safety net. If the base period doesn't average to
    # ~100, the index is broken and you want to know NOW, not on stage.
    assert abs(base_mean - 100.0) < 1.0, (
        f"Base period should average ~100 but got {base_mean:.2f}. "
        "The index is misanchored — check compute_base_prices()."
    )
    print("\nSanity check passed: base period anchors to 100.")


if __name__ == "__main__":
    main()
