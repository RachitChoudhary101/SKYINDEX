# Build Plan — Real-Time Airfare CPI Index

**SIH Problem Statement 56 (MoSPI) · 2-day build**

This is your working plan. The scaffold in this folder already runs end to end, so you are not starting from zero — you are starting from a working skeleton that you need to understand, extend, and be able to defend. That is a much better position than a blank folder.

Read this once fully before you touch anything, then work through it in order.

---

## What already works

Everything in this list runs today. Verify it yourself in five minutes with the two commands in the README.

The pipeline generates a full year of deliberately messy fare data across four fake sources, standardizes it into one clean schema with a complete audit trail, calculates a genuine Laspeyres-style index anchored to 100 in the base period, and displays all of it in a four-tab Streamlit dashboard. A live scraper proof-of-concept parses real HTML and feeds the same cleaning pipeline. On the data we generated, the index sits at roughly 102–103 against a base of 100, peaks near 120 during festival periods, and troughs near 95 in the January–February low season.

So your two days are not "build a thing." They are **understand it, harden it, and build the pitch around it.** That is a far more comfortable place to be at 2am.

---

## Hour-by-hour schedule

The original plan budgeted 16–18 hours across two days. Because the scaffold exists, that budget shifts heavily toward understanding and presentation, which is where hackathon marks are actually won.

### Day 1

**Hours 0–1 · Get it running and prove it to yourself.** Install dependencies, run the pipeline, open the dashboard. Click every tab. Change one thing in `config.py` — set `OBSERVATIONS_PER_ROUTE_PER_DAY` to 10, re-run, and watch the charts get noisier. Set it back. You now know the config actually drives the system, which is the fastest way to build real confidence in code you did not write.

**Hours 1–4 · Read the code properly.** This is the highest-value block in the entire two days, and the one you will be most tempted to skip. Do not skip it. Read in this order, because each file depends on the one before: `config.py`, then `src/generate_data.py`, then `src/standardize.py`, then `src/index_calc.py`, then `app.py`.

Every file is commented for someone learning Pandas. When a comment explains *why* rather than *what*, that is a line a judge might ask about — those comments are your answer script. If you get stuck on a specific function, paste it into an AI assistant and ask "explain this line by line, assume I'm new to Pandas." Do not move on while `index_calc.py` still feels like magic; that file is the project.

**Hours 4–6 · Make it yours.** Pick two or three of these and actually do them, because they are the difference between presenting a scaffold and presenting your project:

Add a seventh route to `config.ROUTES` — Delhi–Ahmedabad (DEL–AMD) is a good candidate. You will need to add the airport to `AIRPORT_CITY` and `CITY_TO_AIRPORT` too. Re-run and confirm the weights renormalize automatically. If it just works, you have understood the config-driven design.

Add a new booking window, or change the window weights, and observe how the index responds.

Add an airline to `config.AIRLINES` (remember the shares must sum to 1.0 — there is an assert that will catch you).

Change a chart colour, add a KPI tile, adjust a title. Small cosmetic ownership makes the demo feel like yours.

**Hours 6–8 · Try the live scraper.** Run it offline first to see the parser work. Then pick **one** target and give it a genuine attempt, with a hard stop at 90 minutes. Set a timer and honour it.

Good targets are simpler, more static pages — a low-cost carrier's mobile site, or a government or airport-published fare page. Bad targets are the big OTAs and full airline booking flows: they are JavaScript-rendered with real bot detection, and they will consume your whole day and give you nothing.

If it fails, that is a completely acceptable outcome and you already have the answer prepared: offline mode proves the parser works, and the honest production answer is negotiated data feeds or paid GDS/aggregator API access rather than adversarial scraping. Say that confidently and it reads as maturity, not failure. Do not spend hour three on this.

### Day 2

**Hours 8–11 · Slides and the architecture diagram.** Twelve slides maximum. See the structure below.

**Hours 11–13 · Rehearse the demo out loud, three times, timed.** Out loud is not optional — the gap between "I know this" and "I can say this in four minutes while a judge stares at me" is enormous, and rehearsal is the only thing that closes it. See the demo script below.

**Hours 13–15 · Judge Q&A prep.** Work through the question bank in `METHODOLOGY.md`. Say the answers aloud too.

**Hours 15–17 · Buffer.** Something will go wrong. This block is why it will not matter.

**Final hour · Freeze.** Run the pipeline one last time, confirm the dashboard opens, take screenshots of every tab as a fallback in case the laptop misbehaves on stage, and then stop touching the code. Nothing you add in the last hour is worth the risk of breaking something that works.

---

## Extension ideas, ranked by marks-per-hour

**Highest value.** A FastAPI endpoint exposing the index as JSON, which directly satisfies the "Dashboard/API" requirement in the problem statement and takes about 45 minutes. Roughly: `pip install fastapi uvicorn`, then a small `api.py` reading `data/output/airfare_index.csv` with a `/index` route, a `/index/{route_code}` route, and a `/methodology` route. Because the pipeline already writes clean CSVs, the API is genuinely thin.

Also high value: a scheduler story. You do not need to build a distributed job runner — a `schedule` loop or a documented cron entry plus a slide showing how it would run hourly in production is enough, and it directly addresses the "real-time" and "continuous" language in the problem statement.

**Medium value.** An anomaly flag that highlights days where the index moved more than some threshold, which reads as an operator-facing feature. A comparison against published MoSPI CPI transport figures, which is powerful if you can find the numbers but do not sink an hour into searching. Export to Excel with formatted sheets.

**Low value — resist these.** A database migration (SQLite/Postgres adds nothing a judge can see). A login system. Docker. A React frontend. Machine-learning fare prediction — this is a *measurement* problem, not a prediction problem, and bolting on an unnecessary model invites the question "why?" that you cannot answer well.

---

## Slide structure (12 slides)

Open with the problem: MoSPI's airfare data collection is manual, slow, and low-frequency, which means the transport component of CPI lags reality. Then state your solution in one sentence and show the architecture diagram — a single clean left-to-right pipeline: collectors, then standardizer, then index calculator, then dashboard and API.

Then spend three slides on the standardization problem, because this is where your work is most visible and most concrete. Show the *before* — an actual screenshot of four rows from `raw_fares.csv` with four different date formats, four route spellings, prices with currency symbols, and a USD row. Then the *after* — the clean schema. Then the audit trail, with the real numbers: 120 distinct route spellings collapsed to 6 canonical codes, 71 airline spellings to 5 IATA codes, roughly 4,500 USD rows converted, and about 12.3% of rows removed with a documented reason for every single one.

Read those figures off your own run rather than copying them from here — they shift if you change `config.py`. The Data Quality tab displays all of them.

Then two slides on methodology. One on the formula, one on the three decisions worth defending: geometric means at the elementary level, booking-window control, and expenditure weights. Do not put all five aggregation levels on one slide; nobody reads it.

Then the dashboard — screenshots, and ideally a live demo. Then a slide on scale-to-production. Then, crucially, a slide titled **"What we did not do"** listing your limitations openly.

That limitations slide is not a weakness. Judges find the gaps in every project; the only question is whether you found them first. A team that says "our fare series is simulated, here is exactly why that was unavoidable, and here is what is real" is far more credible than one that quietly hopes nobody asks.

Close on the roadmap.

---

## Demo script (4 minutes, rehearse it three times)

Roughly 30 seconds framing the problem: manual airfare collection is slow, so CPI transport lags. Then about a minute on the mess — open `raw_fares.csv` in front of them and point at the four different date formats. Say the line that lands: *"the same string, `05/12/2026`, means 5 December on one source and 12 May on another, and no algorithm can tell them apart from the string alone — so we parse per source."* That single detail signals more competence than a paragraph of architecture.

Then about a minute on the index. Show the trend chart, point out that the peaks sit on the festival markers, and explain the base = 100 convention.

Then the money moment, about 45 seconds: untick **Delhi–Bengaluru** in the sidebar. The headline drops by about 1.6 points, from 104.51 to 102.94, because you removed 24.7% of the basket weight and the index genuinely recomputed with the remaining weights renormalised. Then make the sharper point — unticking Delhi–Mumbai, the *largest* weight at 29.9%, moves the headline by only +0.22, less than any other route, because impact is weight *times* divergence from the basket average, not weight alone. Delhi–Mumbai sits close to the average, so removing it changes the weighting without much changing the answer. Delhi–Kolkata makes the same point from the other side: half the weight of Delhi–Mumbai at 14.5%, but it is the one route below base, so removing it *raises* the headline by 1.41. That observation is the most sophisticated thing you can say in the whole demo, and it is true. Re-read the four numbers off a fresh run before you present them — they move as collected days accumulate, and the ordering is the point, not the digits.

Check the exact shifts on your own run before you quote them; the mechanism is what matters, not the decimal.

Finish with about 45 seconds on the audit trail and your stated limitations. Close on the honest line: the index mathematics is real and defensible, the fare history is simulated because it cannot be scraped retroactively, and the live scraper proves collection works.

---

## Using AI to help you build

You are vibecoding this, so use the tools well. Two rules matter more than any prompt template.

**Always give the AI `config.py` first.** It is the specification of the whole project. Without it you will get code using invented column names that does not fit anything.

**Never accept code you cannot explain.** A judge will ask "what does this line do?" and "I generated it" is the worst possible answer. If you do not understand a suggestion, ask for it to be explained or simplified until you do. Code you cannot defend is worse than code you did not write.

Useful prompt shapes:

> Here is my `config.py` and `src/index_calc.py`. Add a function that computes a chained index which rebases whenever a new route enters the basket. Match the existing comment style and explain the maths for someone new to Pandas.

> Here is `app.py`. Add a tab showing the fare distribution per route as a box plot, using the existing colour constants and the `style_axes` helper.

> Act as an SIH judge with a statistics background. Here is my `METHODOLOGY.md`. Give me the five hardest questions you would ask, and tell me where my reasoning is weakest.

That last one is worth doing for real before you present.

---

## Pre-submission checklist

Confirm `python run_pipeline.py` completes with no errors on a clean checkout, and that the base-period sanity check passes (`index_calc.py` asserts this — if the base period does not average ~100, the index is misanchored and you want to know before you are on stage, not during).

Confirm `streamlit run app.py` opens and every tab renders. Take screenshots of all four tabs as a fallback. Check `requirements.txt` installs cleanly in a fresh virtual environment — ideally on a teammate's laptop, since "works on my machine" is how demos die.

Make sure every team member can explain the index formula, not just whoever read `index_calc.py`. Judges pick who they ask.

Have your limitations slide ready, and be able to state in one sentence why the fare history is simulated.
