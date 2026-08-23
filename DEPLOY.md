# Deploying the dashboard publicly

This walks through putting the Airfare CPI dashboard on Streamlit Community
Cloud, which is free and gives you a URL you can put in the submission. It takes
about fifteen minutes the first time. Written for someone who has used git a
little but has never deployed anything.

## What actually gets deployed, and why that matters

Streamlit Community Cloud does not upload your folder. It clones your GitHub
repository and runs `app.py` from the clone. Everything the deployed app can see
is therefore whatever you committed to git — nothing else exists on that machine.
This is the single fact that causes almost every failed first deploy, so it is
worth stating plainly: if a file is in `.gitignore`, the deployed app cannot read
it, no matter how happily it works on your laptop.

That constraint shaped a real design decision in this project. The cleaned fare
table, `data/clean/clean_fares.csv`, is about six megabytes, and committing six
megabytes of regenerable data to git is bad practice. But the Data Quality tab
needs counts drawn from it. Rather than commit the big file or gut the tab,
`src/standardize.py` writes a compact roll-up, `data/output/quality_summary.csv`,
which is roughly ten kilobytes and holds precisely the numbers the dashboard
displays. The dashboard reads the roll-up in both places — on your laptop and on
the deploy — so the version you rehearse against is the version judges see.

The five files the deployed app reads total about 148 kilobytes:

| File | Size | What the dashboard uses it for |
|---|---|---|
| `data/output/airfare_index.csv` | 14 KB | The headline index series |
| `data/output/route_index.csv` | 80 KB | Per-route indices and basket recomputation |
| `data/output/quality_summary.csv` | 10 KB | Every count in the Data Quality tab |
| `data/output/clean_sample.csv` | 16 KB | The 200-row example table |
| `data/clean/cleaning_log.csv` | 1 KB | The cleaning audit trail |

`.gitignore` re-includes exactly these five with `!` rules while still ignoring
the multi-megabyte files around them. If you ever add a chart that needs a sixth
file, you must add it there too, or it will work locally and be silently empty in
production. The dashboard now warns visibly when one of these is missing rather
than drawing empty charts, so that failure is at least loud.

That sixth file has already been avoided once, which is the argument for the
roll-up's shape. The provenance panel and the per-day collected-fares chart both
needed a breakdown that did not exist when `quality_summary.csv` was designed.
Because the file is long format — one row per dimension and key rather than one
column per breakdown — adding it meant emitting rows under a new dimension name
and nothing else: no new file, no new `!` rule, no new loader, and no change to
what gets committed. A wide file would have needed a schema change propagated
through all three.

## Step 1 — rebuild the outputs so the committed files are current

The five files above are build artefacts. Committing a stale set is how a deploy
ends up showing last week's numbers, so regenerate them immediately before you
commit:

```bash
python run_pipeline.py
```

Confirm near the end of the output that it wrote `quality_summary.csv` and
`clean_sample.csv`. If it does not mention them, you are running an older copy of
`src/standardize.py`.

## Step 2 — put the project on GitHub

If the folder is not a git repository yet:

```bash
git init
git add .
git commit -m "Real-time airfare CPI index for SIH PS-56"
```

Before pushing, check what you are about to publish. This is the one command in
this document worth running every single time:

```bash
git status --short
```

Read the list. You should see the Python files, the three markdown docs,
`requirements.txt`, `.streamlit/config.toml`, `.env.example`, and the five data
files named above. You should **not** see `.env`, `raw_fares.csv`,
`clean_fares.csv`, or anything measured in megabytes. If `.env` appears in that
list, stop and fix `.gitignore` before you push, because a secret that reaches
GitHub stays in the history even after you delete it, and public repositories are
scanned by bots within minutes.

Then create an empty repository on github.com — do not let it add a README or a
`.gitignore`, since you already have both — and push:

```bash
git remote add origin https://github.com/YOUR_USERNAME/YOUR_REPO.git
git branch -M main
git push -u origin main
```

## Step 3 — deploy

Sign in at [share.streamlit.io](https://share.streamlit.io) with the same GitHub
account, choose "New app", and point it at your repository, branch `main`, main
file path `app.py`. Under the advanced settings pick Python 3.11 or newer.
`requirements.txt` uses minimum versions rather than exact pins, so the installer
resolves whatever is current instead of failing on a pin that no longer has a
matching wheel.

The first build takes two or three minutes, most of it installing pandas. If it
fails, the build log is shown right there in the browser; read the last twenty
lines rather than the first, because the real error is almost always at the
bottom.

## The API key: deliberately not deployed

The deployed app needs no secrets at all, and this is by design rather than an
oversight. Fare collection (`src/collect_fares.py`) runs on your machine and
writes `data/raw/live_fares.csv`; the dashboard only ever reads finished index
files. So there is no code path on the public server that touches
`FLIGHTAPI_KEY`, and nothing to leak.

This also means the deployed dashboard does not update itself. Refreshing the
public site with new fares is a three-step loop you run locally:

```bash
python -m src.collect_fares          # spends API calls, appends to live_fares.csv
python run_pipeline.py --skip-generate   # rebuilds the index and the summary
git add data/ && git commit -m "fares through $(date +%F)" && git push
```

Streamlit Cloud notices the push and redeploys within a minute or so. It is worth
being straight about this in the presentation: the *index* is real-time capable
and the collector is automated, but publishing to this particular free host is a
manual push. Saying so is stronger than being asked.

Note that `data/raw/live_fares.csv` is committed on purpose, and it is the one
file in `data/` that genuinely must be. Every other CSV is a pure function of the
code plus a fixed random seed, so it can be rebuilt at any time. The live fares
cannot: each row cost an API call, and a fare quoted on 22 August for travel on
5 September is unrecoverable once that day passes. No vendor will sell you back a
price from last week. Losing that file would mean losing the only genuinely
collected data in the project.

## If something breaks

A blank page with "No index data found yet" means the index CSVs were not
committed. Run `git ls-files data/` and check that all five files appear; if they
do not, `.gitignore` is winning and you need the `!` rules from this repository's
copy.

Charts that are present but empty, with a yellow warning above them, mean
`quality_summary.csv` is missing or predates the current pipeline. Re-run
`python run_pipeline.py --skip-generate`, then commit and push the result.

A `ModuleNotFoundError` in the build log means the package is missing from
`requirements.txt`. Add it, push, and Streamlit rebuilds automatically.

If the app loads but every number looks wrong, check that you pushed after the
last pipeline run rather than before it. `git log -1 --stat -- data/` shows when
the data files last changed, which is usually enough to spot the mistake.
