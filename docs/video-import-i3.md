# Phase I3 — Shorts URL 匯入（CLI）

本階段以 Phase I2 已驗證的 MP4 pipeline 作為唯一影像處理入口。
直接下載限使用者確認已取得 YouTube 以及適用權利人的授權；不使用登入、
Cookie、私有影片或繞過存取限制的方法。公開可播放不等於授權下載。
YouTube Studio 官方下載的自有影片或其他已授權本機 MP4 可使用 local 模式。
平台條款：https://www.youtube.com/t/terms
官方自有影片匯出：https://support.google.com/youtube/answer/56100
下載工具文件：https://github.com/yt-dlp/yt-dlp
EJS 安裝文件：https://github.com/yt-dlp/yt-dlp/wiki/EJS

## 流程

```text
https://www.youtube.com/shorts/<video_id>
  -> URL 驗證，去除分享參數
  -> 權限確認，下載單一允許影片（或本機已授權 MP4）
  -> metadata ID 與 duration、video size、容器／視訊串流檢查
  -> 影片 SHA-256
  -> I2 MP4 -> legacy nbacv -> tracking JSON -> I1 Adapter
  -> pipeline/export/manifest.json + clips/video-shorts-<id>.json
```

I3 不新增 GPU 模型，依然雙環境。僅需在 basketball-tactics venv
安裝可選套件 `yt-dlp[default]`；沿用 Node、ffprobe 及舊 nbacv。
避免自動升級其他套件；實際 yt-dlp 版本記錄在交付結果中。
直接下載只支援 canonical HTTPS Shorts URL 及分享參數。禁止任意網站、
watch/playlist/shortened URL、帳號或自訂 port。預設最多 30 秒和 200 MiB，
可自行指定 1–180 秒；長影片可能超過 I1 檔案限制，請使用短影片驗收。
下載器的 size guard 是預檢，完成後再實際驗證，不宣稱能精確限制所有傳輸位元組。
優先 H.264 MP4，保留 encoded resolution，未強制轉碼／裁切畫面。
若網路、權限、metadata、格式、框時間或無校正位置驗證不通過，
立即停止並保留 log；不嘗試繞過存取限制。

```powershell
.\.venv\Scripts\python.exe -m pip install "yt-dlp[default]"
$Url = Read-Host "Paste authorized YouTube Shorts URL"
$Run = Join-Path (Get-Location).Path ("outputs\video-i3-" + (Get-Date -Format "yyyyMMdd_HHmmss"))
.\.venv\Scripts\python.exe -m basketball_tactics.shorts_pipeline `
    --url $Url --authorized-download --confirm-permission `
    --legacy-root "C:\path\to\nba_video_analysis_v2" --out $Run
```

上述 confirm-permission 是由使用者對該來源作出授權確認，不代表程式驗證法律許可。
I3 只驗證下載器回傳 ID 與輸入 URL 一致，以及實際下載檔的 SHA-256。
本機模式：以 `--local-video $MP4` 取代 `--authorized-download`，來源關係為使用者聲明、
非網路核對；模擬模式多加 `--fixture` 並只使用保留 URL
`https://www.youtube.com/shorts/fixture0000`，不會連到 YouTube。

## 匯出與驗收

外層 run_manifest.json 為 I3 receipt；內層 pipeline/run_manifest.json
為既有 I2 receipt。video_source 直接寫入 clip.provenance，
舊 I1/I2 無此欄位時完全向後相容。source_kind 仍為 video_tracking，球座標、
時鐘與比賽 metadata 仍為 null；不將匿名追蹤 ID 當成真實球員 ID。
來源角色明示 authorized_download / local_mp4 / fixture。
影像視訊時間不代表比賽時鐘。I4 才處理直式畫面、剪輯切鏡、追蹤精準度、
球位置與更一般的時間間隔；本階段不能保證任意 Shorts 均能校正。
新測試用 VIDEO_I3_RUN 指向外層 run。I1 及 I2 regression env 維持舊資料。

```powershell
.\.venv\Scripts\python.exe -m basketball_tactics.preview `
    --data-dir (Join-Path $Run "pipeline\export") --port 8017
```

原影片、annotated/minimap 影片、模型權重與完整 yt-dlp 抽取 metadata 不隨交付 ZIP。
只保留必要 metadata、hash、已轉換資料、原始 tracking JSON、logs 與測試紀錄。
