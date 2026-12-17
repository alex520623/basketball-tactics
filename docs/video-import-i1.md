# Phase I1：影片追蹤 JSON → COURTSIDE 回放

## 專案範圍

將 Phase I0 的既有 `clip_001.json`（電腦視覺輸出）轉為現有預覽器接受的
0.2.0 manifest 和 clip。此版不下載 YouTube、不重新執行 nbacv、不串 S2/S3。
使用 Python 標準函式庫，無新增第三方依賴。

```powershell
.\.venv\Scripts\python.exe -m basketball_tactics.video_adapter --input <tracking.json> --out outputs/video-i1
.\.venv\Scripts\python.exe -m basketball_tactics.preview --data-dir outputs/video-i1 --port 8015
```

輸出目錄必須不存在，保護既有匯出。使用者必須確認輸入影片的使用授權。
如果輸入為合成測試資料，轉換時使用 `--synthetic`。

## 資料契約

| 舊影片欄位 | I1 映射與限制 |
|---|---|
| clip_id | 新 ID 加上 video- 前綴，原 ID 保留於 provenance.source_clip_id |
| source_video | provenance.source_video（檔名；不匯出本機完整路徑） |
| video_start_ms, t_ms | timeline.source_timestamp_origin_ms；source_timestamp_ms = start + t_ms（影片內時間） |
| frame_index | frame_index/source_frame_index；source_moment_index 為 null |
| coordinate_system | 94×50 ft，保留 top_left、x/right、y/down；攻擊方向未知 |
| teams | 名稱與 ID 保留；主客隊 side = null |
| players | 逐格 ID、x、y、team_id；名單彙整全片；姓名、球衣、位置與 z_raw 未知 |
| ball | 缺球為 null，不插值；現有 z 若提供則保留，未推估高度 |
| break_before | 保留原始 true；首次／缺席後出現必定新段；依 ID 建立 segments |
| game/event/clock | 無來源比賽與原始 moment 訊息，一律 null，不生成虛構值 |
| provenance | source_kind=video_tracking；source_file_sha256 為輸入追蹤 JSON 的 SHA-256，影片 hash 未知 |
| manifest | 獨立影片資料集；不附分析／證據／解讀路徑 |

預設 nominal_interval_ms=40、gap_threshold_ms=120 是工程設定，
不將幀間隔強制改成 40。輸入 timestamp 必須從 0 嚴格遞增；
全局時間間隙大於門檻、重複/回退時間、衝突 ID、非有限座標、極端座標、
座標系不符均停止。之後的影片流程負責分段／校正。
場外但有限且未超過 1000 ft 的座標保留且警告。
未確認畫面真實比賽、來源授權、球員身份、攻擊方向、球場校正精度；
不因通過格式測試就認定座標或戰術正確。

## 驗收

執行本機測試，設定 `VIDEO_BASELINE`（Phase I0 JSON）與 `VIDEO_EXPORT`（新匯出根目錄）。
`test_video_adapter.py` 會檢查來源 hash、逐點一致、缺球、軌跡分段、
無覆寫、錯誤輸入和 loopback HTTP。`test_viewer_video.mjs` 透過現有
Frontend validator 讀取實際輸出。不要把影片匯出設定為 SPORTVU_EXPORT。

已知 I0 基準：199 frames、0–7920 ms、1153 筆球員觀測、13 個匿名 ID（A 6/B 7）、
71 個 break_before=true、0 個 ball observation。I1 預期原樣保留，
71 段軌跡、0 個額外中斷。199 格與影片報告 200 格的差異源自舊檔，
I1 不補造一格。實際影片回放請在本機打開 http://127.0.0.1:8015/，
檢查播放、暫停、逐格、選取球員、軌跡、影片來源標示、未知時鐘及缺球。
