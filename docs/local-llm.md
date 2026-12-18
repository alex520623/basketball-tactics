# Ollama 本機自動分析

2026-12-02。COURTSIDE 可直接按鈕分析、輸入戰術想法並取得模型回答。使用本機 Ollama，不需要搬資料或貼 JSON。保留 S1／S2、既有六份參考解讀與手動匯入功能，未修改辨識規則、門檻或原始輸出。

## 已安裝環境

- Ollama **0.40.19**，官方 Windows 安裝檔約 1.95 GB；安裝檔 SHA-256 為 `8b5714e2516809bd8b95d136d42846df2d98b87df514cd5508eb69b5e5f43143`，Authenticode 簽章有效，簽署者 Ollama Inc.。
- 安裝於 `C:\Users\TraiLab007\AppData\Local\Programs\Ollama`；標準模型目錄為使用者的 `.ollama`。由使用者明確同意安裝及下載，未更改防火牆或對外開放服務。
- 模型 **qwen3:8b**，約 5.2 GB，digest `500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41`。
- 實機 RTX 5060 Ti 16 GB、63.2 GiB RAM。`ollama ps` 確認 100% GPU，模型載入約 7.5 GB，context 16384。
- 安裝紀錄：`.tools/ollama-install-20261202/`；本體及模型不納入 Git。

官方說明：[Windows 安裝](https://docs.ollama.com/windows)、[本機 API](https://docs.ollama.com/api/authentication)、[結構化回覆](https://docs.ollama.com/capabilities/structured-outputs)、[模型](https://ollama.com/library/qwen3:8b)。

## 啟動與操作

Ollama 安裝後會在背景執行；若未啟動，可從開始功能表開啟 Ollama。確認已有 qwen3:8b，不需要每次重新下載。

```powershell
cd C:\Users\TraiLab007\MyProject\basket
.\.venv\Scripts\python.exe -m basketball_tactics.preview --data-dir outputs/named-llm-reviews-20261130 --port 8016
```

1. 開啟 <http://127.0.0.1:8016/>，展開「片段庫」，選擇一個已有證據包的戰術片段。
2. 在右側「AI 解讀」按「解釋這段戰術」或「防守可以怎麼應對」，一次點擊就送出。載入頁面或切換片段不自動分析。
3. 自訂問題用「送出問題」或 Enter 送出，Shift+Enter 換行。每次使用當次問題與片段證據。
4. 結果在同一面板顯示。點秒數定位球場影格，「查看依據」查看完整觀察，「歷史」切換同一候選的既有回答。
5. 相同資料、問題、模型 digest 與提示版本會讀取先前結果，不再次推論。來源或問題改變時，不會把舊回答套用到新問題。
6. 網址加上 `?debug=1` 可查看模型、生成時間及「引用不符」的句子。原始提示詞、JSON／TXT 與手動匯入位於開發者模式的「進階資料」。

目前適用十九個片段內的二十個已備妥候選，並非所有六百五十八個片段或完整比賽。沒有證據包的片段會停用按鈕並說明缺少分析資料。

## 資料與服務邊界

`LocalReviewService` 是新增模組，未重寫既有 Backend 或 OpenAI 服務。新增 `GET /api/local-llm/status` 與 `POST /api/local-llm/analyze`，固定由 Python 連接 `127.0.0.1:11434/api/chat`，模型固定 qwen3:8b。使用 http.client，沒有代理、重新導向、雲端 fallback、自動重試或自動下載。

瀏覽器只傳 clip_id、candidate_id、問題與 request_id，不能指定模型、endpoint、提示詞或追蹤證據。Backend 依 manifest 讀取來源並重建證據包，核對 S1／S2 雜湊、真實位置、量測與指紋；問題最多兩千字，POST 最多 16 KiB。同源、Host 及 X-Requested-With 檢查保留。

S3 使用已核對的規則候選、步驟、角色、球員間距及淨位移。每筆事實有片段秒數和來源影格。推定持球者取平面球距小於 3 ft 的最近球員，沒有唯一符合者時保留未知。原始座標、球員 ID 和比賽時鐘不進入提示。進階資料的 TXT 與手動請求 JSON 也使用 `POST /api/local-llm/facts` 提供的同一份證據。

提示版本 `local-candidate-facts-2.1.0`，啟用 Qwen3 推理、temperature 0、context 16384、最多 6144 個輸出 token，單次連線逾時 180 秒。模型評估指定候選，結論分為支持、部分支持、不支持。程式將兩人間距寫成包含量測秒數、兩個姓名及 ft 數值的完整句子，並核對所有步驟及量測時間（±0.05 秒）、球員配對、推定持球者與引用 ID。一般模式會略過引用不符的句子並顯示句數，開發者模式可檢視被略過的文字。格式不完整、截斷或版本不符的結果仍會拒絕。

快取位於 `.tools/ollama-reviews-v1/`，依問題及來源指紋、模型 digest 和提示版本分開，以獨占新檔寫入，不覆寫既有結果。來源與模型版本變更會產生新快取。損壞的既有快取保留並回報，程式不直接刪除或覆寫。

實際推論嘗試的輸入與原始回覆另存 `.tools/ollama-attempts-v1/`，包含未通過的結果供查核；中間推理文字不顯示於產品介面。接受的回答也會存於當前網址來源的瀏覽器暫存，可下載 JSON 備份；不同 port／瀏覽器不共享瀏覽器紀錄。

## 驗收與品質限制

Python **227 項通過，51.82 秒**；JavaScript **56 項通過**；pip check 與 git diff --check 通過。新增測試包含真實來源重建、四十組跨語言請求指紋相等、位置轉置保持不變、格式與引用拒絕、條件式建議、版本及問題綁定、重複請求、重啟後快取、損壞快取保留與 HTTP 邊界。這些測試不計算戰術準確率。

實際使用 PHI @ TOR、2015-12-13、事件 24、`0021500355-e24-s002`。初版回覆偏籠統，下一版量測引用不完整，被驗證器擋下；原始診斷保留於 `outputs/ollama-diagnostic-20261202-164950/`。調整引用契約後實際生成並通過格式與引用檢查，結果保存於 `outputs/ollama-verification-20261202-165133/`，一次推論約 **27.22 秒**（含推理，非效能保證）。早期冷啟動曾約 77 秒。沒有執行付費模型呼叫。

GSW @ NOP 事件 89 的手遞手步驟以 19.60 秒的量測影格為準，步驟卡、球場標註和回答引用可跳到同一畫面。查看依據可見 Cunningham 與 Douglas 相距 2.43 ft，以及由該影格的球距推定的持球者。

本次完成本機自動分析與直接提問的工程流程；完整多輪對話、任意全場分析及模型品質改善仍是後續工作。

瀏覽器已實際完成一次預設分析快取讀取、一次新問題推論、重複問題快取讀取、重新整理後重選候選還原、量測跳轉到 18.24 秒及完整報告返回球場。分析中可以播放球場，兩個送出按鈕會停用以避免重複請求。1440×900、1280×720 與1920×1080 沒有頁面水平溢出；右側內容獨立捲動。驗收截圖位於 `outputs/ollama-ui-20261202-1796201827248/`。

![本機模型回答與球場](../outputs/ollama-ui-20261202-1796201827248/local-answer-1440.jpg)

![直接輸入問題](../outputs/ollama-ui-20261202-1796201827248/question-1440.jpg)

## 2026-12-10 調整與 2026-12-11 檢查

2026-12-10 的面板與 S3 事實調整（提示版本 `local-candidate-facts-2.1.0`、事件 89 以 19.60 秒量測影格為準）截圖位於 `outputs/s3-quality-20261210/` 與 `outputs/ai-panel-20261210/`（分析前、分析中、完成）。

2026-12-11 在新啟動的 8019 預覽程序檢查：「解釋這段戰術」讀取既有快取，三則引用可跳轉，19.60 秒引用定位到 `00:19.60`；「匯入影片」可開啟並列出本機影片工作；主控台沒有錯誤。這次未執行新推論。測試結果：PowerShell 執行 Python 215 項通過、39 項因本機缺少 SportVU 原始樣本（`.tools/sportvu-review/0021500476.json` 等）略過；JavaScript 75 項通過。在 Git Bash 執行時，`test_dataset_audit` 的空壓縮檔測試會因取用 GNU tar 而失敗；PowerShell 使用 Windows tar 時通過。
