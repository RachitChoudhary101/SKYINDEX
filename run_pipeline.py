"""
run_pipeline.py
===============
Runs the whole pipeline in one command.

    python run_pipeline.py

That's the only command you need to remember. It regenerates the data, cleans
it, and rebuilds the index, printing what happened at each stage. Then start the
dashboard separately:

    streamlit run app.py

WHY HAVE THIS FILE AT ALL?
Because "run these three modules in the right order" is exactly the kind of
instruction that gets fumbled under pressure. One entry point means you cannot
demo a half-updated pipeline where the index was built from yesterday's clean
data. It also documents the dependency order in executable form: anyone reading
this file learns how the project fits together in thirty seconds.

USEFUL FLAGS
------------
    python run_pipeline.py --skip-generate    # reuse existing raw data
    python run_pipeline.py --with-scraper     # also run the offline scraper demo
    python run_pipeline.py --with-live        # also fetch REAL fares (spends API calls)

A NOTE ON --with-live
---------------------
Every other stage in this pipeline is free and repeatable: run it twice and you
get the same answer, having spent nothing. --with-live is the one exception. It
sends real requests against a metered free trial, and those calls do not come
back. The lifetime budget in config.FARE_API_TOTAL_CALL_BUDGET is what stops a
rehearsal loop from quietly draining it, but the flag is opt-in for a reason:
the default `python run_pipeline.py` must always be safe to run in front of an
audience.
"""

from __future__ import annotations

import argparse
import sys
import time

import config


def banner(text: str) -> None:
    """Print a visually obvious stage header.

    Worth the four lines: during a live demo you want the person watching to be
    able to see which stage the terminal is in without reading closely.
    """
    print()
    print("=" * 70)
    print(f"  {text}")
    print("=" * 70)


def run_module_main(module, argv: list[str]):
    """Call a submodule's main() with a controlled sys.argv.

    Each stage module has its own argparse, and argparse reads sys.argv straight
    off the process. Left alone, `run_pipeline.py --with-live` would hand
    `--with-live` to the collector, which has never heard of it, and argparse
    would call sys.exit(2) — killing the whole pipeline over a flag that was
    never meant for it.

    The restore is in a finally block so that a stage raising an exception
    cannot leave argv corrupted for the stages after it.
    """
    saved_argv = sys.argv
    sys.argv = argv
    try:
        return module.main()
    finally:
        sys.argv = saved_argv


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the full airfare CPI pipeline."
    )
    parser.add_argument(
        "--skip-generate", action="store_true",
        help="Reuse the existing raw data instead of regenerating it.",
    )
    parser.add_argument(
        "--with-scraper", action="store_true",
        help="Also run the offline scraper demo before standardizing.",
    )
    parser.add_argument(
        "--with-live", action="store_true",
        help="Also collect REAL fares from the API before standardizing. "
             "Spends metered API calls.",
    )
    parser.add_argument(
        "--live-max-calls", type=int, default=None,
        help="Cap the calls --with-live may spend this run.",
    )
    args = parser.parse_args()

    if args.live_max_calls is not None and not args.with_live:
        print("! --live-max-calls only means something alongside --with-live.")
        print("  Nothing would have been collected, so this is almost certainly")
        print("  not what you meant. Add --with-live, or drop the cap.")
        return 1

    start_time = time.time()
    config.ensure_dirs()

    # Problems found mid-run get collected here and reprinted at the end. The
    # standardizer and index calculator emit a couple of hundred lines between
    # them, so a warning printed during stage 1b is off the top of the screen by
    # the time the run finishes. Anything the user must act on has to appear
    # after the last line of output, not before it.
    warnings: list[str] = []

    # Imports happen here rather than at the top of the file so that a broken
    # module surfaces as a clear error inside its own labelled stage, instead of
    # an import traceback before any output appears.
    banner("STAGE 1 of 3 — COLLECT")

    if args.skip_generate:
        if not config.RAW_FARES_FILE.exists():
            print(f"! --skip-generate was passed but {config.RAW_FARES_FILE}")
            print("  doesn't exist yet. Run without the flag first.")
            return 1
        print(f"Skipping generation, reusing {config.RAW_FARES_FILE}")
    else:
        from src import generate_data
        generate_data.main()

    if args.with_scraper:
        banner("STAGE 1b — LIVE COLLECTOR (offline demo mode)")
        from src import scraper_poc
        run_module_main(scraper_poc, ["scraper_poc"])

    if args.with_live:
        banner("STAGE 1c — REAL FARE COLLECTION (spends API calls)")
        from src import collect_fares

        collector_argv = ["collect_fares"]
        if args.live_max_calls is not None:
            collector_argv += ["--max-calls", str(args.live_max_calls)]

        if config.INCLUDE_LIVE_API_DATA:
            exit_code = run_module_main(collect_fares, collector_argv)
            if exit_code != 0:
                # Deliberately NOT fatal. The index is still computable from the
                # backfill, and aborting here would mean a dead API key takes the
                # whole demo down. But it must not pass unremarked either — a
                # silent collection failure is exactly how you end up presenting
                # yesterday's numbers as today's.
                warnings.append(
                    "--with-live was requested but collected nothing. The index "
                    "above therefore contains no new real fares. Scroll up to "
                    "stage 1c for the reason, or run: "
                    "python -m src.probe_fare_api --offline"
                )
        else:
            # Reading the flag here rather than inside the collector keeps the
            # switch honest: config says these rows are excluded downstream, so
            # spending calls to fetch them would be pure waste.
            print("config.INCLUDE_LIVE_API_DATA is False, so live rows would be")
            print("ignored by the standardizer anyway. Skipping the calls.")
            warnings.append(
                "--with-live did nothing because config.INCLUDE_LIVE_API_DATA "
                "is False. Set it to True to collect real fares."
            )

    banner("STAGE 2 of 3 — STANDARDIZE")
    from src import standardize
    standardize.main()

    banner("STAGE 3 of 3 — CALCULATE INDEX")
    from src import index_calc
    index_calc.main()

    elapsed = time.time() - start_time

    banner("PIPELINE COMPLETE")
    print(f"Finished in {elapsed:.1f} seconds.\n")
    print("Outputs:")
    for path in (config.RAW_FARES_FILE, config.SCRAPED_FARES_FILE,
                 config.LIVE_FARES_FILE, config.CLEAN_FARES_FILE,
                 config.CLEANING_LOG_FILE, config.INDEX_FILE,
                 config.ROUTE_INDEX_FILE):
        if path.exists():
            size_kb = path.stat().st_size / 1024
            # .relative_to() prints a short path instead of the full absolute
            # one, which keeps the output readable.
            print(f"  {path.relative_to(config.PROJECT_ROOT)}  ({size_kb:,.0f} KB)")

    if warnings:
        print()
        print("!" * 70)
        print(f"  {len(warnings)} WARNING(S) — the index was built, but read these")
        print("!" * 70)
        for note in warnings:
            print(f"  - {note}")

    print("\nNow launch the dashboard:")
    print("    streamlit run app.py")

    # Three distinct exit codes, because two different audiences read them.
    #   0 - everything asked for was delivered
    #   1 - the pipeline could not run at all (no index was produced)
    #   2 - the index was produced, but a stage you explicitly asked for failed
    #
    # Code 2 exists for the scheduled-run case. A cron job that collects fares
    # every morning sees only the exit code; if a dead API key still exited 0,
    # the collection could stay broken for weeks while the dashboard kept
    # serving a frozen "live" series. A human running this interactively gets
    # the warning block above instead.
    return 2 if warnings else 0


if __name__ == "__main__":
    sys.exit(main())
