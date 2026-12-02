# 擴充具名配合候選 v2

本頁保存四場資料建立 v2 時的紀錄。後續固定規則新增十場掃描，已有 Floppy、Flex、Motion、
Triangle 等實際候選；最新啟動與完整數量見 [十場掃描紀錄](multi-game-pattern-scan.md)。

2026-11-29 依使用者要求擴充候選規則，停用 Elevator。這是原型辨識範圍擴充，
沒有訓練分類模型、呼叫 LLM 或取得戰術真值；不宣稱能可靠辨識完整進攻體系。
舊版 1.0.1 的程式入口與本機輸出保留，新版輸出版本為 2.0.0。

## 支援範圍與來源

| 類型 | 必要動作順序 | 判讀範圍 |
| --- | --- | --- |
| Horns／Floppy | 沿用舊版隊形及後續動作條件 | 起手式／繞出候選 |
| Flex | 底線橫切使用低位掩護 → 原掩護者使用另一名隊友的下掩護 → 向外接球 | screen-the-screener 動作鏈 |
| Chicago | 無球者從低位向外使用下掩護 → 與原持球者近距離交接 → 持續接球距離線索 | 下掩護接續手遞手候選 |
| Spain Pick-and-Roll | 持球者接近並離開掩護者 → 第三人接近順下者原防守參考 → 原掩護者順下 | 擋拆＋第二掩護＋順下候選 |
| Princeton | 外圍傳入高位 → 被防守的外圍隊友背切越過防守參考 → 近籃接球 | 高位策應背切片段 |
| Triangle | 強側側翼、底角、低位與弱側雙人成形 → 側翼傳底角 → 底角傳低位 | 強側三角傳導片段 |
| Motion | 外圍傳球後切入 → 第三人補位接第二傳 → 第二名傳球者再切入 | 連續傳切補位片段 |

Flex 定義參考 [FIBA 的橫向掩護接續 screen-the-screener 說明](https://www.fiba.basketball/en/news/bcl-22-23-news-tactics-board-aek-s-royal-execution)。
Princeton、Triangle、Motion 的範圍依 [FIBA WABC Level 3，第 2 章](https://assets.fiba.basketball/image/upload/documents-corporate-wabc-coaching-manual-level-3-eng.pdf)
及 [Level 2 的 motion 決策說明](https://assets.fiba.basketball/image/upload/documents-corporate-wabc-coaching-manual-level-2-eng.pdf)整理。
Chicago 的下掩護接續手遞手定義見 [Denver Nuggets 官方說明](https://www.nba.com/nuggets/news/julian-strawther-is-a-name-to-watch-there-are-a-lot-more-layers-to-my-game-2)，
Spain 的第二掩護與順下定義見 [FIBA Europe 術語第 42 頁](https://assets.fiba.basketball/image/upload/v1727441380/documents-corporate-regional-offices-europe-programs-fiba-europe-coaching-certificate-fiba-europe-basketball-terminology.pdf)。

上述來源描述籃球概念，沒有提供本專案採用的數值門檻。Princeton、Triangle、Motion
也可能與其他進攻共享動作；短片段只保留相容線索，不認定整隊進攻體系。
未以「Elevator 只有某一球隊使用」作為資料事實；此次停用是使用者指定的範圍。

## 實作與可重現性

- `extended_plays.py` 重用舊版連續區塊、來源影格與球距離工具。缺球、缺人、越界、換人、
  節次、break_before 及超過 120 ms 間隙會分段，不插值。左右籃框假設都檢查。
- 舊版函數增加可選 enabled_patterns，預設行為不變。v2 只啟用舊規則 Horns／Floppy，
  不執行 Elevator 搜尋；新結果與定義也不含 Elevator。
- 接球要求至少 200 ms 明確最近球距離線索；相同球員的重複線索可合併，但仍是推估球權。
  一般序列視窗上限 8 秒，近掩護距離 5.5 ft、局部速度上限 7 ft/s、防守參考接近 7 ft。
  完整區域、位移、先後條件與固定參數保存在程式及每份 JSON 的 method.config。
- 繞掩護要求接近、通過及離開，另檢查附近防守參考。Spain 的防守者僅為最近幾何參考，
  不代表已確認盯防；座標無法證實實際接觸、掩護角度與配合意圖。
- 每個候選仍保存五名進攻隊友、3–4 個來源階段、十名球員與球的來源快照、可重算距離／位移。
  所有量測引用必須在候選範圍內；前端保留 SHA-256、角色、影格及數值核對。
- 每片段最多 20 候選，新類型每類最多 4 個；來源重疊依同場、同類、五人角色及 7 秒時間鄰近去除。
  多種類可共存，候選數不等同事件頻率、戰術準確率或信心分數。

## 本機真實結果

新版集合為 `outputs/named-plays-expanded-20261129-v2`。掃描原有四場的 638 片段，
共 9 片段含 10 個候選：Horns 5、Chicago 5。Floppy、Flex、Spain、Princeton、Triangle、Motion 均為 0。
零命中保留無法判定，不視為沒有這些戰術或人工負例，也沒有降低門檻湊展示案例。

Chicago 候選在 LAL @ BOS 的 e154-s002、e178-s001、e204-s001、e396-s001、e476-s001。
例如 e154-s002 的 Kelly Olynyk／Avery Bradley／David Lee 形成交接、繞出與掩護的候選角色。
e178 同時有 Horns 與 Chicago，網頁依所選戰術切到對應候選，仍可自行切換。

原本 665 份 S1、動作量測、掩護及既有報告資源逐位元組核對未變。沒有改原始資料或舊集合，
也沒有把 synthetic 單元測試資料放入展示。

## 建立與啟動

輸出目錄必須不存在；以下命令是重現方法，已產生的目錄不可重跑覆寫。

```powershell
.\.venv\Scripts\python.exe -m scripts.build_named_play_collection --base-dir outputs/tactical-reviews-20261129 --output-dir outputs/named-plays-expanded-new-run --extended
.\.venv\Scripts\python.exe -m basketball_tactics.preview --data-dir outputs/named-plays-expanded-20261129-v2 --port 8011
```

開啟 `http://127.0.0.1:8011/`，左側「戰術名稱」選 Chicago。選單顯示候選數，
清單顯示符合的片段數；沒有結果時保留目前回放並提示。可點角色、階段、量測來源與時間軸核對。
舊集合仍可用原路徑另開服務；前端接受 1.0.1 與 2.0.0，S1 JSON 仍為 0.2.0。

## 驗證與已知限制

Python **190 passed**，JavaScript **37 passed**，pip check 與 git diff --check 通過。
新增 40 個 Python 測試，包含六種受控動作鏈、鏡射與球員順序、凍結站位、缺少關鍵動作、
資料中斷、停用 Elevator、忽略外部名稱與輸入不變性；這些是明確 synthetic unit fixtures，
不是實際戰術準確率。前端另驗證全部新實際結果與來源綁定，拒絕虛構角色、量測及重新啟用 Elevator。

瀏覽器實測五個 Chicago 候選、15 次階段跳轉及五次角色選取，皆與來源影格／球員一致；
同片段 e178 在 Horns 與 Chicago 篩選間會選取正確候選。零命中的 Flex 篩選保留目前回放並提示。
1366×768 的播放控制底緣為 723 px，390×844 無水平溢出，新增戰術選單可正常使用。
沒有瀏覽器錯誤。畫面與 QA 紀錄保存在新集合的 `chicago-qa-*.jpg`／JSON。

第一輪來源核對發現 Chicago 最近交接量測可能落在首次接球後 120 ms，超出原先候選末格。
已修正候選末格為包含 200 ms 持續接球確認，並加入量測邊界斷言；未改接近或位移門檻。
首輪輸出 `outputs/named-plays-expanded-20261129` 保留，未作為展示；請使用 `-v2`。
初次 HTTP 測試受沙箱 WinError 10013 限制，完整測試改在允許本機連線的環境執行並通過。

這次沒有新增 LLM 分析，也沒有 Commit 或 Push。真正的戰術語意、假陽性與教練建議效用仍未驗證。
