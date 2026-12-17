# COURTSIDE single-page video workflow (I5C/I5D)

This extends the existing team viewer, not a separate website. With I5B and this patch installed, launch from the repository root on Windows:

    Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
    & .\scripts\Start-Courtside.ps1

Open http://127.0.0.1:8023/ and click **匯入影片**. Paste an authorized YouTube Shorts URL and confirm permission, or select a locally authorized MP4 with its corresponding Shorts source URL. A single background worker invokes the existing I5B pipeline. The dialog shows actual completed/running stages, upload percentage (file transfer only), errors and history. When an initiated job passes, the same viewer loads its clip without a page/server restart. Closing the dialog does not cancel processing.

The launcher auto-selects the existing named-LLM collection or S1 export if present; use -DataDir to specify another existing team export. Otherwise an empty import library is supported. The existing SportVU clips, evidence, named tactics and LLM review routes are preserved. The default port is 8023, import storage outputs/web-imports, and video duration limit 30 seconds (up to 180 by explicit flag). The browser can upload at most 200 MiB and does not accept local filesystem paths; both environments must be installed as in I5B. Only loopback, no multi-user/public hosting.

To populate history without redownloading or re-running GPU tracking, seed verified I5B output directories once (the server copies verified JSON only, no MP4/model):

    & .\scripts\Start-Courtside.ps1 -SeedImport @("outputs\video-i5b-20261217_185658-01","outputs\video-i5b-20261217_185658-02")

Seed and new results persist under the dedicated import directory. Existing base clip IDs and published Shorts IDs cannot be overwritten/re-imported into the same library; a different import directory permits a fresh run. Jobs interrupted by a process stop are not published. Completed result files must match their I5B hashes before publishing or serving; private logs, source MP4, arbitrary paths, keys and model weights are not exposed. For longer GPU tasks the worker is non-daemon, so stopping server can wait for active processing. No remote upload or downloader access without confirmation.

A completed import exposes the original-format tracking JSON, quality report and observed image-pixel ball JSON from the history card, and the existing replay export in the clip library. Quality coverage/retention is not accuracy. Anonymous tracks and missing frames/ball remain explicit. Imported videos do not auto-enable the original SportVU-specific tactical/LLM evidence routes: those require properly verified evidence and research annotations. Existing SportVU analysis remains accessible in the same viewer. Cross-source tactical/LLM evidence generation is a separate I6 investigation; do not fabricate missing observations.

Test coverage: HTTP permission/origin checks, local file upload handling, single-worker lock, failed publication, persisted history, actual two I5B JSON exports and their hashes, combined base/import catalog, and protection against changed downloadable data. Fresh URL/UI acquisition requires an authorized manual acceptance run. Tests use a mocked runner and previous real I5B outputs, not a fresh download or new GPU inference. Browser visual review is local.
