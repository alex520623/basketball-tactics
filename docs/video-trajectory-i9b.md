# I9B: experimental trajectory gap overlay in COURTSIDE

## Decision from I9A

All 3 offline evaluations succeeded. Point-weighted RMSE (feet) on the unsmoothed
projection pseudo-targets was:

| Endpoint span cap | Masks (points) | Linear | Causal KF | KF + RTS |
| - | -: | -: | -: | -: |
| 120 ms | 726 | 1.8292 | 2.4576 | 1.9732 |
| 200 ms | 846 | 2.5080 | 3.2284 | 2.1894 |
| 400 ms | 658 | 2.7833 | 3.8211 | 2.2192 |

On the already-smoothed outputs, linear had the lowest RMSE at all three caps
(0.0099, 0.0260, 0.0842 ft), partly reflecting upstream smoothing. These are
tracker projections and selected status-0 points, not independent truth. The
masks across caps overlap; do not interpret the comparison as IID inference or
actual tracking accuracy. At 120/200/400 ms, both linear and RTS admitted
81/140/162 candidate points across 3 clips. Causal KF admitted fewer.

Use 120 ms linear as a conservative preview default; expose RTS and longer caps
as exploratory options. No automatic choice or merge. The default state of a
new clip is original observation-only.

## Operator workflow

On an already imported video, under the existing observation panel click
"計算補值候選". The same-origin loopback API reads the published I5B receipt,
checks the I3/raw hashes and reproduces the source tracking and screening
before producing a read-only I9B hypothesis JSON. It requires the original
I3 raw tracker files (including for previously seeded Shorts). If missing or
tampered, repair is unavailable but existing playback is unaffected.

Choose linear or KF+RTS and 120/200/400 ms inclusive **elapsed span between
observed endpoints**. Hollow dashed amber circles are inferred coordinates,
never observations. Click the first-candidate jump to inspect, uncheck the
toggle to restore observation-only replay, or download the hypothesis JSON
for both methods and all caps. Player roster, hit tests, trails, numeric
evidence and LLM requests continue to use original points exclusively. The
sidecar carries source tracking/viewer/quality and raw analysis hashes,
provisional motion gates and observation_status. Ball remains null in the
original court data. The preview computes on demand; no GPU or additional
video download; no new file is written within the original import. The
preview is not retained on clip change or server restart.

Do not merge hypotheses into the observation-only JSON without explicit
provenance and actual independent position/ID validation. No inference of
entire missing players, no new IDs, no restored ball positions.
