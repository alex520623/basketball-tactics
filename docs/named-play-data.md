# 整套進攻戰術標註取得查核

查核日期：2026-11-29。目標為 Horns、Floppy、Elevator 等具名進攻戰術的外部標註，
用於課程專案展示與驗證。這不是新增分類器、訓練實驗或自行建立真值標籤。

## 查核結論

尚未取得可用的「原始比賽／回合時間 → 戰術名稱」標註表。
論文有整套戰術分類，不代表目前公開程式庫包含這份分類標註。
此來源查核完成當時，網頁提供局部掩護候選及儲存的 LLM 解讀。
使用者後續取消同場標註前提，已另外完成 [具名戰術辨識原型](named-play-recognition.md)，
可顯示 Horns 等規則候選；本文件的外部標註取得結論仍維持尚未取得。

### HoopTransformer

- [作者程式庫](https://github.com/Mr81wx/HoopTransformer)，查核固定 commit：
  `74c8004171f1f61a9153982172dacfee1ec4e0bc`。
- 檢查完整、未截斷的檔案樹、README、資料載入程式、分支與 releases；
  查到一個 `main` 分支，沒有 release。另有模型產生的 embeddings；此次未下載其內容。
- 實際下載 [embedding_detail.csv](https://github.com/Mr81wx/HoopTransformer/blob/74c8004171f1f61a9153982172dacfee1ec4e0bc/embedding_detail.csv)，
  共 4,776,548 bytes、90,524 筆資料，只有 `Eventid` 一欄。
  每筆內容是類似 `data/Scene3/0021500001/0021500001_2_1610612765.pkl` 的路徑。
- CSV 沒有戰術名稱、節次、起訖時間等欄位；不能當成具名戰術標註。
  公開檔案樹未列出這些 `data/Scene3/` pickle 回合檔。
- CSV 涉及 619 個不同 game ID，全部在本機 631 場有追蹤資料的清單內。
  這只確認比賽 ID 重疊，並未完成回合或影格對齊。
  檔名中間的數字語意未確認，不能直接視為原始 SportVU 的 `eventId`。
- 下載檔通過 Git blob SHA-1 `19c80b3b5da80501a9e796d37b0b4f32445b576e`，
  SHA-256 `3cba9f17702fcde879985f8914aee2ef32a8339ef23e56855c35c1a74da190f2`。

### Hoop-MSSL

[論文](https://doi.org/10.1016/j.ish.2025.11.001)與其
[早期稿](https://openreview.net/pdf/9c3236322a7e08fb406c93f1e376c91c437b8bcf.pdf)
描述包含 Elevator、Floppy、Horns 的十四類進攻戰術評估。
本次尚未驗證到可下載的作者戰術標註表。

搜尋找到 [ytrqua3/Hoop-MSSL](https://github.com/ytrqua3/Hoop-MSSL)，
固定查核 commit `f33a4c0130c70fef9f12ef8c0af51d5c705c2021`。
它是閱讀論文後的重作專案，不能視為已驗證的作者官方資料發布。
README 明示因戰術標註困難，只訓練球員層級 decoder；檔案樹也沒有提供戰術標註表。

另讀取同一 HoopTransformer 作者的 HoopPad 程式庫 metadata 與資料載入程式，
看到座標回放與球員／隊伍角色處理；此次未下載或執行其 pickle，未由此取得具名戰術標註。

## 對齊與驗證仍需的檔案

需向來源取得以下內容，未取得前不將現有片段改標為某套戰術：

1. 每個樣本對應的戰術類別與類別定義，包含名稱重疊與未知情況的處理。
2. `sample_id`、`game_id`、`period`，以及起訖 game clock 或原始影格對照。
3. Scene3 回合切分、時間正規化與原始 SportVU 的對照說明；或可安全讀取的座標樣本。
4. 標註來源、核對方式、既有 train/test 分組（若有），以及課堂使用範圍。

收到後先抽查比賽、時間與球員座標，再建立只讀的外部標註層。
LLM 分析時先隱藏標準答案，固定輸入與判讀規則，最後才比較預測和標註。
不得以模型 embeddings、其他 LLM 的同意、教練戰術教材或自己產生的示意資料取代真實比賽標註。

## 本次保存與限制

- 機器可讀結果：[來源查核紀錄](../reports/named-play-source-audit-20261129.json)。
- 下載與讀取紀錄保存在本機 `.tools/named-play-audit-20261129/`，含固定版本索引與檔案樹。
- GitHub 連接器傳回 CSV metadata 但沒有內容，改以限定大小的公開固定版本下載並核對雜湊。
  沙箱 DNS 失敗後，受控的本機下載成功，未盲目重試。
- OpenReview 完整 PDF 遇到瀏覽器驗證，ScienceDirect 遇到 HTTP 403。
  此為本次存取限制，不能據此宣稱其他地方一定沒有標註。
- 沒有下載模型、大型 embeddings 或額外完整比賽，也未執行來源程式、訓練、修改舊資料、寄信或提交版本。
- 本次完成來源與索引一致性檢查，沒有新增戰術語意準確率結果。

## 向作者索取資料的信件草稿

以下為未寄出的草稿，可透過作者論文列出的聯絡方式使用：

Subject: Request for named offensive set-play annotations for a course project

Dear authors,

We are developing a course project on basketball tracking visualization and evidence-grounded tactical explanations.
We are interested in the named offensive set-play annotations used in Hoop-MSSL / HoopTransformer,
including plays such as Horns, Floppy and Elevator.

We already have the public 2015–2016 SportVU tracking files and have inspected HoopTransformer's
public possession index. To avoid downloading the raw tracking again, could you share the annotation
table, class definitions, and a mapping from labeled samples to game IDs, periods and start/end game clocks
or original tracking frames? A small labeled subset would also be useful for our final project.

Please also let us know the permitted academic use, required citation, annotation protocol, and any existing
evaluation split. We will distinguish source annotations from our system predictions and respect the usage terms.

Thank you for your consideration.
