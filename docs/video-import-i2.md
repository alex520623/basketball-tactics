# Phase I2 — 本機 MP4 自動匯入

本階段以 I0 與 I1 已驗證的資料交換流程為基礎。保留舊版
`nba_video_analysis_v2` 的 nbacv GPU 環境，不修改、重新安裝或搬移其模型。
共同專案仍在自己的 Python 3.12 環境執行。

```text
MP4 + ffprobe frames / SHA-256
  -> 舊 nbacv.exe --out ... --skip-jersey (獨立 venv)
  -> analysis.json / detections.json / calib.json / ball.json
  -> video_tracking_export (I0 exporter 的嚴格政策)
  -> tracking.json + tracking_qa.json
  -> video_adapter (I1)
  -> export/manifest.json + clips/video-*.json
  -> COURTSIDE
```

## 執行

在 basketball-tactics 專案根目錄：

```powershell
$Legacy = "C:\path\to\nba_video_analysis_v2"
$Video = Join-Path $Legacy "data\input\clip_001.mp4"
$Stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$Run = Join-Path (Get-Location).Path "outputs\video-i2-$Stamp"

.\.venv\Scripts\python.exe -m basketball_tactics.video_pipeline --video $Video `
    --legacy-root $Legacy --out $Run --clip-id clip_001 --team0-id A
```

若舊 nbacv 不在預設 `$Legacy\.venv\Scripts\nbacv.exe`，可指定
`--nbacv`；若 ffprobe 未加入 PATH，可指定 `--ffprobe`。可選 `--minimap`，
預設不生成視覺化影片（I2 本身以 COURTSIDE 回放結果為主）。
`--team0-id A` 僅表示將匿名 team_0 對應 A，不保證真實白隊或主隊。
所有路徑使用本機絕對路徑、不透過 shell 啟動 subprocess。

會先執行 `nbacv --help`，確認安裝版有 `--out`、`--skip-jersey`；
若 CLI 改變，停止並保留 log，不以其他選項猜測。
實際 tracker source 未包含於 I1 ZIP，正式本機驗證時才能確認 CLI/輸出相容。
模型若需要下載權重，由既有 nbacv 環境依其設定執行，不由 I2 安裝新模型。
必須從 --out 指定根目錄找到且僅找到一組完整四個 JSON；不能誤拿舊快取結果。

## 來源與品質

- 原 MP4 hash 和中間 tracking.json hash 分開紀錄；檢查推論前後 MP4 hash 一致。
- FFprobe 解碼時間戳減去首個時間戳，轉成 ms，不按固定 FPS 虛構時間。
  每格 detection index 必須連續且數量等於 FFprobe 解碼影格。
- 全局間隔 >120ms、重複/回退時間、不完整原始輸出或空位置結果直接停止。
- 延用 I0 `court_trajectory_smoothed_cm`；只保留 status=0 的位置、
  具有 H 的 calibration、有效場內座標（2865×1524 cm 映射 94×50 ft）。
  沒有校正精度或真實身分驗證，不代表原始影像的 ground truth。
- status!=0 和場外點不補值、逐 track ID 依間斷和 source segment 分段。
  這是沿用前處理階段的資料清理規則；I1 對已匯出的場外估測點仍保留。
- ball.json 中 observed/interpolated 可能只是影像像素座標。I2 保留 QA
  status 統計，丟棄無法確認的球場位置，所有輸出 ball 為 null。
- 球員 A/B 是匿名聚類，隊名使用隊伍 A/B；沒有 jersey、真實球員 ID、
  game ID、比賽/進攻時鐘，也不進行戰術推斷。
- 同一段影片重跑模型不要求逐點與 I0 完全一致，因為 GPU／追蹤可能有波動；
  需要實際影像與人工標註才能驗證精準度。所有碼流／JSON hash、
  原始輸出→中介→S1 的逐點一致性則須通過。

## 產出與回放

新的 run directory 內含 `run_manifest.json`（每階段狀態及來源 hash）、
`nbacv_help.log`、`ffprobe_frames.json`、`nbacv.log`、
`tracker_raw/<可能的巢狀路徑>`、`tracking.json`、`tracking_qa.json` 及 `export`。
成功後：

```powershell
.\.venv\Scripts\python.exe -m basketball_tactics.preview --data-dir (Join-Path $Run "export") --port 8016
```

開啟 http://127.0.0.1:8016/ 。檢查片段來源、球員位置、時間軸、軌跡及
資料品質；不應有虛構節次、時鐘、球位置、戰術／LLM 分析。

環境變數 VIDEO_I2_RUN 指向 run 根目錄，執行 pytest 及 Node tests
可驗證真實 I2 輸出與雜湊。I1 舊驗收保持原本 VIDEO_BASELINE／VIDEO_EXPORT，
不可用 I2 新結果替換 I1 固定 199 幀驗收。SportVU 相關 env 不改動。
