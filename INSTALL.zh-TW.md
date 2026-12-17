# Windows 安裝指南（候選版本）
安裝 Git、Python 3.12（含 py launcher）、FFmpeg/ffprobe 並加入 PATH；Node.js 用於 JS 驗收及可能的 YouTube 擷取。GPU 模式需支援 CUDA 12.8 的 NVIDIA 驅動。發布後 clone COURTSIDE，於專案根目錄執行。
```powershell
powershell -ExecutionPolicy Bypass -File scripts/Install-Courtside.ps1 -Mode Viewer -Reference
powershell -ExecutionPolicy Bypass -File scripts/Test-Installation.ps1
```
基本展示模式需要既有 0.2.0 viewer export（manifest.json 與 clips），不支援 E6 影片重建或影片問答。
```powershell
powershell -ExecutionPolicy Bypass -File scripts/Start-Release.ps1 -Mode Viewer -DataDir 'C:\your-export'
```
完整模式：合法取得 https://github.com/cyrushadavi1/nba_video_analysis_v2 的指定 commit `b7b115c7ace11348512c0ebfb679b48cad35f1fb`，放在 COURTSIDE 同層。僅全新 CV checkout 使用下列安裝指令；既有可用環境請省略 -InstallCV。可用 -LegacyRoot 指定其他路徑。
```powershell
powershell -ExecutionPolicy Bypass -File scripts/Install-Courtside.ps1 -Mode GPU -Reference -InstallCV
```
依上游 README 合法取得權重，至少確認 models/court_yolo11m_pose.pt 與 yolo11m.pt；其他模型與快取可能仍需要。上游另提及 torchreid，尚未確定其精確版本，若缺少請依上游說明在新環境處理。本工具不自動下載模型。
```powershell
powershell -ExecutionPolicy Bypass -File scripts/Test-Installation.ps1 -Mode GPU
powershell -ExecutionPolicy Bypass -File scripts/Start-Release.ps1 -Mode GPU
```
瀏覽器開啟 http://127.0.0.1:8025/。參考版本來自現有電腦，不是已驗證的 lockfile；若安裝失敗請保留錯誤。既有匯入資料含絕對路徑，暫不支援直接跨機搬移 E6；請在新電腦重新匯入合法影片。CPU 完整辨識未驗證。
