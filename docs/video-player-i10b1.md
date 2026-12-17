# I10B1 — detector input-size experiment (no manual labels)

I10A was explicitly skipped; no GT benchmark exists. I10GR3 remains the accepted
web version. This tool never writes into the import registry or existing runs.

## Isolated design

* Two existing portrait Shorts and one existing landscape 00:08–00:14 segment.
  Verify I5B and I3/I2 artifacts and original cached MP4 SHA256; rebuild the
  frozen I4A screen to ensure the identical baseline. No additional download.
* Legacy CLI already advertises `--imgsz`. Compare one explicit input size
  against historical defaults for all three clips, plus a fresh default control
  on the landscape clip. Read the current literal CLI default via AST when
  available; choose 1280 if below 1280/unknown, 1536 if 1280–1535, 960 otherwise.
  Explicit override is allowed (640–1536, multiple of 32, not current literal
  default). If the default cannot be extracted, the true historical effective size
  is unknown, so the nominal configuration comparison is exploratory.
* Keep historical default model selection, `--skip-jersey`, encoded video,
  timestamps, team0 mapping, source start and scene-cut candidates unchanged.
  Compare nbacv version/model metadata; historical weight byte identity and
  deterministic behavior are not established. HF offline flags are enabled
  (not a general network firewall); no Gemini or other LLM calls. If legacy
  weights are absent or GPU OOM, report failure: do not silently substitute a
  different weight, resolution, threshold or model.
* Reuse existing tracking exporter (observed status 0 only, no imputed points,
  projected in-bounds points), calibration screen (6 inliers, 60 cm fit-error
  limit, 200 ms propagation, scene-cut guard). No changes to Kalman, tracker,
  team clustering, or court ball. Full pipeline is rerun, so calibration may
  also vary as a downstream effect; no isolation claim beyond the CLI knob.

## Metrics and interpretation

Per clip: raw image-space person boxes and observed score distribution,
pre/post screening counts and frame coverage, accepted calibration frames,
anonymous ID count, breaks, both-cluster coverage and suspicious count/motion
flags. The 30 ft/s flag is an exploratory screen, not a physiological verdict.
Continuous speed computed only between consecutive frames of the same
anonymous ID with no break. Distinct team A/B may switch between runs.
Counts/scores are not precision or recall. A detector may add spectators or
duplicates; fewer IDs may also be incorrect merges. Do not choose based on
coverage alone. Report zero/failed candidates explicitly. No accuracy, ID
switch rate, position MAE or F1 claims without independent labels. No
automatic adoption. Candidate JSON is separate, not an import receipt.

## Local QA and next decision

Run the companion PowerShell script in the Windows repository. It runs targeted
unit QA and then local GPU inference sequentially. Evidence directory contains
comparison.json, baseline/import and I2 manifests, per-frame data, candidate
JSONs, raw hashes, logs, QA report, and source copy. Large legacy raw output
and rendered videos are retained in a separate outputs directory, not ZIP.
Review all clip outcomes and fresh default control before considering I10B2:
detector confidence / ByteTrack thresholds (inspect real source first), then
team and temporal repairs. No real API call should be needed.
