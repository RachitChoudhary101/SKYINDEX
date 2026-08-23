# Methodology — Real-Time Airfare CPI Index

This document is what you hand a judge who wants to know whether the numbers mean anything. It states the formula, justifies every choice, and lists the limitations openly.

---

## The objective

Produce a daily index number for the cost of domestic air travel in India, anchored so that the base period equals exactly 100. A reading of 112.4 therefore means air travel across the basket costs 12.4% more than it did in the base period. This is the same convention MoSPI uses for CPI, so the output is directly comparable to official statistics.

## The basket

Six domestic trunk routes: Delhi–Mumbai, Delhi–Bengaluru, Mumbai–Bengaluru, Delhi–Kolkata, Delhi–Chennai, and Mumbai–Hyderabad. Economy cabin, one-way fares, five carriers (IndiGo, Air India, Air India Express, Akasa Air, SpiceJet).

Routes were selected the way a statistics agency would: cover the largest share of passenger spending with the smallest number of observations. Note that Vistara is deliberately absent, having merged into Air India in late 2024.

---

## Why you cannot simply average the fares

This is the central methodological problem, and understanding it is the difference between an index and a number.

Suppose you averaged every fare you collected each day. That average would move whenever your **sample mix** changed, regardless of whether any price changed at all. Collect slightly more last-minute fares one day and the average jumps. Collect a few more Mumbai–Hyderabad fares (a cheap short route) and it falls. Search a bit later in the week and it rises. None of that is inflation, but all of it would show up in your index.

Worse, the errors are not random — they are systematically correlated with your collection schedule, so they will not average out over time.

The fix is to compare like with like at every stage, which is why the calculation proceeds through five deliberate levels.

---

## The five levels

**Level 1 — Elementary aggregate.** For each combination of route, collection day, and advance-purchase window, take the geometric mean of all observed fares:

```
P(r,w,t) = exp( (1/n) · Σ ln(p_i) )
```

Every fare inside such a cell is genuinely comparable, so averaging is meaningful. We average across airlines deliberately: the index should measure the cost of *making the journey*, not the cost of flying one particular carrier. A cell with fewer than five observations is discarded as unreliable.

**Level 2 — Base price.** The same quantity computed over the first 30 collection days, averaged. This is the denominator everything is measured against. Simulated backfill and collected fares each get their own base price, linked at the changeover — see the next section, which is the one piece of this pipeline that is not standard textbook material.

**Level 3 — Price relative.** Divide current by base:

```
R(r,w,t) = P(r,w,t) / P(r,w,0)
```

A pure ratio. Units cancel, which is precisely what allows a ₹3,900 route and a ₹6,200 route to be combined without the expensive one dominating by construction.

**Level 4 — Route index.** Combine a route's three booking windows using booking-behaviour weights:

```
I(r,t) = 100 × Σ_w [ ω_w · R(r,w,t) ] / Σ_w ω_w
```

**Level 5 — Headline index.** Combine routes using base-period expenditure weights:

```
I(t) = Σ_r [ W_r · I(r,t) ]        where  W_r = (p_r,0 · q_r,0) / Σ_j (p_j,0 · q_j,0)
```

This is a Laspeyres index in its weighted price-relative form — algebraically equivalent to the textbook `Σ(p_t·q_0) / Σ(p_0·q_0)`, but expressed so that each route's contribution is directly visible.

---

## Joining two data sources: linking at the changeover

The series has two segments. Up to 22 August 2026 it is simulated backfill, because past fares cannot be bought at any price — airline sites and fare APIs quote today's prices for future travel, and nobody sells last March's search results. From 23 August 2026 it is fares collected from a live API. Those two segments are not on the same level, and the moment collection began this stopped being a hypothetical concern: for the identical booking window, the observed fares came in between 12.8% and 71.2% above the simulated price they replaced, worst on Delhi–Bengaluru, where the simulator had been assuming roughly ₹6,850 against an observed ₹11,731. Dividing both segments by one shared base price made the headline index read a 47.4% rise in a single day. Every line of that arithmetic was correct. The mistake was comparing price *levels* across a change of measurement system at all.

Statistical agencies meet this problem constantly — a shop closes, a product is discontinued and replaced, a survey moves from clipboards to a website — and the answer is always **linking**, also called splicing or chaining at the overlap. You concede that the two segments' levels are not comparable and carry across the join only the *movements* measured within a consistent source. The new segment is anchored so that at the changeover it continues the old series rather than stepping away from it.

Concretely, the collected segment's price relatives are multiplied by

```
f = R_simulated(r,w, last simulated day) / R_collected_raw(r,w, first collected day)
```

Expand both relatives and the shared base price cancels, leaving `f = P_simulated(r,w,D_last) / P_collected(r,w,D_0)`. That means the link needs no post-processing step bolted onto the end of the pipeline: it can be expressed as the collected regime having its own base price,

```
P_collected(r,w,0) = P_simulated(r,w,0) × P_collected(r,w,D_0) / P_simulated(r,w,D_last)
```

after which levels 3 to 5 run exactly as written above and neither the renormalisation, the contributions, nor the dashboard needs to know that any of this happened. The link is applied per route *and* booking window, which is the granularity at which the source actually changes; linking one level up would mix a collected 8–21 day relative with simulated 0–7 day relatives inside the same day and reintroduce the same break one level higher.

Two things about this deserve stating rather than burying. First, because there is no overlap period — we cannot go back and collect yesterday — the link compares adjacent observations and so assumes no genuine price movement between the last simulated day and the first collected one. That is acceptable *here* precisely because the earlier segment is fabricated: there is no true movement to lose. It would be a real limitation if both segments were observed. Second, linking removes the level break but cannot remove a change in what the basket contains, and on the changeover day the basket does change: the free-tier call budget affords one travel date per route per day, so a collection day holds one booking window where a simulated day holds three, and the route index renormalises onto that single window. The pipeline therefore decomposes the changeover step instead of hiding it, and on the current data it prints a published day-over-day move of +2.30% consisting of +0.00% price movement — measured like-for-like against the previous day recomputed on the same single window, which is what a correct link guarantees — and +2.30% basket composition. That the price component lands on exactly zero is the arithmetic check that the link is right, and it is pinned by tests at level differences up to 8× to make sure it is not passing by luck.

One consequence shapes the collector's design. Because the booking depth is held fixed at 14 days on every collection run, every collected day contains the same single window, so from 24 August onwards each day-over-day comparison is like-for-like and the composition effect is a one-off step at the join rather than daily noise. Rotating the depth to fill the other two windows would look like better coverage and would in fact be worse: each day would then be compared against a day measuring a different window.

---

## The four decisions worth defending

### 1. Geometric mean at the elementary level

Both the US Bureau of Labor Statistics and Eurostat use geometric means at the elementary level for most CPI items. Three reasons, in order of importance.

It allows for **substitution**. When IndiGo raises its Delhi–Mumbai fare, not every traveller pays it — some switch to Akasa. A geometric mean implicitly assumes consumers shift away from what became expensive, which is closer to real behaviour than assuming a fixed basket bought regardless of price.

It is **symmetric in percentage terms**. A fare that doubles and then halves has, in reality, not changed. The arithmetic mean of 2.0 and 0.5 is 1.25 — it would report a 25% rise where nothing happened. The geometric mean of 2.0 and 0.5 is exactly 1.0. Airfares genuinely swing this violently, so this is not a theoretical nicety.

It is **less sensitive to extreme high values**, providing a second line of defence behind the outlier filter.

### 2. Booking-window control

This is the most important control in the project, and the one most likely to be missing from a competing submission.

An airfare is meaningless without knowing how far in advance it was booked. A Delhi–Mumbai seat might be ₹4,000 thirty days out and ₹11,000 the day before — a 175% difference driven entirely by timing, not by any change in the price level.

If you pooled those observations, your index would largely be measuring how far ahead you happened to search on a given day. Every comparison here is therefore made *within* a fixed advance-purchase window: this week's 30-day-ahead fare against the base period's 30-day-ahead fare.

The three windows (0–7, 8–21, and 22–60 days) are weighted 20%, 45%, and 35% respectively, reflecting that most travellers book one to three weeks out.

### 3. Expenditure weights

Routes are weighted by base-period expenditure — fare multiplied by monthly passengers — normalised to sum to 1.

The reasoning: a 10% rise on Delhi–Mumbai (roughly 383,000 monthly passengers at ~₹5,200) affects travellers in aggregate far more than a 10% rise on Mumbai–Hyderabad (roughly 100,000 at ~₹3,900). Weighting by passenger count alone would under-weight expensive long routes; weighting by fare alone would ignore how many people actually fly. Price times quantity is the correct quantity, and it is what MoSPI and the BLS both use.

The resulting weights: Delhi–Mumbai 29.9%, Delhi–Bengaluru 24.7%, Delhi–Kolkata 14.5%, Delhi–Chennai 13.2%, Mumbai–Bengaluru 11.8%, Mumbai–Hyderabad 5.9%.

### 4. Robust (MAD-based) outlier removal

Outliers are identified per route, per day, per window using the median absolute deviation rather than the mean and standard deviation.

The reason is **masking**. The mean and standard deviation are themselves dragged around by the outliers you are trying to detect. One ₹60,000 business-class fare that leaked into an economy search will pull the mean up and inflate the standard deviation enough that the bad value now sits comfortably inside "three sigma" — the outlier conceals itself. The median and MAD do not have this problem; you would need to corrupt more than half the data before the median moves.

The MAD is scaled by 1.4826 to make it comparable to a standard deviation. That constant is a fixed statistical convention (it is the value that makes the two equal for normally distributed data), not a parameter we tuned to get a result we liked.

Grouping matters as much as the statistic: comparing a 45-day-ahead fare against a same-day fare would make the legitimately expensive one look anomalous and delete perfectly good data.

---

## Missing-data handling

If a booking window or a route has no usable data on some day, its weight is **renormalised** across the cells that remain, rather than simply omitted.

This matters more than it sounds. If you drop a window and let the remaining weights sum to 0.8, the index falls by roughly 20% for a purely mechanical reason — and it looks exactly like a genuine price collapse. Renormalisation is what makes the index robust to gaps instead of quietly lying about them.

A gap that survives renormalisation — a day where nothing at all was collected — is reported as missing rather than as a number. The weighted sum returns a blank for such a day instead of zero, because zero would render as the index collapsing to nothing. The day-over-day and thirty-day change columns are computed without forward-filling for the same reason: pandas will happily carry yesterday's index into today's blank before differencing, which produces a confident 0.00% change on a day nobody measured. An index that says "no reading" is useful; one that says "fares did not move" about a day it knows nothing about is not.

---

## Stated limitations

These are listed openly because judges find the gaps in every project. The only question is whether you found them first.

**The fare history is simulated up to 23 August 2026; from that date it is collected.** Months of historical fare data cannot be scraped: airline sites show only today's prices, and nobody sells last March's search results. So the backfill is generated, modelling advance-purchase curves, day-of-week effects, Indian festival seasonality, and an underlying ~4% annualised drift, and the two segments are joined by linking rather than pretended to be one. **The index mathematics is real and operates on both segments through identical code.** The proportions are worth being blunt about: 179 collected observations against 79,798 simulated ones, one day out of 366. This is a working instrument with one day of real readings on it, not a year of measured airfare inflation.

**What the collectors prove is narrower than "we have live data".** Be careful here, because there are two separate claims and it is easy to state the stronger one by accident. The HTML collector in its default offline mode parses a bundled fixture, so what it establishes is that the parsing and schema-mapping path works: a page of markup becomes rows in the shared schema and flows through the identical cleaning code. It does not establish that live fares were collected. Collecting genuinely observed fares is the job of `src/collect_fares.py` against a commercial fare API, which requires a key that is not distributed with this repository. That path has now been exercised for real — six routes collected on 23 August 2026, 188 fares returned, 179 surviving cleaning, seven of a hundred lifetime API calls spent — so the URL template and the response parser are verified against a live reply rather than assumed. What it does not yet prove is durability: one successful day says nothing about whether the endpoint, the schema, or the free-tier quota will still behave in a fortnight.

**Provenance is a column, not a claim.** Because the distinction above is easy to blur, it is recorded in the data rather than asserted in prose. Every row carries `data_origin`, one of `simulated`, `sample_html`, `live_api` or `live_scrape`, and that is deliberately kept separate from `source`, which records which website a row claims to come from. Those answer different questions — "is this real?" versus "which site?" — and an earlier version of this project conflated them, tagging parsed fixture rows as `source = "cleartrip"`, indistinguishable from simulated Cleartrip rows. Which of those origins count as real is a single function, `config.real_origins()`, so the index calculator cannot drift from the documentation on the point — `sample_html` is deliberately excluded, because a hand-written fixture is not an observation. The standardizer prints the real-versus-simulated split on every run. Anyone can verify it in one command rather than trusting the claim:

```bash
python -c "import pandas as pd, config; d=pd.read_csv(config.CLEAN_FARES_FILE); print(d['data_origin'].value_counts())"
```

Three smaller consequences of taking provenance seriously are worth noting, because each was a silent failure that was caught and closed. Deduplication now sorts real rows ahead of cheap ones, since the previous cheapest-wins rule would have let a fabricated fare of ₹5,100 displace a measured fare of ₹5,299 for the same flight, with no log line to show it happened. The deduplication key also had to gain `route_code`: a flight number is only unique within a route in this schema, so a route-blind key treated "6E-2134 on Delhi–Mumbai" and "6E-2134 on Delhi–Kolkata" as one observation and deleted one of them. That cost nothing on the simulated series, because the generator happens to draw from non-overlapping per-route pools — which is precisely what made it dangerous, since it would have begun quietly discarding collected fares the moment real flight numbers arrived. Adding the route to the key was verified to leave both index files byte-identical, so it is a fix that changes nothing today and prevents a loss tomorrow. And the fare API collector refuses any currency it has no documented conversion rate for, because the price parser treats an unrecognised prefix as rupees, so a fare returned as `EUR 58.20` would enter as ₹58, fall below the plausibility floor, and be discarded as if it had never arrived.

**Provenance is visible on the chart, not just in the data.** A smooth year-long line invites the assumption that the whole year was measured, so the headline chart draws the simulated stretch as a dashed grey line and the stretch containing collected fares as a solid one, divided by a marked vertical rule at the first collected fare. Be careful about what that split claims: it says real observations exist from the divider onward, not that those index points are wholly real. A day carrying six collected fares among two hundred observations is still mostly backfill, and the seven-day window behind the smoothed value reaches back into days with none at all. That is why the legend reads "with collected fares" rather than "live", why a marker appears only on dates that genuinely contain collected rows so patchy collection looks patchy, and why the caption underneath states the row and day counts outright. With no collected fares at all the chart deliberately falls back to a single undifferentiated line, because an entirely dashed chart with a legend entry that has no counterpart reads as a rendering fault rather than as an honest statement.

**Passenger weights are approximations.** Route volumes are realistic public-domain estimates, not official DGCA figures. In production this is one dictionary in `config.py` — the formula is unaffected.

**The tests verify logic, not rendering.** The suite in `tests/` is 150 stdlib `unittest` cases and it is worth being precise about its reach, because "we have tests" is the kind of claim that invites a sharper question. What it checks is arithmetic and decision-making: that the base period anchors to 100, that a uniform rise reads as exactly that rise whatever the weights are, that renormalisation defends against gaps, that the contributions sum exactly to the headline move, that a change of data source contributes no price movement, that the expenditure weights really are passengers times fare, and that every guard clause in the dashboard fires when its file is missing. What it cannot check is rendering: `tests/stubs/` substitutes small stand-ins for Streamlit and Plotly so `app.py` can be executed headlessly, which verifies which figures and traces the code decides to build but says nothing about whether they draw correctly; that is checked by eye. Until 23 August 2026 there was a second and larger gap — the fare API parser had been written from prior knowledge of the vendor rather than from a reply anybody had seen, so the tests could only prove it never raised, never invented an offer and applied the nonstop-only rule. A live call has since closed that gap for the URL template and the response shape both. It has not closed the question of whether the vendor's schema stays put.

**The basket is simplified.** Six routes, economy only, one-way fares. Real MoSPI methodology covers more strata. This is a reasoned simplification and the architecture scales by adding config entries, as adding a seventh route demonstrates.

**We observe offer prices, not transaction prices.** Advertised fares are not necessarily what was paid. This is a limitation shared by every scraped price index, and it biases the *level* rather than the *movement* — which matters, because the index measures movement.

**The base period is 30 days, not a year.** A full base year would be seasonally representative. Thirty days is a compromise given a one-year simulated series. Note that this trap is real and we hit it during development: an early version used a 14-day base period that landed inside the summer travel peak, which made every subsequent month look artificially cheap and produced an index that drifted downward forever. Extending the series to a full year and the base to 30 days fixed it. This is exactly why statistical agencies use base years.

**Thin collection has small-sample effects.** A single collection run returns a handful of fares for one travel date, which may constitute a large share of the elementary cell it lands in — we measured 4 parsed rows accounting for 27% of one cell, visibly moving that day's route index. This is small-sample sensitivity rather than a defect, and it is why minimum sample sizes per elementary aggregate exist; cells with fewer than five observations are dropped for exactly this reason. At production collection volume the cell would be dominated by real observations. It is also why the collector spends its call budget breadth-first across all six routes rather than depth-first on one: the headline index is a weighted average across routes, so six routes at one booking depth yields a genuine if coarse reading, while three depths of Delhi–Mumbai leaves 70% of the basket by expenditure weight with nothing in it and cannot be aggregated at all.

---

## Judge question bank

**"Why not just average the fares?"** Because that average moves with your sample mix rather than with prices — see the section above. Then mention booking windows specifically, since that is the concrete illustration.

**"Why geometric and not arithmetic mean?"** Substitution, percentage symmetry, and outlier resistance. The 2.0-and-0.5 example is the clearest way to make it land.

**"Is this real data?"** This is the question the whole project is arranged to survive, so answer it in a specific order and do not soften it. The fare *history* is simulated, because it cannot be scraped retroactively — no vendor sells last March's search results. From 23 August 2026 the series carries genuinely collected fares, and the exact figure is 179 observations on one day against 79,798 simulated ones, so the honest description is a working instrument with one day of real readings on it rather than a year of measured airfare inflation. The index mathematics is real throughout. Then, rather than asserting any of that, offer the check: every row carries a `data_origin` column, the chart draws simulated stretches dashed and collected stretches solid, and the Data Quality tab opens with the breakdown, so they can count the collected rows themselves. A project that reports a small real number and can prove the number is trustworthy reads better than one that claims live data and cannot show which rows they are. Then explain why the simulated backfill is realistic: advance-purchase curves, day-of-week effects, festival seasonality, inflation drift.

**"What happens when the real fares don't match your simulated ones?"** Worth inviting, because it already happened and the answer is the most interesting thing in the project. The collected fares came in 12.8% to 71.2% above the simulated prices they replaced for the same booking window, and indexing both against one base price made the headline read a 47.4% rise overnight. That is a measurement-source discontinuity, not inflation, and the fix is the standard one: link the two segments at the changeover so only movements measured within a consistent source enter the index — the same procedure an agency uses when a shop closes or a product is replaced. The part to land is that the pipeline does not merely apply the link, it decomposes the residual step and reports that the changeover day consists of exactly +0.00% price movement and +2.30% basket composition, the latter because a collection day holds one booking window where a simulated day holds three. Being able to name which part of a number is real is the whole point of building it this way.

**"What if we gave you an API key right now?"** Nothing needs rewriting, and this is no longer hypothetical — a key was supplied on 23 August 2026 and the answer held. `src/collect_fares.py` writes into the same seven-column schema as the simulator, so the standardizer and the index calculator could not tell the sources apart and needed no changes; what did need changing was the index's treatment of the level difference between them, described above. The realistic caveat is the free-trial call budget: a hundred lifetime calls buys a snapshot across all six routes each day for a couple of weeks, not a long time series, which is precisely why the two segments are labelled separately rather than blended, and why the chart splits at the first collected fare instead of presenting one continuous line. That split behaviour was verified before any key existed, by feeding the pipeline a synthetic `live_fares.csv` covering three non-contiguous collection days and asserting that the chart produced a dashed segment, a solid segment, one divider and exactly three day markers.

**"How do you know the index is correct?"** Do not answer this with "we tested it" — answer it with the specific properties, because a correct index has properties you can state in advance and then check. Five of them carry most of the weight. The base period must equal 100 by construction, so if it does not, the index is misanchored. A uniform 10% rise applied to every fare must read as exactly 110 regardless of the weights, which is what proves the code aggregates price *relatives* rather than prices. A missing booking window must leave the index unchanged rather than dipping, which is renormalisation working. The route contributions must sum exactly to the headline move from base, which is what makes the "of the 4.5 point rise, 2.3 came from Delhi–Bengaluru" sentence defensible rather than approximate. And a change of data source must contribute no price movement, which is the linking check — collected fares arriving at eight times the simulated level still have to move the index by 0.00%, and the test asserts that at several level differences rather than the one that happened to occur. All five are tests in `tests/test_index_calc.py`, alongside one that recomputes the expenditure weights from passengers times fare so that the claim about what the weights *are* is checkable. Run `python -m unittest discover -s tests -t .` in front of them if they want; it takes under ten seconds and needs nothing installed.

**"Have you found bugs in your own work?"** Yes, and the useful thing about the three worth mentioning is that they share a shape: each was invisible on today's data and would have surfaced only once real fares arrived. Deduplication was route-blind, so the same flight number on two different routes counted as one observation — free today, because the simulator draws from non-overlapping per-route pools, and silently destructive the moment real flight numbers appear. The minimum cell size was hardcoded in the index calculator while `METHODOLOGY.md` documented a rule that `config.py`, the file everyone is told to read first, said nothing about. And the day-over-day change column relied on a pandas default that forward-fills gaps before differencing, which would have reported a confident 0.00% move on any day with no collection. All three are now tests. That is the honest answer to how a project this size stays trustworthy: not that it was written without mistakes, but that the mistakes it found are pinned so they cannot come back.

**"Your vendor could disappear."** It already did, mid-build, which is why the answer is architectural rather than hypothetical. The integration was originally written against Amadeus for Developers, whose self-service portal was decommissioned on 17 July 2026. Every vendor now sits behind an adapter class in `src/fare_source.py` with a `PROVIDERS` registry, so switching costs one new class and one config line rather than a rewrite of the collection layer. The probe script exists for the same reason: a new vendor's response shape is discovered from a saved real reply rather than guessed at.

**"How would this scale to production?"** Replace the simulator with scheduled collectors, one per source; the standardizer already accepts any source that emits the shared schema. Swap CSV for Postgres or a time-series store. Replace estimated passenger weights with DGCA traffic data. Expand the basket by adding config entries. The important point: the index layer needs no changes at all, because it consumes a clean schema rather than raw source data.

**"How do you know your cleaning didn't throw away good data?"** Open the Data Quality tab. Every rule is counted with a reason. Roughly 12% of rows are removed: duplicates across OTAs, blank prices, unknown airlines, implausible fares, and statistical outliers. Nothing is removed silently. The sharpest version of this answer is that deduplication is provenance-aware: when a real observation and a simulated one describe the same flight, the real one wins even if it is the more expensive of the two, because a measured price is evidence and a generated one is a placeholder.

**"What happens when a source changes its website?"** The scraper's selectors live in a dictionary, separate from the parsing logic, so retargeting is a config change. In production you would add a row-count alert per source — the Collection Volume chart in the Data Quality tab is that monitor in prototype form. A sudden drop tells an operator a source broke that day.

**"Why should MoSPI trust this over their current method?"** Frame it as frequency and auditability rather than replacement. Daily instead of periodic collection, every transformation logged and reproducible, and the same methodology applied identically every day with no manual-entry variance. It complements official collection rather than replacing it.

**"Could you predict future fares?"** Yes, but note that this is a *measurement* problem, not a prediction problem. Adding a forecasting model would not make the index more accurate and would invite questions about model error contaminating an official statistic. Better to answer the question asked.
