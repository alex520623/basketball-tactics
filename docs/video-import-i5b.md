# I5B: one-command Shorts import / local handoff

This entry point wraps the existing I3 and conservative I4A policies. It does not retrain the detector, deploy manually annotated I4B2–I4B4 calibration, or modify SportVU data or the viewer.

## Windows setup

Follow the root README (Python 3.12 and project .venv). Keep the tested legacy nba_video_analysis_v2 project and its separate .venv with nbacv, OpenCV, NumPy and its model weights. Install FFmpeg/ffprobe on PATH, Node.js (22+ for tests), and optional downloader in the project environment:

    .\.venv\Scripts\python.exe -m pip install "yt-dlp[default]"

No model/API keys are needed for replay. Direct automated download requires both platform and rights-holder authorization; do not use cookies, credential sharing, or access bypass. For an authorized local MP4 associated with a Shorts URL, use local mode, which attests the association rather than downloading.

## Click-through local workflow (terminal + existing viewer)

From the repository root in PowerShell:

    Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
    & .\scripts\Import-Shorts.ps1 -Preview

This prompts for a URL and permission confirmation, performs I3, scene scan, and I4A, prints exact JSON paths, and starts the existing loopback viewer. Open http://127.0.0.1:8022/ when ready; Ctrl+C stops it. Omit -Preview for data-only conversion. Specify -Legacy if your legacy directory differs. Optional -LocalVideo accepts a local MP4 instead of downloading. Default maximum duration 30 seconds; longer clips may exceed the existing export size/time limits.

For automated local invocation, the module is also available:

    .\.venv\Scripts\python.exe -m basketball_tactics.video_import --url $Url --authorized-download --confirm-permission --legacy-root "C:\path\to\nba_video_analysis_v2" --out $NewRun

Replace --authorized-download with --local-video $MP4 for the authorized file mode. For QA without redownloading or retracking, --reuse-i3-run $ExistingI3 substitutes for --url and acquisition flags; the source MP4 and all original I3 artefacts are required and checked against hashes.

## Outputs (new outputs/video-import-* directory)

- import_manifest.json: status, provenance, stages, relative result paths and SHA-256, quality counts. Only status=passed is a completed screened import.
- i3/pipeline/tracking.json: baseline user-format tracking JSON, unfiltered (new acquisition only; otherwise existing I3).
- screened/candidate_tracking.json: target data contract (clip_id, source_video, coordinate_system, teams, frames, player IDs, x/y, break_before, ball).
- screened/export/manifest.json and clips/: existing system viewer schema 0.2.0, no format changes. This is the data-dir for basketball_tactics.preview.
- screened/quality_report.json: coverage, rejected-frame reasons, policy and provenance. Ball image observations in a separate diagnostic sidecar (pixels only).
- scene/: unverified scene-cut candidates and local diagnostic images.

No automatic fallback to the less-screened baseline if screening fails; inspect import_manifest.json or the earlier I3 logs. No source file or old output is overwritten. The pipeline records progress to the terminal and its newly created receipt.

## Validated scope and caveats

I5A: two unseen authorized portrait clips (24.16 s/724 frames and 17.72 s/531 frames) passed the I3/I4A engineering gates. Screened data retained 1205/1560 and 466/862 observations, respectively; only 440/724 and 199/531 frames retained any player observations. This is evidence of limited engineering generalization, NOT localization accuracy or full 10-player coverage. The basketball coordinate is null, and IDs denote fragments rather than verified individual people. Manual replay and measured localization accuracy were not verified. No automatic S2/S3 tactical inference or LLM call is added. The tracking JSON is machine-readable and suitable as an explicitly incomplete source; it cannot support ball-dependent/full-team conclusions without additional validated data.

I4B single-clip annotations are research artifacts only. Do not adopt their coordinates on unseen clips. Output JSON, source MP4s and weights are local and not committed to Git. The project is not a hosted multi-user download service.
