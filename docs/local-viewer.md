# S1 球場回放

讀取 Backend JSON 0.2.0，在 2D 球場呈現球員、球與移動軌跡，支援播放控制與品質警告檢視。
Frontend 組員可以沿用此介面或另選技術，Backend 資料介面保持相同。
資料來源與允許使用範圍見 [資料管理](../data/README.md)。

## 檔案與介面

| 檔案 | 用途 |
| --- | --- |
| `frontend/index.html` | 頁面與可鍵盤操作的控制項 |
| `frontend/styles.css` | 桌面與窄螢幕排版 |
| `frontend/app.mjs` | JSON 載入、Canvas 繪圖、播放與球員選取 |
| `frontend/model.mjs` | 規格檢查、依時間取影格、軌跡分段與座標映射 |
| `frontend/workbench.mjs` | 比賽／事件片段庫、分析圖層、來源階段時間軸及 S2 速度圖 |
| `src/basketball_tactics/preview.py` | 只監聽 127.0.0.1 的本機靜態服務 |
| `tests/test_preview.py` | 真實匯出 HTTP 路由、HEAD、Host 與路徑限制測試 |
| `tests/test_viewer_model.mjs` | 真實片段與明確故障注入的資料邏輯測試 |

服務提供 `/`、四個前端資產（CSS、app、model、workbench）、`/data/manifest.json` 與 manifest 列出的
`/data/clips/*.json`，以及選用的 `/data/analysis/*.json`、`/data/reviews/*.json`、
`/data/tactics/*.json`、`/data/tactical-packets/*.json`、`/data/tactical-reviews/*.json`、`/data/named-plays/*.json`。
另有明確的 `/api/llm/status`、`/api/llm/input/{clip_id}` 與手動 POST 的
`/api/llm/analyze`；最後一項才會呼叫已設定的 OpenAI API。
不提供原始比賽檔、資料夾列表、`.env` 或 Git 內容。
啟動前檢查每個資產不超過 10 MiB，片段路徑不得離開指定資料夾。
目前透過開發電腦上的 HTTP 服務執行，未提供線上展示、帳號或寫入功能。
每位組員都能 clone、準備資料並啟動；此 repository 尚未部署網站，啟動命令須在開發電腦執行。

## 啟動

先完成 [README](../README.md) 的環境安裝，以及 [Backend 匯出步驟](backend-s1.md#匯出)。
確認 `outputs/s1-event-2/manifest.json` 與 `clips/` 已產生，再從專案根目錄執行下列命令。
另一台電腦需先依 [資料準備](../data/README.md) 取得原檔並執行匯出。

```powershell
.\.venv\Scripts\python.exe -m basketball_tactics.preview --data-dir outputs/s1-event-2
```

```bash
.venv/bin/python -m basketball_tactics.preview --data-dir outputs/s1-event-2
```

用瀏覽器開啟終端機顯示的 `http://127.0.0.1:8000/`，保留終端機，Ctrl+C 停止。
若 port 已被使用，另加 `--port 8001`，再開啟對應網址。
修改 HTML／CSS／JS 後重新整理瀏覽器；修改 Python 服務或匯出清單後重啟服務。
直接雙擊 HTML 不支援此載入方式。執行回放不需要 Node.js、npm 或額外 Python 套件。

## 工作區操作（2026-11-29）

左側先選比賽，再用搜尋、分析類型篩選事件。清單每次顯示 60 筆，可按「顯示更多片段」；
「依名稱快速跳轉」仍可存取全部符合片段。無符合結果時保留目前回放。

中央可播放、暫停、逐格、拖曳時間、改變速度與軌跡長度。點選球場球員或右側名單會聚焦
該球員；姓名可另外開啟。「展開球場」暫時收起兩側，Esc 或還原按鈕可返回。
球場取得焦點時，空白鍵播放／暫停，左右方向鍵逐格。上下翻轉只改變顯示。

右側有戰術分析、球員、資料三個頁籤。分析圖層包含現有具名模式、持球掩護、動作量測、
外部研究註解；數字是本片段的結果筆數。點選配合階段與下方階段時間軸可跳到來源影格，
點角色會選取對應球員。速度圖直接呈現已匯出的 S2 motion_intervals，保留中斷；
可點曲線或以 Tab／Enter 定位其中的來源區間。資料頁可點品質警告跳到來源位置。

右上「已儲存報告」保留既有報告與選用 API 入口；沒有報告時明確顯示空狀態。
此介面改版沒有新增 S3，也不會自動呼叫模型產生分析。詳細查核與設計決策見
[使用者介面改版](ux-redesign.md)。

## 已儲存的本機分析報告

`reports/s3-local-reviews-20261127.json` 保存三個研究片段的 Codex 對話分析：
觀察事實、可能解釋、有前提的建議與資料限制。每項分析引用 S2 的 evidence ID。
它們採用既有外部 DRIVE／CUT 標註，尚未經獨立教練或影像驗證，也不是新的戰術辨識結果。

已有 `outputs/s2-evidence-20261127` 時，可建立新集合；目標存在會拒絕執行，不覆寫。

```powershell
.\.venv\Scripts\python.exe scripts/build_local_review_collection.py --base-dir outputs/s2-evidence-20261127 --reports reports/s3-local-reviews-20261127.json --output-dir outputs/s3-local-reviews-20261127
.\.venv\Scripts\python.exe -m basketball_tactics.preview --data-dir outputs/s3-local-reviews-20261127 --port 8005
```

開啟 `http://127.0.0.1:8005/`，選前三個研究片段，即可看到「本機戰術分析報告」。
引用按鈕會跳至對應動作的開始影格並選取球員，亦可下載完整報告 JSON。
報告缺少、引用錯誤或來源 hash 不一致時，頁面顯示原因，球場回放仍可使用。

建立集合與查看報告不需要 API Key，也不呼叫模型 API；片段與 S2 檔案逐位元組複製，
網頁核對報告記錄的 SHA-256 與實際載入的追蹤片段、S2 證據。
來源變更後須重新判讀並保存相符報告，不能只改 hash 沿用舊結論。
OpenAI 即時分析另外收在預設摺疊的選用區域，按下分析才會呼叫外部模型。

## 使用本機完整比賽

2026-11-28 將既有 `0021500476.json` 的全部可轉換事件匯出為新的網頁集合：
489 個來源事件中有 482 個可轉換，產生 629 個連續片段、208,418 個影格（含事件間重疊）。
處理政策沿用 120 ms 分段、不插值、不合併時間衝突；沒有下載其他比賽。

```powershell
.\.venv\Scripts\python.exe -m scripts.build_full_game_collection --input data/raw/0021500476.json --base-dir outputs/s3-local-reviews-20261127 --output-dir outputs/full-game-20261128
.\.venv\Scripts\python.exe -m basketball_tactics.preview --data-dir outputs/full-game-20261128 --port 8006
```

輸出目錄已存在時不重跑匯出，直接啟動第二行即可。網址為 `http://127.0.0.1:8006/`。
可用搜尋框篩選 `Q1`、`event 197` 或 `報告`。每次只載入選定片段，不預先載入整場影格。

原有 15 個片段、3 份 S2 證據與 3 份本機報告逐位元組保留；其餘片段只有回放，
未補造戰術標註或分析報告，也不批次呼叫模型。event 視窗可重疊，不能當成獨立進攻回合。

`export-report.json` 記錄所有事件的結果。5 個空事件為 447、517、522、524、544；
2 個時間衝突事件為 215、216，均保留原因並拒絕匯出，原始資料沒有更動。

## 多人戰術候選原型（2026-11-29）

從三場已查核且未發現相鄰時間衝突的比賽，新增六個候選片段、共九個疑似持球掩護，
另保留三個規則未找到候選的示例。這是展示選例，不是戰術準確率評估集。
基準集合的 629 個片段、S2 與本機報告逐位元組保留，新的集合共有 638 個片段。

```powershell
.\.venv\Scripts\python.exe -m scripts.build_tactical_collection --audit-index outputs/dataset-audit-20261129/game-index.json --base-dir outputs/full-game-20261128 --output-dir outputs/tactical-prototype-20261129
.\.venv\Scripts\python.exe -m basketball_tactics.preview --data-dir outputs/tactical-prototype-20261129 --port 8007
```

集合已存在時只執行第二行。搜尋「戰術原型」可只看九個新示例。
選候選後可查看 H／S／DH／DS 四個推估角色，按準備、交會、後續跑位跳至來源影格。
球場以角色外框及虛線顯示前／後時窗的幾何配對；角色標記僅在候選視窗內顯示，可關閉。
下載的 `tactics/{clip_id}.json` 保存來源 hash、參數、前後全隊配對、逐格四人位置、距離與防守關係觀察。
檔案遺失或來源／數值／角色驗證失敗時，回放仍可使用，候選內容不顯示。

原型 `src/basketball_tactics/tactics.py` 不讀取外部研究標籤：

- 以前 800 ms 的球距離與最近者間距投票，推估發起持球者；占比是規則通過比例，不是戰術信心。
- 比較全隊五對球員前、後 600 ms 的平均距離，找最小總距離的一對一空間配對；不當作確認的盯防。
- 同時檢查持球者接近／離開同隊候選、候選的局部低速，以及原防守配對靠近；球員靠近本身不足以觸發。
- 局部速度使用交會前後約 160 ms 的端點位移／實際時間差；交會階段至 anchor 後 400 ms。
- 交會後 200 ms 起檢查兩名防守配對同時靠近且球靠近發起者的持續時間；這不是已確認的包夾。
- 候選時窗前 1200／後 1800 ms，所有球員與球須完整且在參考場內，不跨時間間隙、節次或軌跡中斷。

規則數值為明列的工程選擇，未訓練或以戰術標註校準。研究引用僅支持四人關係分析的設計背景，
並非重製該論文分類器。未確認攻擊籃框、身體接觸、犯規或意圖；順下／外彈、沉退、擠過／繞下保留未知。
本區文字是程式規則產生。下節的新 S3 面板另行展示依相同候選與知識包撰寫的對話 LLM 解讀。
原始座標、S1 前處理與既有研究標籤沒有更改，產生與展示均不呼叫付費 API。

## 多人候選的儲存 LLM 解讀（2026-11-29）

最新具名戰術原型改用 `outputs/named-plays-20261129-v2` 與 port `8009`，
保留本節的所有報告，另加五個 Horns 起手式候選。
操作與完整規則見 [具名戰術原型](named-play-recognition.md)；下列 `8008` 仍是上一版 S3 集合。

```powershell
.\.venv\Scripts\python.exe -m basketball_tactics.preview --data-dir outputs/tactical-reviews-20261129 --port 8008
```

開啟 `http://127.0.0.1:8008/`，搜尋「LLM」篩選六個片段；上方候選選單會同步切換九份解讀。
保留全部 638 個片段及原有三份動作報告。另三個未觸發候選的示例沒有自動生成 LLM 解讀。

本次 Codex 對話讀取證據後撰寫分析，儲存於 `reports/tactical-reviews-20261129.json`，
不是由規則模板產生文字，也沒有呼叫外部模型 API。頁面重播直接讀取檔案，無需 Key；
加入新資料不會自動推論，若要擴充需準備新證據並另行撰寫、綁定報告。
目前六份支持保留為掩護候選、三份證據不足；此為未獨立驗證的解讀分布，不能算辨識準確率。

每份分為追蹤觀察、戰術推論、防守反應、條件式建議、限制。
輸入保留關鍵影格的全部球員與球位置、每隔一個來源影格的四人軌跡及全部關鍵影格、
其餘球員的起點／交會／終點位置、來源量測與版本化知識規則。
不插值、不更改座標、不加入人工真值；攻擊方向、接觸、控制權及實際盯防責任仍有缺口。
因此沒有確認順下、外彈、沉退或最優決策；球移離初始持球者時，報告明示建議的時間前提。

來源鏈為 S1 片段 → S2 候選 → 證據包 → 儲存報告，使用 SHA-256 綁定。
發布程式會從原始片段重建證據包，拒絕陳舊來源、座標變造、未知引用或缺少前提的建議。
前端再次核對來源、位置、量測及引用；報告失敗時顯示原因，仍保留回放與可用 S2。
文字量測數字由已核對的 measurement key 顯示，引用按鈕跳至實際影格；這些工程檢查不驗證戰術語意。

重現時必須選擇不存在的新輸出目錄，不能覆寫原產物：

```powershell
.\.venv\Scripts\python.exe -m scripts.prepare_tactical_reviews --base-dir outputs/tactical-prototype-20261129 --knowledge reports/tactical-knowledge-1.0.json --output-dir outputs/tactical-inputs-reproduced
.\.venv\Scripts\python.exe -m scripts.build_tactical_review_collection --base-dir outputs/tactical-prototype-20261129 --packets-dir outputs/tactical-inputs-reproduced --reports reports/tactical-reviews-20261129.json --output-dir outputs/tactical-reviews-reproduced
```

報告綁定特定來源與知識版本；變更來源時不能沿用原判讀。
2026-11-29 本機驗證：Python **135 passed**、Node **27 passed**、`pip check` 通過。
Windows 沙箱預設暫存目錄曾超出路徑長度、另拒絕原子目錄重新命名；完整測試改用本機獨立短路徑後通過，沒有改變分析規則。
瀏覽器驗證九份解讀、三個無候選示例、三份舊報告、36 次來源跳轉與 56 個量測顯示；
陳舊／缺失／變造報告均保留回放，手機無橫向溢出，測試期間零模型 API 請求。
驗證紀錄與截圖保存於 `outputs/tactical-reviews-20261129/reviews-qa-*.json`／PNG。

## 操作與資料意義

- 播放／暫停、時間拖曳、回到開頭、前後一格、0.25／0.5／1／2 倍速；片尾自動停止。
- 軌跡可隱藏或顯示最近 1／3／5 秒、完整片段；選球員名單或球場上的點可聚焦球員。
- 資料觀測可展開警告，點擊有本片段 frame_index 的項目可跳到該影格。
- 時間控制採 `t_ms`，取不晚於游標時間的最近影格；不插值、不強制固定 40 ms。
  game clock 與 shot clock 另行顯示，不作播放時間軸。切至背景分頁會暫停。
- 軌跡使用 Backend 的 segments，不跨缺漏或 break_before 連線；倒回時不保留未來點。
  缺球時不繪球，球員缺席時不繪該點，名單標示此影格缺少位置。
- 畫面保持 94:50 來源場地比例與 feet 數值，周圍留 6 ft；場外點不夾回界內。
  超出留白的點可能在畫布外，仍可從名單數值與警告查閱。
- 預設以來源 x 向右、y 向下檢視；上下翻轉只改畫面，不修改 JSON。
  來源方向仍未確認，不以所在半場推斷攻守、持球者或完整進攻回合。
- 球場線條依 [NBA 場地規則](https://official.nba.com/rule-no-1-court-dimensions-equipment/)
  畫參考幾何；不是從影片校正得到。球的位置只畫 2D，未用 z 模擬球的大小或高度。
  球衣號碼、球員身分與隊伍取自 Backend，顏色固定依 teams 順序。

## 測試與重現

```powershell
$env:SPORTVU_SAMPLE = (Resolve-Path data/raw/0021500476.json).Path
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
node --test tests/test_viewer_model.mjs
```

```bash
SPORTVU_SAMPLE="data/raw/0021500476.json" .venv/bin/python -m pytest -q
.venv/bin/python -m pip check
node --test tests/test_viewer_model.mjs
```

JS 測試需 Node.js 22+，驗證環境使用 24.19.0。上述命令假設原檔位於 `data/raw/`、匯出位於
`outputs/s1-event-2/`。原檔路徑不同時請修改 `SPORTVU_SAMPLE`；匯出目錄不同時，先將
`SPORTVU_EXPORT` 環境變數設為該目錄，Python 與 JS 測試都會讀取它。

測試顯示 `skipped` 表示缺少對應資料，該案例尚未執行。若明確指定的檔案或目錄不存在、
格式不符，則會失敗。測試使用的原始資料與匯出檔不隨 Git clone 提供。

2026-11-14 整合版本 Windows 測試結果：Python **52 passed**（環境 4、Backend 24、
回放服務 9、全場驗證 15），JS **7 passed**，無 skip；
`pip check` 通過。JS 逐一檢查全部 524 個非固定間隔邊界，並驗證視窗軌跡、缺漏中斷、
錯誤版本／路徑、異常值、負座標及畫面翻轉；故障注入使用真實事件複本，未作展示資料。

驗證片段為 2015-12-30 LAL @ BOS，原始 eventId="2"，525 影格、20,959 ms、10 人與球。
39／40／41 ms 間隔原樣使用，24 筆負 x 警告原樣呈現。畫面影格編號從 1 開始，
Backend 的 frame_index 從 0 開始，例如畫面「影格 393」對應 frame_index=392。

瀏覽器人工操作已確認：逐格、時間滑桿、播放／暫停與片尾停止、球員名單選取、速度與
軌跡選單、軌跡開關、上下翻轉、警告跳至影格 393。暫停後時間保持不動，名單顯示
Larry Nance Jr. 的 x=-0.2 ft，而非夾回 0。1440×1000 桌面與 375×812 窄螢幕已檢查，
窄螢幕沒有水平溢出；測試時瀏覽器未記錄 JS error／warning。
畫面截圖等驗收紀錄可放在 `outputs/`，不提交 Git。

尚待雙人共同驗收：與來源畫面核對座標方向、課堂展示範圍與授權，以及實驗室電腦／macOS
實機重建。單片段測試不等於所有比賽都已驗證；多片段切換介面已支援，但尚無多片段真實
匯出作瀏覽器驗收。正式 Frontend 技術、分享方式與部署仍待組員確認。
