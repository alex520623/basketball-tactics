# Windows installation (release candidate)
Install Git, Python 3.12 (with `py` launcher), FFmpeg/ffprobe on PATH; Node.js is needed for JS tests and may be needed for YouTube extraction. NVIDIA driver supporting CUDA 12.8 for GPU mode. Clone the COURTSIDE repository after the release branch is published; use its root in PowerShell.

```powershell
powershell -ExecutionPolicy Bypass -File scripts/Install-Courtside.ps1 -Mode Viewer -Reference
powershell -ExecutionPolicy Bypass -File scripts/Test-Installation.ps1
```
Viewer mode requires a previously exported schema 0.2.0 collection (`manifest.json`, `clips/`). It does not provide E6 video reconstruction or video Q&A.
```powershell
powershell -ExecutionPolicy Bypass -File scripts/Start-Release.ps1 -Mode Viewer -DataDir 'C:\your-export'
```
GPU mode: obtain an authorized checkout of https://github.com/cyrushadavi1/nba_video_analysis_v2 at `b7b115c7ace11348512c0ebfb679b48cad35f1fb` in a sibling directory. Do not redistribute its source or weights without permission. On a fresh checkout only:
```powershell
powershell -ExecutionPolicy Bypass -File scripts/Install-Courtside.ps1 -Mode GPU -Reference -InstallCV
```
If an existing working CV environment is available, omit `-InstallCV`. Override the sibling path using `-LegacyRoot`. Follow upstream model acquisition instructions after verifying rights. At minimum the reference uses `models/court_yolo11m_pose.pt` and `yolo11m.pt`; other upstream weights/caches may be required. The upstream README notes torchreid as an extra dependency; its exact revision is not established. If needed, install according to upstream instructions in the new CV environment, not the original one. No automatic model acquisition is performed by this installer.
```powershell
powershell -ExecutionPolicy Bypass -File scripts/Test-Installation.ps1 -Mode GPU
powershell -ExecutionPolicy Bypass -File scripts/Start-Release.ps1 -Mode GPU
```
Open http://127.0.0.1:8025/. Reference pins are observed versions, not a proven lock. If a wheel is unavailable, stop and record the error; do not silently downgrade. Fresh installation downloads packages; offline QA does not. New imports must use authorized video. Existing import receipts contain absolute paths; copying a library is not a supported E6 migration yet. Reimport on the target machine. CPU full tracking is unverified.
