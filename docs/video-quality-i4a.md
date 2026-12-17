# Phase I4A — quality-screened video replay candidate

I3 proves authorized YouTube Shorts URL → local MP4 → video tracking → schema 0.2.0 viewer export for one real portrait clip. I4A does not download again, retrain, interpolate, rerun the detector, change positions, or merge IDs across cuts. It screens the same I3 raw records; the I3 export remains untouched.

## Local operation (Windows)

The existing nbacv Python environment supplies OpenCV/NumPy for scripts/scan_video_i4.py. The basketball-tactics virtual environment supplies the package and pytest. Run the provided PowerShell wrapper from the repository root. It verifies the I3 source-video hash, decodes the same frame count, and scans adjacent images using HSV histogram distance (>=0.45) and grayscale mean absolute difference (>=0.18). These are unverified cut candidates, not scene labels; rapid pans, overlays and flashes can trigger false positives. Up to 20 before/after review images are saved locally.

The quality module verifies the tracker/clip/raw hashes and timestamp alignment. It retains only previous on-court player observations with a finite nonsingular homography and acceptable metadata: direct fit >=6 inliers, median reprojection <=60 cm; propagated fit must have an acceptable anchor, consistent hop count, elapsed time <=200 ms and not cross a possible cut. It starts a new segment after any rejected/missing frame or possible cut. These thresholds are provisional, not ground truth. Same ID across a cut is not proof of identity. No observation is added or moved.

The candidate tracking contract retains all original frame indexes, timestamps, team definitions, and surviving coordinates. Court-space ball remains null; observed ball pixels are separately stored as QA data, never populated as court coordinates. The candidate export is labeled explicitly as a screened candidate. Filtering may reduce coverage without reducing positional error; use I3 as baseline, not as truth.

## Evidence

- scene/scene_scan.json: all adjacent-frame scores, possible cuts, source hash, dimensions and frame count. JPG pairs for human review.
- candidate/quality_report.json: baseline/candidate observation counts, per-frame rejection reasons, policy and hashes.
- candidate/ball_image_observations.json: actual detector pixel observations only; not a 2D court trajectory.
- candidate/candidate_tracking.json, candidate/export/, candidate/run_manifest.json: explicit screened alternative, not a replacement for I3.
- tests: calibration/propagation/segment/pixel checks, real-run Python and browser-contract checks. The wrapper runs the full suite with I1/I2/I3/I4A evidence paths.

I4B requires independent annotation of court landmarks and player positions and review of possible cuts. Compare coverage and errors on matched points; do not infer accuracy from reprojection residuals alone. Re-estimation and track identity recovery are out of scope in I4A.
