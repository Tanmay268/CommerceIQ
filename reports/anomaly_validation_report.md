# CommerceIQ - Anomaly Watch Validation (fault injection)

The watcher was tested the way a monitoring system should be: known faults were injected into clones of the database, and we measured whether it (1) notices, (2) names the right culprit, and (3) stays quiet otherwise. Detection is purely statistical (robust z / binomial z on weekly series, trailing 12-week baseline); the LLM is used only to narrate findings, so these numbers do not depend on any model.

Settings: whole-business |z| >= 3.5, segment-level |z| >= 4.25, baseline = previous 12 complete weeks, minimum effect 15% of baseline.

## Headline

| Measure | Result |
|---|---|
| False alerts on the untouched data | **0** across 195 metric-weeks tested |
| Injected faults detected (metric + week + direction) | **33%** of 18 |
| ...of which the injected segment is the #1 driver | **100%** |
| ...of which the injected segment is in the top 3 drivers | **100%** |
| Stray alerts in the injected databases (outside injected weeks) | 0 |

## Recall by severity

| Severity | Detected |
|---|---|
| mild | 0% |
| medium | 17% |
| strong | 83% |

## Every injection

| Scenario | Severity | Injected fraction | Detected | z | Top driver(s) found | #1 correct | Top-3 correct |
|---|---|---|---|---|---|---|---|
| electronics_collapse | mild | 0.35 | **missed** | - | - | no | no |
| electronics_collapse | medium | 0.65 | **missed** | - | - | no | no |
| electronics_collapse | strong | 0.95 | yes | -3.7 | category=Electronics (z -2.3); payment_method=Credit Card (z -0.9) | yes | yes |
| upi_outage | mild | 0.5 | **missed** | - | - | no | no |
| upi_outage | medium | 0.8 | **missed** | - | - | no | no |
| upi_outage | strong | 1.0 | yes | -4.8 | payment_method=UPI (z -2.5); category=Sports (z -1.0) | yes | yes |
| fashion_returns | mild | 0.3 | **missed** | - | - | no | no |
| fashion_returns | medium | 0.6 | yes | 3.8 | category=Fashion (z +8.4); state=Bihar (z +5.7) | yes | yes |
| fashion_returns | strong | 0.9 | yes | 3.7 | category=Fashion (z +6.7); state=Tamil Nadu (z +6.3) | yes | yes |
| mobile_checkout_bug | mild | 0.5 | **missed** | - | - | no | no |
| mobile_checkout_bug | medium | 0.8 | **missed** | - | - | no | no |
| mobile_checkout_bug | strong | 1.0 | yes | -4.1 | device=Mobile (z -4.3); channel=Google Ads (z -2.3) | yes | yes |
| organic_traffic_loss | mild | 0.4 | **missed** | - | - | no | no |
| organic_traffic_loss | medium | 0.7 | **missed** | - | - | no | no |
| organic_traffic_loss | strong | 0.95 | yes | -4.3 | channel=Organic (z -5.2); device=Desktop (z -1.3) | yes | yes |
| maharashtra_bulk | mild | 0.5 | **missed** | - | - | no | no |
| maharashtra_bulk | medium | 0.75 | **missed** | - | - | no | no |
| maharashtra_bulk | strong | 1.0 | **missed** | - | - | no | no |

## How to read this

- **Trade-off chosen on purpose: a quiet monitor.** Thresholds were calibrated so the *untouched* data raises zero alerts (segment threshold 4.25 is the first quarter-step that does; 4.0 gives one false alert and 3.5 gives three). That calibration used the same clean data, so 'zero false alerts' is a calibration target, not an independent measurement; expect a few false alerts on new data.
- **What it can and cannot see.** The data has ~85 orders and ~290 sessions a week, so noise is large relative to small faults: cancelling 35% of one category's orders (about 7 of 85 weekly orders) is inside normal variation. The *mild* and *medium* rows are therefore expected misses; the useful statement is the minimum detectable fault, roughly 'most of one segment's weekly activity'.
- **Revenue is only monitored in total.** Per-segment weekly revenue is heavy-tailed (one laptop order dominates a small state), which made segment-level revenue alerts fire on clean data, so revenue spikes confined to one segment (the Maharashtra bulk-order scenario) are not detected. Counts and rates have well-behaved noise models, so they are scanned per segment.
- **Localisation is accurate when it fires.** Each segment is scored on its own deviation (z), so a big-but-normal segment such as Electronics (~75% of revenue) is not blamed merely for its size.
- Injections are deterministic (hash-based) so the run is reproducible. Re-run: `python -m commerceiq_ai.devdb up && python -m evals.anomaly_validation`.
