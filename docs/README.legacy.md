# 籃球戰術分析系統

MM 課程專案，透過籃球追蹤資料分析球員移動與戰術，並以視覺化呈現分析結果。

S1 已支援 SportVU 單場事件解析、標準化 JSON 匯出，以及 2D 球場與球員軌跡回放。
可播放、暫停、逐格檢視、拖曳時間、調整速度、選取球員，並查看資料品質警告。

換電腦接續開發請先看 [交接指南](docs/handoff.md)。整合回放、S2 分析、儲存解讀與新版 COURTSIDE
工作站已於 2026-12-02 同步至 `main`；`handoff/s1-development` 保留先前的交接版本。

執行方式見 [S1 Backend](docs/backend-s1.md) 與 [球場回放](docs/local-viewer.md)。
資料來源、取得方式與使用範圍見 [資料管理](data/README.md)。

開發依據與前後端規劃見 [開發文件](docs/README.md)，包含簡報比較、系統架構、
資料交換規格與 S1 實作計畫。

## 開發階段

| 階段 | 內容 | 狀態 |
| --- | --- | --- |
| S1 | 追蹤資料整理、2D 球場與球員軌跡視覺化 | 已串接真實事件，待共同核對與展示驗收 |
| S2 | 球員時空關係、移動模式與基礎戰術分析 | 本機開發版已有動作量測、四人持球掩護候選原型；戰術準確率未驗證 |
| 具名配合原型 | Horns、Floppy、Flex、Chicago、Spain、Princeton、Triangle、Motion 的部分動作鏈 | v2 停用 Elevator；擴大掃描後六類有展示候選，Spain／Princeton 暫無命中，未驗證準確率 |
| S3 | 串接 LLM，產生有資料依據的戰術解釋 | 原有三份動作報告、九份掩護解讀，新增六份具名配合的對話解讀及二十個候選的問題／證據匯出；語意準確率未驗證 |

分工分為資料處理與戰術分析，以及視覺化與互動介面。

本機最新展示集合可直接啟動（在專案目錄執行）：

```powershell
.\.venv\Scripts\python.exe -m basketball_tactics.preview --data-dir outputs/named-llm-reviews-20261130 --port 8014
```

開啟 `http://127.0.0.1:8014/`，先展開上方「片段庫」，在「篩選與快速跳轉」的戰術名稱選擇 Horns、Floppy、Flex、Chicago、Motion 或 Triangle，
可查看具名配合候選與來源階段。新版工作區將比賽／事件片段庫、球場與播放時間軸、
分析／球員／資料分成三區；點選分析階段、角色或速度圖可回到對應來源影格。
第二次改版提供可收合片段庫、可調寬面板、雙列戰術時間軸、與球場同步的解讀／提問及完整報告模式。
版面、截圖與三種解析度驗收見 [第二次工作站改版](docs/workstation-v2.md)，第一版紀錄見 [使用者介面改版](docs/ux-redesign.md)。
本區以未訓練的時序模式規則產生，沒有同場標註要求；未命中保留無法判定。
支援範圍、套用新片段與限制見 [具名戰術原型](docs/named-play-recognition.md)。
新版規則與限制見 [擴充戰術候選](docs/extended-play-recognition.md)。固定規則新增掃描十場，
完整掃描有 68 個候選；新版精選展示共 14 場、658 片段，含舊集合共 20 個候選。
完整結果、來源與選樣差異見 [十場掃描紀錄](docs/multi-game-pattern-scan.md)。
右側「戰術解讀與提問」可閱讀六類各一份的已儲存解讀，點引用返回來源影格；
Horns／Chicago／Floppy／Flex 的局部順序支持保留候選，Motion／Triangle 的整套體系命名證據不足。
二十個展示候選皆可輸入自己的戰術想法，複製或下載含真實影格、十人取樣軌跡的提示詞與證據 JSON。
本頁不會自動送出問題，查看與匯出不需要 API Key；新問題需貼到你使用的 LLM 才會得到回答。
格式、重現與驗證見 [具名配合解讀與提問](docs/named-llm-review.md)。
搜尋「LLM」可篩選原先附解讀的六個片段，點右上「已儲存報告」，切換掩護候選可看九份分析。
解讀由本次 Codex 對話依證據包撰寫並儲存，查看與重播不呼叫模型 API；新片段不會自動產生解讀。
其中六份支持保留為掩護候選，三份證據不足；此分布不是戰術準確率。
搜尋「戰術原型」可看三場比賽的九個新示例。
其中六個片段含九個候選，另三個是規則未找到候選的案例；後者不是已驗證的負例。
來源、重現與限制見 [球場回放文件](docs/local-viewer.md)。這些產出不隨 clone 下載。

## YouTube Shorts 匯入（Windows）

已測試授權 Shorts 影片轉換為 2D 球員追蹤 JSON，並透過既有 COURTSIDE 介面回放。
需獨立的 nba_video_analysis_v2 環境、ffprobe、Node.js 與選用 yt-dlp 安裝。
從專案目錄執行：

```powershell
& .\scripts\Import-Shorts.ps1 -Preview
```

依提示輸入具備下載授權的 Shorts 網址，確認權限後自動轉換並啟動本機回放。
輸出為影片估測、匿名追蹤 ID 與保守篩選結果，尚未驗證座標準確率；球場籃球位置仍為 null，
不自動執行戰術／LLM 推論。安裝、授權、本機影片模式、輸出及限制見
[Shorts 匯入與交接指南](docs/video-import-i5b.md)。

## COURTSIDE 網頁匯入

從專案目錄執行 `& .\scripts\Start-Courtside.ps1`，開啟
`http://127.0.0.1:8023/`，使用「匯入影片」貼上已授權的完整 YouTube 影片網址或上傳完整 MP4，並選擇起訖時間（如 00:08–00:18）。
只擷取指定時間段、再執行追蹤與投影；預設片段上限 30 秒，原影片上限 20 分鐘與 200 MiB。
需 FFmpeg 與 ffprobe，既有 Shorts 結果及舊 CLI 保持相容。
同一工作區保留既有 SportVU 片段，新增影片處理進度、回放、歷史與 JSON 下載。
影片匯入完成後，同一頁右側提供「影片觀測分析」、觀測品質、可定位的連續軌跡與證據 JSON。
可複製提示詞或在設定本機 Gemini API Key 後明確同意送出濃縮證據；不會自動呼叫 API。
影片資料不等同 SportVU：定位、匿名 ID 與缺球限制仍阻止具名戰術判讀。
詳見 [網頁匯入與部署指南](docs/video-import-i5c.md) 與 [影片觀測分析 I6](docs/video-analysis-i6.md)、[完整影片區間匯入 I8](docs/video-segment-i8.md)。

## 專案結構

```text
basketball-tactics/
├── data/
│   ├── README.md            # 資料來源與取得方式
│   ├── raw/                 # 原始資料
│   └── processed/           # 處理後資料
├── outputs/                 # 圖表與分析輸出
├── frontend/                # 球場回放介面（HTML／JavaScript／Canvas）
├── src/basketball_tactics/   # Python 程式
├── tests/                   # 環境、資料與回放測試
├── .vscode/                 # 編輯器設定
├── .python-version
├── pyproject.toml
└── requirements.txt
```

GitHub 提供程式與文件。組員 clone 後，先依下列步驟安裝環境，再依
[資料準備說明](data/README.md) 下載指定比賽並產生回放資料。
原始資料與產生的輸出不會隨 clone 下載；目前需在開發電腦上啟動，尚無線上展示網址。

## 環境安裝

需要 Git 與 Python **3.12.x**。套件包含 NumPy、pandas、pytest 與串流解析器 ijson，
版本由 `requirements.txt` 與 `pyproject.toml` 指定。間接依賴尚未完整鎖定。

若 Git 提示需要驗證，請登入有存取權限的 GitHub 帳號；推送變更需要寫入權限。
若使用 GitHub CLI，可先執行：

```bash
gh auth login --hostname github.com --git-protocol https --web
```

### Windows（PowerShell）

```powershell
git clone --branch main https://github.com/alex520623/basketball-tactics.git
cd basketball-tactics
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest
```

若沒有 `py`，可在確認 `python --version` 為 3.12 後，改用 `python -m venv .venv`。

已安裝 uv 時，也可使用專案內的 Python 建立環境，再執行上述 pip 與 pytest 命令：

```powershell
uv python install 3.12 --install-dir .tools/python --no-bin --no-registry --cache-dir .uv-cache
$projectPython = Get-ChildItem .tools/python -Filter python.exe -Recurse | Select-Object -First 1 -ExpandProperty FullName
& $projectPython -m venv .venv
```

### macOS（Terminal）

先安裝符合電腦架構的 Python 3.12，再執行：

```bash
git clone --branch main https://github.com/alex520623/basketball-tactics.git
cd basketball-tactics
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -m pytest
```

每台電腦各自建立 `.venv`。目前 Windows 環境已驗證，macOS 尚待實機驗證。
目前整合版本包含 202 個 Python 測試與 47 個 JavaScript 案例。資料相關測試需要比賽原檔與匯出 JSON；缺少資料時會顯示
`skipped`，表示那些案例未執行。準備與驗證步驟見 [交接指南](docs/handoff.md)。
489 個事件的處理結果見 [同場多事件驗證](docs/multi-event-validation.md)。

## 執行球場回放

1. 依 [資料管理](data/README.md) 準備測試比賽原檔。
2. 依 [Backend 匯出步驟](docs/backend-s1.md#匯出) 產生 `outputs/s1-event-2/`。
3. 在專案根目錄執行以下命令。若已完成匯出，可直接啟動，不必重新產生資料。

```powershell
# Windows
.\.venv\Scripts\python.exe -m basketball_tactics.preview --data-dir outputs/s1-event-2
```

```bash
# macOS
.venv/bin/python -m basketball_tactics.preview --data-dir outputs/s1-event-2
```

瀏覽器開啟 `http://127.0.0.1:8000/`，終端機按 Ctrl+C 停止。可播放、拖曳、逐格檢視、
選取球員與切換軌跡。服務只監聽執行電腦的 `127.0.0.1`；其他電腦須各自 clone、安裝並啟動。
介面採 HTML／JavaScript／Canvas，無需 npm、LLM 或 API Key，組員可依資料介面延伸開發。

純 JavaScript 資料邏輯測試使用 Node.js 22 或更新版本（執行回放不需要 Node.js）：

```bash
node --test tests/test_viewer_model.mjs
```

操作、資料限制與測試結果見 [球場回放文件](docs/local-viewer.md)。

### VS Code

開啟 `basketball-tactics` 資料夾，安裝 Python 與 Pylance 擴充套件，透過
**Python: Select Interpreter** 選擇 `.venv` 的 Python。測試可由 Testing 面板執行。

## 合作流程

每台電腦在 clone 後設定自己的提交者資訊，填入實際名稱與 GitHub 驗證過的 email
（或 noreply email）：

```bash
git config --local user.name "YOUR NAME"
git config --local user.email "YOUR EMAIL"
```

`main` 保留可執行的版本，各項工作使用獨立分支。例如：

- `feat/data-loading`：資料讀取與處理。
- `feat/trajectory-view`：球員軌跡視覺化。
- `fix/...`：錯誤修正。
- `docs/...`：文件更新。

開始工作前同步 `main`，再建立自己的分支：

```bash
git switch main
git pull --ff-only origin main
git switch -c feat/data-loading
```

完成修改後執行測試，使用 `git add` 加入相關檔案，以 `git diff --cached` 檢查內容，
再 commit 並執行 `git push -u origin HEAD`。透過 Pull Request 說明變更與測試結果，
由另一位組員審閱後合併。

切換電腦前，先將工作分支 commit 並 push。另一台電腦確認工作目錄乾淨後，執行
`git fetch origin`，切換到同一分支，再以 `git pull --ff-only` 同步。若為首次取得分支，
可使用 `git switch --track origin/實際分支名`。

`.venv`、`.env`、原始資料、快取及輸出均由 `.gitignore` 排除。提交前仍須檢查程式與文件
是否含有 API Key 或其他憑證；10 MiB 以上檔案先確認儲存方式，再決定是否納入版本管理。
