# 具名配合的證據、解讀與提問

2026-11-30 本機工程版本，以十場掃描後的精選集合為來源。S1 轉換、S2 辨識規則、門檻與候選結果均未變更。
目前介面已改為右側解讀／提問面板；新版啟動與操作見 [第二次工作站改版](workstation-v2.md)。下文保留資料格式與第一版實作紀錄。

## 可以操作的功能

在專案目錄執行：

```powershell
.\.venv\Scripts\python.exe -m basketball_tactics.preview --data-dir outputs/named-llm-reviews-20261130 --port 8014
```

開啟 <http://127.0.0.1:8014/>，展開片段庫依戰術篩選並選取事件，右側切換「解讀」。

- 「已儲存解讀」列出事實、戰術解釋、防守觀察、具有前提的調整建議及限制。引用按鈕關閉視窗並跳回對應來源影格；量測引用也選取該球員。
- 「我的戰術想法」可輸入最多兩千字，複製或下載包含問題的提示詞 TXT，也可下載單一候選的證據 JSON。切換案例時分別保留本次開啟頁面期間輸入的問題；重新整理後不保留。
- 問題不會自動送出，網頁不會自動回答新問題。需將複製的內容貼到使用者自行選擇的 LLM。
- 沒有儲存解讀的候選會顯示空狀態及匯出入口；沒有證據包的舊集合不顯示其他案例的解讀。

此流程沒有模型 API 呼叫，也不需要 API Key。原有動作／掩護報告和可選的手動 API 功能保留。

## 本機成果與適用範圍

最新集合仍有十四場比賽、六百五十八個片段、二十個具名配合候選；十九個正候選片段包含二十個證據包。
六類各選索引中的第一個例子進行本次 Codex 對話依證據解讀，未依支持與否挑選。

| 類別 | 已儲存解讀的片段 | 證據判讀 |
| --- | --- | --- |
| Horns | `0021500035-e200-s001` | 雙高位、雙底角及高位接應順序支持局部候選 |
| Chicago | `0021500035-e89-s001` | 繞出後近距離接應相容；手遞手與接觸未確認 |
| Floppy | `0021500098-e54-s001` | 底線出發、靠近掩護候選及外移接應支持局部候選 |
| Flex | `0021500355-e24-s002` | 底線橫切接續原掩護者使用下掩護的順序支持局部候選 |
| Motion | `0021500162-e435-s001` | 傳、切、補位線索不足以確認整套進攻體系 |
| Triangle | `0021500475-e289-s001` | 起始三角站位及後續球路不足以確認整套三角進攻 |

上述支持程度不是標註真值、機率、校準信心或辨識準確率。所有候選仍維持原本未驗證狀態。
沒有影片、身體朝向、接觸與完整終結結果，無法確認掩護意圖、合法性、防守責任或最佳方案。
防守敘述限於所見位置；幾何接近不代表盯防責任。所有建議都帶有可核對的適用前提。
Spain／Princeton 在目前展示集合仍無候選；Elevator 維持停用。

## 資料交換與來源約束

- `src/basketball_tactics/named_review.py` 從現有 S1 JSON 與具名候選產生 `named_action_evidence_packets`，版本 `1.0.0`。
- `named-packets/{clip_id}.json` 包含 clip／named artifact 的 SHA-256、原始 tracking SHA-256、候選角色／階段／量測、球員名單、關鍵影格、十名球員及球的取樣軌跡。
- `trajectory.xy` 依 `player_order` 排列，使用實際來源影格，每包約二十個等距影格索引取樣加所有關鍵影格，最多四十個取樣點。不補幀、不跨缺球、缺球員、時間跳躍或軌跡斷點。
- 原始單位為 ft，保留來源座標；攻擊籃框方向是假設。量測由來源座標重新計算並核對，影格引用皆有獨立 `evidence_id`。
- 每個候選的 `fingerprint` 綁定完整證據內容，儲存解讀再綁定證據檔案 SHA-256。任何來源變更均需重新產生並檢查解讀。
- `named-reviews/{clip_id}.json` 的類別為 `saved_named_action_reviews`，允許同片段中僅部分候選有解讀。來源為 `Codex / conversation_llm_review`，`api_called:false`、`semantic_accuracy_verified:false`。
- Python 發布前重新產生證據並逐項核對，再驗證引用、量測及條件；前端依實際 S1 影格驗證座標、角色、階段、取樣、量測及來源雜湊。拒絕外部引用、錯誤來源與虛假的已驗證宣稱。
- 文字中的數值透過已綁定的量測引用呈現；其他敘述不得自行增加阿拉伯數字數值。此結構驗證無法證明戰術語意正確。
- 伺服器僅開放 manifest 明列且 ID／目錄相符的 JSON，維持 loopback、路徑與檔案大小限制。

所有原有一千三百四十三個 S1／S2／儲存報告／具名辨識資源逐位元組保留，新增內容另存於新集合。
原始資料、產生的集合與 `.tools` 不進 Git；已撰寫的六份結構化解讀位於 `reports/named-reviews-20261130.json`。

## 重現

以下兩個輸出目錄必須使用尚不存在的名稱。程式拒絕覆寫現有輸出。

```powershell
.\.venv\Scripts\python.exe -m scripts.prepare_named_reviews --base-dir outputs/multi-game-patterns-20261129/collection --output-dir outputs/named-inputs-NEW
.\.venv\Scripts\python.exe -m scripts.prepare_named_reviews --base-dir outputs/multi-game-patterns-20261129/collection --prepared-dir outputs/named-inputs-NEW --reviews reports/named-reviews-20261130.json --output-dir outputs/named-reviews-NEW
```

目前有效輸入索引為 `outputs/named-llm-inputs-20261130-v2/index.json`。較早的 `outputs/named-llm-inputs-20261130/` 保留為開發紀錄，不作目前發布來源。
原集合與原始 SportVU 檔須先存在；此命令不會下載資料，也不呼叫 LLM。
儲存解讀需要人工／對話實際依證據撰寫，腳本只檢查與發布，不產生假回答。

## 驗證

```powershell
$env:SPORTVU_SAMPLE = (Resolve-Path data/raw/0021500476.json).Path
$env:SPORTVU_EXPORT = (Resolve-Path outputs/named-llm-reviews-20261130).Path
.\.venv\Scripts\python.exe -m pytest -q
node --test tests/*.mjs
.\.venv\Scripts\python.exe -m pip check
```

新增測試核對二十個真實證據包、六份引用解讀、所有原資源保留、來源／軌跡／引用竄改拒絕、禁止覆寫與 HTTP 白名單。
帶入上述本機原始資料與集合後，Python 202 項全部通過（51.01 秒，無略過）；Node 44 項全部通過。
`pip check` 無相依性衝突，`git diff --check` 無空白錯誤。
瀏覽器實測六類解讀、影格引用跳轉、問題複製、候選分別保留問題、無解讀空狀態、1366×768 與 390×844 排版；瀏覽器無錯誤或警告。
畫面及操作紀錄位於 `outputs/named-llm-reviews-20261130/*1795975100568*`。

語意品質與戰術準確率尚未獨立驗證。下一階段可先用匯出問題與證據在選定的 LLM 做新方案分析，再決定是否實作結構化回答匯入；目前不自動執行此步驟。
