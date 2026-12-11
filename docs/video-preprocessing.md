# COURTSIDE 影片前處理

影片與 SportVU 共用球場、時間軸、軌跡播放及解讀面板。影片結果保存為各自的本機工作，原始 SportVU 匯出仍透過 `--data-dir` 讀取。

## Windows 安裝

需要 Git、uv、Python 3.12 與主專案 `.venv`。若還沒有主環境，在專案根目錄執行以下指令。

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -e . -r requirements.txt
```

在具相容 NVIDIA 驅動的 Windows 電腦執行 `.\tools\nbacv\install.ps1`。`-Cpu` 安裝 CPU 版 PyTorch，`-Experiments` 另外取得 YOLO11x 與 ReID 權重。
腳本在 `.tools/nbacv/.venv` 安裝前處理套件，CUDA 版使用 PyTorch 2.11.0 + cu128，並執行 `uv pip check`。它下載 portable FFmpeg／FFprobe、YOLO11m、WASB 籃球權重、球場校正與 SigLIP 分群模型。會跳過現有下載檔，不變更系統 PATH。

上游 checkout 固定在 `b7b115c7ace11348512c0ebfb679b48cad35f1fb`。交接包的自訂程式保存在 `tools/nbacv/custom`，其中 V2 增加匿名分群選項。預設關閉背號辨識，因此無須下載 PARSeq 和背號可讀性權重。 [nbacv 安裝與權重來源](https://github.com/cyrushadavi1/nba_video_analysis_v2/tree/b7b115c7ace11348512c0ebfb679b48cad35f1fb)

## 啟動與使用

要同時回放 SportVU，先透過既有 S1 流程準備展示匯出，參考 [S1 Backend](backend-s1.md)。影片可以使用任一既有 S1 匯出，純影片模式可改用 `--video-only`。

```powershell
.\.venv\Scripts\python.exe -m basketball_tactics.preview --data-dir outputs/named-llm-reviews-20261130 --port 8018
```

1. 開啟 [COURTSIDE](http://127.0.0.1:8018/) 並點「匯入影片」。支援 MP4、MOV、MKV、AVI，最大 128 MiB、60 秒、3,600 幀、4096×2160。可先預覽原片，選擇原速、能看見球場線且沒有切鏡的比賽片段。
2. 選擇「Baseline」。除非已核對同一影片與同一處理方式的 `team_0`，否則使用預設「未確認，使用匿名分群」。白／黑映射只適用已核對的白黑球衣片段。
3. 上傳時顯示實際傳輸進度，之後依處理產物顯示目前階段。完成後選「觀看影片」，或從「片段庫 → 本機影片」開啟。首先顯示原片，切到「2D 轉換結果」時保留目前播放位置。若瀏覽器不支援原片編碼，可從原片區右側下載檔案，再用 2D 結果回放。2D 畫面可點選球員、拖曳時間軸，並在「顯示」開關姓名及軌跡。
4. 在「提問」下載 Exporter V2 和品質報告，或送出戰術問題。先啟動已安裝的 Ollama。若未備妥模型，先執行 `ollama pull qwen3:8b`。需要手動啟動服務時，在另一個 PowerShell 執行 `ollama serve`。解讀中的時間引用會定位球場影格。

已處理的慢動作可在「匯入影片 → 本機影片工作」選「棄用慢動作」。系統按原片雜湊隱藏同一影片的所有前處理版本，並停用這些片段的回放資料與戰術分析。原檔和既有輸出仍保留，可從「已棄用的慢動作影片」恢復使用。棄用由使用者核對原片後設定。

若更換移植環境，可用 `--video-tools` 指定放有 `upstream`、`.venv`、模型快取及 optional portable FFmpeg 的目錄，並用 `--video-dir` 指定影片工作儲存目錄。服務預設只聽 `127.0.0.1`，工作一次處理一個。關閉或重啟伺服器會中斷排程，已完成工作仍能重新開啟。

## 前處理選項

| 選擇 | 實際流程 |
| --- | --- |
| Baseline（預設） | YOLO11m、ByteTrack、離線 tracklet stitching、球場校正、隊伍分群、WASB，再執行 V2 |
| YOLO11x | 改用 YOLO11x 偵測，其餘先維持上游流程 |
| 停用拼接 | 使用同影片 YOLO11x 的偵測、球場和籃球快取，重新執行不經離線拼接的 ByteTrack，交給下游處理 |
| BoT-SORT + ReID | 使用同影片 YOLO11x 的偵測、球場和籃球快取，重新追蹤。需要 CUDA，保留交接程式的實驗門檻與原始 25 FPS 設定，仍待追蹤品質驗證 |

各選項使用獨立工作目錄。上游會儲存標註影片及中間產物供核對，COURTSIDE 的回放只讀取 V2 通過驗證的座標。

## 檔案與資料語意

- `outputs/video-jobs/<id>/tracking.json` 是 Exporter V2，使用 94×50 ft、左上原點及影片實際解碼時間戳。`tracking_qa.json` 記錄來源分群、座標排除、中斷與球缺失。
- `replay.json` 是同一來源轉接至 S1 0.2.0 的回放資料。球員使用匿名追蹤 ID。遇到缺幀與 `break_before` 會分開畫線，缺失時沒有球員標記；畫面不顯示臆測的背號、節次或攻守方向。
- 網頁新工作會補回少量可核對的位置。若平滑後的位置落到場外，會檢查當幀原始偵測投影；若追蹤短暫中斷，只有在原始偵測、球場校正與中斷兩側的位置都能一致核對時才補回。品質報告的 `recovered_observations` 記錄影格、偵測索引與輸出座標。座標直接取自該幀原始觀測，未確認的偵測與畫面缺失仍保留空白。
- 同一分群同時超過五人時，Exporter V2 比較這些影格內各軌跡的上游裁判分數 `p_ref`。只有一條軌跡比其他軌跡高出至少 0.2，且出現在至少 80% 的超員影格時，才把它排除在球員之外，並在品質報告的 `crowded_outlier_tracks` 記錄分數、影格數與排除筆數。分數無法分開時不排除，超員影格保留在品質警告，2D 頁面會顯示其幀數。單純調低上游門檻 0.35 不可行：公開短片有真球員軌跡的 `p_ref` 落在 0.336–0.347。
- V2 把所有球場球座標保留為 `null`。上游的球權和事件推估不會發布到 COURTSIDE。影片不進入需要 SportVU 證據與候選的既有 S2 規則。COURTSIDE 從不中斷的軌跡計算起終點位移，Qwen3 使用實際取樣位置、分段編號及該位移，提供帶前提與時間引用的建議。證據不足時保留未確認戰術，模型驗證範圍是格式及來源引用。
- 模型、影片、環境、快取和推論紀錄均存於本機忽略目錄，Ollama 呼叫只經 loopback，無需 API Key。

## 驗證與排錯

```powershell
$env:UV_CACHE_DIR = Join-Path $PWD '.tools/nbacv/uv-cache'
uv pip check --python .tools/nbacv/.venv/Scripts/python.exe
.\.venv\Scripts\python.exe -m pytest -q
node --test tests/*.mjs
```

工作失敗會保留 `outputs/video-jobs/<id>/worker.log` 及已產生的中間檔。遇到無有效定位，先核對影片是否能清楚看到球場線。遇到缺少權重，重新執行安裝腳本並核對「匯入影片」的檔案提示。能回放但 Ollama 明示無法連線時，檢查本機服務、`ollama list` 和型號。已有的 SportVU 照常可觀看。

交接包未附組員使用的 `clip_001.mp4`、舊版 Git SHA 與對照輸出。比對組員歷史數字需提供組員原片及其 CSV／JSON／QA。公開驗證可以選用專案提供的單支 4.4 秒 `video_1.mp4`。 [公開短片來源](https://github.com/Nolan-Lo/basketball-computer-vision#download-models--input-video)

### 本機實測（2026-12-09）

RTX 5060 Ti 上用同一支公開短片跑完四種路徑。下表只記錄整合結果，未以身分或位置標註評估追蹤品質。中斷標記包含每條軌跡的首次出現。

| 方式 | 解碼影格 | 有效球員定位 | 中斷標記 |
| --- | ---: | ---: | ---: |
| Baseline | 130 | 690 | 42 |
| YOLO11x | 130 | 625 | 42 |
| 停用拼接 | 130 | 613 | 40 |
| BoT-SORT + ReID | 130 | 598 | 36 |

四個 V2 輸出的球位置均為 `null`。已用瀏覽器選檔上傳、檢視進度、開啟回放並送出 Baseline 的本機分析，核對 `2.30s` 引用可將球場定位至 `2300 ms`。Python 237 項與前端 69 項測試通過。

### 超員分群修正（2026-12-11）

`BOS-NYK_Q1_04m28s-04m20s` 的上游 track 13 是裁判（裁切圖核對），`p_ref` 0.338 略低於門檻，被分入 A 隊，使 78 / 238 幀 A 隊出現六人。套用上述規則後，7 個既有工作中只有這支影片的兩個工作觸發，排除對象都是 track 13（其餘超員軌跡 `p_ref` ≤ 0.038）；其他工作沒有超員影格。

已重新匯出 `video-a09176eff3c14521b51f2318fc8bb1b5`（觀測修正版），原始輸出保存在該工作的 `v1-20261209/`。球員定位 2,292 → 2,130 筆，補回定位 13 → 31 筆（裁判不再占用 A 隊名額），超員影格 78 → 0。其餘工作維持原輸出：它們在補回功能加入前匯出，重新匯出會同時改變補回結果，不屬於這次修正。

未處理的限制：同一人跨中斷被拆成多個匿名 ID（此片段 13 個 ID），以及遮擋時的身分互換。現有證據無法可靠地重新接回身分。
