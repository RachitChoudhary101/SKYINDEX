# Real-Time Airfare CPI Index

An automated pipeline that collects domestic airfare prices, standardizes messy multi-source data into one schema, and computes a CPI-style price index for air travel in India.

**Smart India Hackathon · Problem Statement 56 · Ministry of Statistics and Programme Implementation**

---

## Quick start

Two commands. From this folder:

```bash
pip install -r requirements.txt
python run_pipeline.py
```

That generates a year of fare data, cleans it, and builds the index — about 20 seconds. Then launch the dashboard:

```bash
streamlit run app.py
```

A browser opens at `http://localhost:8501`.

If `streamlit` is not recognised as a command, use `python -m streamlit run app.py` instead.

---

## What it does

```
Collectors — simulator, HTML parser, fare API
        │  raw_fares.csv / scraped_fares.csv / live_fares.csv
        │  4 date formats, 4 price formats, duplicates, blanks, outliers,
        │  and a data_origin label on every single row
        ▼
Standardizer
        │  clean_fares.csv + cleaning_log.csv — one schema, every rule audited
        │  quality_summary.csv — the counts the dashboard reads
        ▼
Index calculator
        │  airfare_index.csv + route_index.csv — Laspeyres, base = 100
        ▼
Dashboard
```

The pipeline covers six domestic trunk routes and five airlines, generates a full year of daily observations, and produces a daily index anchored to 100 in the base period. Three collectors write into the same seven-column schema, which is what lets the standardizer treat a simulated row, a parsed HTML row and a live API row identically — the only thing distinguishing them downstream is the `data_origin` label they carry.

---

## Project layout

| File | What it does |
|---|---|
| `config.py` | **Start here.** Every route, weight, airline, threshold and business decision. |
| `run_pipeline.py` | Runs all three stages in order. The only command you need. |
| `app.py` | The Streamlit dashboard — four tabs. |
| `src/generate_data.py` | Creates realistic, deliberately messy multi-source fare data. |
| `src/standardize.py` | Cleans it into one schema, logging every transformation and removal. |
| `src/index_calc.py` | The index mathematics. **The most important file in the project.** |
| `src/fare_source.py` | Vendor adapter for the fare API, plus the API call budget. |
| `src/probe_fare_api.py` | Spends one API call and reports exactly what came back. |
| `src/collect_fares.py` | Collects real fares for the whole basket, within budget. |
| `src/scraper_poc.py` | HTML fare parser, proof-of-concept. |
| `tests/` | 150 tests. Stdlib `unittest`, no extra packages, no network, no API calls. |
| `BUILD_PLAN.md` | Hour-by-hour schedule, demo script, extension ideas. |
| `METHODOLOGY.md` | The formula, its justification, limitations, and a judge question bank. |
| `DEPLOY.md` | Publishing the dashboard to a public URL. |

Data lands in `data/raw/`, `data/clean/`, and `data/output/`. Those folders are created automatically.

---

## Tests

```bash
python -m unittest discover -s tests -t .        # all 140
python -m unittest tests.test_index_calc -v      # one module, verbosely
```

No pytest, no plugins, nothing to install: the suite runs on a plain Python with pandas already present. It makes no network requests and spends no API calls, which matters because a good deal of what it checks *is* the call budget — a suite that burned free-trial quota to verify quota protection would defeat its own purpose. It also passes on a checkout where the pipeline has never run and `data/` is empty, so it can be run before anything else.

The tests worth knowing about are the ones that check claims this project makes out loud. `test_index_calc.py` proves the base period equals 100 by construction, that a uniform 10% rise reads as exactly 110 whatever the weights are, that a missing booking window renormalises instead of faking a price fall, and that the route contributions sum to the headline move exactly rather than approximately. `test_config.py` recomputes the expenditure weights from passengers times fare, so the claim that they are expenditure shares is checkable rather than asserted. `test_standardize.py` covers the two deduplication bugs that were actually shipped here, and demonstrates the sample where a mean-and-sigma outlier rule hides the outlier that MAD still catches.

`test_dashboard.py` is the unusual one. A Streamlit script has no functions to import, so the suite bundles small stubs for `streamlit` and `plotly` in `tests/stubs/`, points the config file paths at a temporary directory, and executes the real `app.py` top to bottom — then asserts on the figures it built. That is what allowed the chart's live-versus-backfill split to be verified before any API key existed: a scenario simply declares that collected fares exist, and the code path runs. What the stubs cannot check is rendering, and that limitation is stated in `METHODOLOGY.md` rather than glossed over.

---

## Other commands

```bash
python run_pipeline.py --skip-generate    # reuse existing raw data (faster)
python run_pipeline.py --with-scraper     # also run the HTML parser demo
python run_pipeline.py --with-live        # also collect real fares (spends API calls)

python -m src.generate_data               # run one stage at a time
python -m src.standardize
python -m src.index_calc

python -m src.scraper_poc                 # offline: parses bundled sample HTML
python -m src.scraper_poc --live --url "https://..." --route DEL-BOM
```

Collecting real fares needs an API key. Copy `.env.example` to `.env`, paste the key in, and then work up in order of cost:

```bash
python -m src.probe_fare_api --show-url   # 0 calls: check the request looks right
python -m src.probe_fare_api              # 1 call:  save and inspect the real reply
python -m src.probe_fare_api --offline     # 0 calls: re-run the parser on that reply
python -m src.collect_fares --dry-run     # 0 calls: show the collection plan
python -m src.collect_fares               # up to 6 calls: collect the basket
```

That ordering is the point rather than an accident. The free trial is a fixed total number of calls, so the probe saves the vendor's raw reply to disk and `--offline` re-runs the parser against that saved copy for free, as many times as it takes. Never iterate a parser against a live metered endpoint. A lifetime call counter in `data/raw/_api_call_count.json` enforces the ceiling across runs, and counts a call when it is *attempted*, because a rejected request still reached the vendor and is usually still metered.

The scraper defaults to **offline mode** and makes no network request, so the parsing logic always demos successfully — but note that offline rows are labelled `data_origin = "sample_html"`, not real collected fares, precisely so this distinction cannot be blurred. Live mode checks `robots.txt` and refuses disallowed paths. Read the target site's Terms of Service before using it — `robots.txt` permission is not legal permission.

---

## Results on the bundled data

Base period equals 100.0 by construction, and the pipeline asserts this on every run — if the base period does not average ~100, the index is misanchored and it fails loudly rather than presenting a wrong number.

The index reaches roughly 120 at seasonal peaks (the April–May summer holiday period, Dussehra–Diwali in October–November, and Christmas–New Year) and troughs near 95 in the January–February low season, ending at 104.51 — but read that ending carefully: 2.30 of those points are the basket-composition step at the changeover to collected fares, not a price movement, and `python -m src.index_calc` prints the decomposition rather than making you work it out. Around 12.3% of raw rows are removed during cleaning, each with a logged reason.

The audit trail records collapsing 120 distinct raw route spellings into 6 canonical codes, 71 airline spellings into 5 IATA codes, and converting roughly 4,500 USD-quoted rows to rupees.

Exact figures shift slightly if you change anything in `config.py` or toggle `INCLUDE_SCRAPED_DATA` or `INCLUDE_LIVE_API_DATA`, so read the numbers off your own run before quoting them — the Data Quality tab shows all of them.

---

## Tuning it

Everything lives in `config.py`, and the file self-checks on import — if you set weights that no longer sum to 1.0, you get a clear error immediately rather than a silently wrong index.

Add a route by adding an entry to `ROUTES` (plus the airport to `AIRPORT_CITY` and `CITY_TO_AIRPORT`); weights renormalise automatically. Change the volume of data with `OBSERVATIONS_PER_ROUTE_PER_DAY`, the history length with `SIMULATION_DAYS`, or the outlier aggressiveness with `MAD_THRESHOLD`. Set `INCLUDE_SCRAPED_DATA = False` or `INCLUDE_LIVE_API_DATA = False` to build the index purely from the simulated series.

Two knobs govern spending on the fare API and are worth understanding before running the collector. `FARE_API_MAX_CALLS_PER_RUN` caps a single run, and `FARE_API_TOTAL_CALL_BUDGET` caps the project's lifetime. The second matters more than it looks: a per-run cap alone does nothing about the real risk, which is not one greedy run but twenty innocent rehearsal runs, so the lifetime count is persisted to disk and survives restarts. If the counter file is ever unreadable, the code assumes the budget is spent rather than assuming it is free.

---

## Honest scope

The fare **history is simulated**, because months of past fare data cannot be scraped — airline sites show only today's prices, and nobody sells last March's search results. The generator models advance-purchase curves, day-of-week effects, Indian festival seasonality, and an inflation drift. The **index mathematics is real** and operates on that data exactly as it would on live data.

Be precise about what the collectors currently prove, because there are two different claims here and only one of them is demonstrated by default. `src/scraper_poc.py` in its default offline mode parses a bundled HTML fixture, so what it demonstrates is that the **parsing and schema-mapping path** works end to end. It does not, by itself, prove that live fares have been collected. `src/collect_fares.py` is the component that fetches genuinely observed fares from a commercial fare API, and it needs an API key that is not in this repository.

You do not have to take the project's word for which rows are which. Every row carries a `data_origin` column recording how it was obtained — `simulated`, `sample_html`, `live_api` or `live_scrape` — kept deliberately separate from `source`, which records *which website* the row claims to be from. Those are different questions, and conflating them was an earlier bug in this project: scraped rows were tagged `source = "cleartrip"`, indistinguishable from simulated Cleartrip rows, which let the pipeline imply real data it did not have. The standardizer now prints the real-versus-simulated split on every run, and you can check it yourself:

```bash
python -c "import pandas as pd, config; d=pd.read_csv(config.CLEAN_FARES_FILE); print(d['data_origin'].value_counts())"
```

At the time of writing that prints 79,798 `simulated`, 179 `live_api` and 4 `sample_html`. So there are collected fares in the index — one day of them, 23 August 2026 — and the number rising is the single measurable definition of progress on this project. The dashboard's Data Quality tab reports the same breakdown, so the claim is checkable rather than asserted.

Because the collected fares arrived 12.8% to 71.2% above the simulated prices they replaced, the two segments are joined by **linking** at the changeover rather than divided by a shared base price: only movements measured within one consistent source enter the index. `python -m src.index_calc` prints the link for each route and then decomposes the changeover step into its price component (+0.00%) and its basket-composition component (+2.30%). `METHODOLOGY.md` explains why, and it is the most interesting thing in the project to be asked about.

The chart is built to show that distinction rather than describe it. Once collected fares exist, the headline line splits: dashed grey where the series is simulated backfill, solid where it contains collected observations, with a marked divider at the first collected fare and a dot on each day that genuinely has real rows. Until then it stays a single undifferentiated line, because an all-dashed chart with a legend entry that has no counterpart looks like a bug rather than an admission. The split was verified ahead of any API key by feeding the pipeline a synthetic `live_fares.csv` and asserting the chart's structure.

`METHODOLOGY.md` states every limitation in full, along with prepared answers to the questions judges are most likely to ask. `DEPLOY.md` covers publishing the dashboard.

---

## Requirements

Python 3.9 or newer. Dependencies are pinned to minimum versions in `requirements.txt` (pandas, numpy, streamlit, plotly, plus requests/beautifulsoup4/lxml for the scraper and the fare API client).
#   S K Y I N D E X  
 