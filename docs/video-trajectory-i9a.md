# I9A: offline player trajectory gap evaluation

This is an **experimental sidecar only**. No viewer, evidence, LLM route,
existing JSON, detector, source media, identity mapping or ball output is changed.
I8R1's accepted full-video segment is the third I5B evaluation input, alongside
the two existing Shorts. All are screened estimates, not annotated truth.

The legacy exporter already uses `court_trajectory_smoothed_cm`, keeps observed
status 0 only, and marks discontinuities. Re-running the exporter and verifying
I5B/I3/raw file hashes lets I9A identify the same upstream anonymous track and
segment. It cannot prove identity, projection accuracy or actual coverage.

## Offline masking
- Each candidate mask comes from a contiguous observed screened trajectory
  with the same team, track and upstream segment, no scene candidates/rejected
  screen, and valid original unsmoothed projected coordinates for all samples.
- Identical target frames for all methods, deterministic non-overlapping target
  windows within each horizon; windows across horizons may overlap. Minimum
  3 left and 2 right observations, up to 6 per side, actual milliseconds.
- 120/200/400 ms refer to the elapsed time **between both observed endpoints**;
  targets lie strictly inside, and the sampled span is at least 60% of the cap.
- Baseline leaves missing values absent: zero coverage, undefined error.
  Linear uses both endpoints, causal Kalman predicts without future observations,
  offline Kalman + RTS uses both sides. Constant velocity [x,y,vx,vy], ft and s;
  measurement sigma 1 ft, acceleration sigma 20 ft/s², initial velocity 0,
  initial velocity variance 100 (ft/s)². No parameter tuning.
- Two evaluations on identical masks: raw (unsmoothed court projections), and
  the legacy screened-smoothed positions. Report Euclidean MAE/RMSE/p95 in ft,
  count, coverage, and out-of-court predictions. No truncation/clipping of error.
  Screened targets are already smoothed using full-track data; raw targets avoid
  direct numeric smoothing leakage, but the status-0 sample selection still
  depends on the full sequence. Neither is independent ground truth.
- Each mask estimates only an interior gap, not missing whole players or
  extrapolation. Results are descriptive by clip/horizon, not IID statistical tests.

## Actual gap sidecar
Only internal holes with a verified matching upstream raw segment/team, no
candidate cut or rejected calibration anywhere from left to right, no discarded
status-0/invalid projection, unknown status, or incompatible intermediate raw segment, sufficient
contiguous observed context, and endpoint speed <=35 ft/s. Predictions must
stay inside 94x50 ft and every interpolated step must pass the same provisional
speed guard. Method-specific rejection means no candidate points for that method.
These thresholds are engineering hypotheses, not athlete speed or confidence
calibration. Inferred positions are explicitly labeled `imputed_hypothesis`;
no track IDs are merged, no existing point is overwritten, no ball estimation.
The sidecar reports eligibility at each of the three caps and never picks a winner.

## Run
```
python -m basketball_tactics.video_trajectory_repair --i5b-root <complete local I5B result> --out <new sidecar.json>
```
The result must contain the original referenced I3 pipeline on the local machine.
No video, GPU run, download or LLM call needed. Review the new sidecars and
regression evidence before deciding whether to expose repaired points in UI.
