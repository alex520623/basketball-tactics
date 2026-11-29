# 資料準備

S1 使用 NBA SportVU 2015–16 籃球追蹤資料。第一次執行時，需要先準備一場比賽的原始檔，
再用 Backend 轉成球場回放介面能讀取的 JSON。

## 要準備哪份資料？

最小開發測試使用 **2015-12-30 湖人對塞爾提克**，比賽編號為 `0021500476`。
原始檔來自 [NBA-Player-Movements](https://github.com/linouk23/NBA-Player-Movements)，
單場下載連結與檔案核對資訊見 [測試比賽說明](../docs/sportvu-assessment.md#已驗證的單場-sample)。
最小測試只需這一場，解壓後的檔名是 `0021500476.json`；完整壓縮檔下載見下方說明。

## 取得檔案後怎麼執行？

1. 將 `0021500476.json` 放進專案的 `data/raw/`。
2. 按照 [Backend 匯出步驟](../docs/backend-s1.md#匯出)，匯出事件編號 `2` 的片段。
3. 完成後會產生 `outputs/s1-event-2/`，裡面有片段清單與球員位置資料。
4. 按照 [球場回放操作說明](../docs/local-viewer.md#啟動) 啟動服務，即可在瀏覽器查看回放。

已有原始檔時可直接使用，不必重複下載；檔案放在其他位置時，將匯出命令的 `--input`
改成該檔案的路徑。已產生上述輸出時，可直接從第 4 步啟動回放。
兩人使用同一份原始檔與匯出參數，就能產生相同的片段資料。

## 這幾個資料夾各放什麼？

| 路徑（相對於專案根目錄） | 用途 | 檔案怎麼來 |
| --- | --- | --- |
| `data/raw/` | 存放比賽原始檔，例如 `0021500476.json` | 下載並解壓後放入 |
| `data/raw/sportvu-2015-16-archives/` | 固定來源版本的 636 個單場 `.7z` 壓縮檔 | 使用者授權的完整下載，不批次解壓 |
| `outputs/s1-event-2/` | 存放回放介面讀取的片段清單與位置 JSON | 執行 Backend 匯出命令後自動產生 |
| `data/processed/` | 預留給後續資料處理使用，目前尚未使用 | 目前不需要放任何檔案 |

這些資料檔不會上傳到 GitHub。組員 clone 專案後，仍需依上述步驟準備原始檔並產生輸出。
程式、操作文件與資料格式會透過 GitHub 同步。

## 完整壓縮檔下載與續傳

2026-11-28 使用者授權下載固定版本 `f7d4cf2c7e607029abfd5715a0d4073bedae328e`
的全部 636 個單場壓縮檔，清單大小合計 3,793,503,906 bytes。
來源仍為上述 NBA-Player-Movements repository，不下載 Git 歷史或其他資料集。
2026-11-29 完成 636／636 個檔案的取得與逐檔來源核對：新下載 635 個，
沿用已驗證的本機壓縮檔 1 個，總大小與來源清單一致。

下載器將來源大小與 Git blob SHA-1 逐檔核對，另記錄 SHA-256。
`receipts/` 中每次執行會產生新的 inventory、JSONL 紀錄及完成摘要；以摘要的
`complete`、`verified_count` 與 `verified_bytes` 判斷完整性。
既有檔案不覆寫：符合來源者直接沿用，不符合者回報錯誤並保留。
中斷後再次執行會重新核對並跳過已完成檔案；未完成的 `.partial/` 檔保留供檢查，
下一次會以新暫存檔下載。遇到錯誤會停止派送新請求，沒有自動重試。

在此開發機的專案根目錄繼續未完成的下載：

```powershell
.\.venv\Scripts\python.exe -m scripts.download_sportvu_archives --inventory .tools/annotation-audit-20261127/source-tree.json --destination data/raw/sportvu-2015-16-archives --reuse-archive .tools/sportvu-sample-20261116/12.30.2015.LAL.at.BOS.7z --workers 4
```

來源有 5 個小於 100 KB 的異常小檔，亦照原樣下載並記錄在摘要的 `source_size_anomalies`。
下載驗證只保證與固定來源相符，不表示壓縮檔內有完整或可用的比賽。
此次下載不批次解壓、轉換、訓練或呼叫 LLM；原有單場 JSON 與回放輸出保留。

## 全部資料的解壓與原始品質檢查

使用 Windows 既有的 `tar.exe` 讀取 `.7z`，不需新增解壓軟體。
每個壓縮檔先核對來源大小與 Git blob hash，再列出內容；只接受單一安全檔名的 JSON，
解到以壓縮檔名稱分組的新目錄。解壓時由 tar 檢查 CRC，JSON 另記錄 SHA-256。

```powershell
.\.venv\Scripts\python.exe -m scripts.audit_sportvu_dataset --inventory .tools/annotation-audit-20261127/source-tree.json --archives data/raw/sportvu-2015-16-archives --extracted data/raw/sportvu-2015-16-extracted-20261129 --reports outputs/dataset-audit-20261129 --workers 8
```

解壓目錄或報告目錄已存在時會拒絕執行；重跑請另外命名，保留舊紀錄。
`summary.json` 是全體摘要，`game-index.json` 是逐檔索引，`games/` 保存每場的逐事件統計。
`config.json` 與 `progress.jsonl` 保存設定及完成紀錄。

檢查內容包含 JSON 可讀性、比賽 ID／日期、隊伍與名單、空事件、原始 moment／entity 結構、
相鄰時間衝突／重複、時間回退、大於 120 ms 的間隙、缺球、非十人影格、座標與時鐘問題。
1000 ft 的極端值參考及 120 ms 的間隙參考沿用目前 Backend 設定；檢查只計數、不修正。

這是原始資料檢查，沒有對全部比賽執行 S1 轉換，也不保證每場比賽完整。
統計包含事件視窗間的重疊，不能當成不重複影格或獨立進攻回合數。
沒有插值、去重、補標籤、訓練或 LLM 呼叫，既有原始檔及網頁集合保留。

2026-11-29 完成全部 636 個壓縮檔的檢查：631 份含可讀追蹤資料，4 個空壓縮檔，
1 份 JSON 沒有追蹤資料；沒有解壓或 JSON 解析失敗。共解出 632 個 JSON，
64,483,780,184 bytes（約 64.48 GB）。資料與報告分別位於上述命令指定的新目錄。

631 場含追蹤資料的檔案中，203 場共涉及 1,144 個相鄰時間衝突事件，
515 場有非十人觀測，2 場有名單未收錄的球員點，1 場有重複 entity ID。
各場皆有缺球、空 shot clock 或時間間隙紀錄；它們是原始觀測品質旗標，並非整場不可用的判定。
後續需按事件篩選或人工核對，尚未批次套用 S1 匯出。

`verification.json` 另核對全部報告覆蓋、事件計數、解壓檔案大小、日期及既有 sample。
全部含追蹤資料的檔案皆觀測到第 1～4 節，且壓縮檔日期與 JSON 日期一致，
但仍不能據此保證比賽的每一段都完整。

## 使用範圍

原始資料的授權仍待確認。目前以開發電腦上的資料保存、檢查與本機回放為限，
不公開提供原始檔、完整匯出 JSON 或含這些資料的網站。公開分享前需先確認來源授權。

需要了解欄位與轉換方式時，可參考 [SportVU 原始欄位](../docs/sportvu-fields.md)
與 [Backend JSON 規格](../docs/data-contract.md)。
