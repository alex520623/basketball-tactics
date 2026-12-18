# COURTSIDE 展示包（macOS）

## 在家先做一次（需要網路）

1. 安裝 Python 3.12：https://www.python.org/downloads/macos/ ，選 3.12 的 macOS 64-bit universal2 installer。
2. 安裝 Ollama：https://ollama.com/download/mac ，打開一次讓它在選單列執行。
3. 模型：
   - 這個資料夾有 `ollama-models/` 時，啟動腳本會自動複製，不用下載。
   - 沒有時，在「終端機」執行 `ollama pull qwen3:8b`（約 5.2 GB）。版本與桌機不同時，啟動時會提示。
4. Gemini（雲端 AI，選用）：在「終端機」進入這個資料夾，執行 `cp env.example .env`，用「文字編輯」打開 `.env`，在 `GEMINI_API_KEY=` 後面貼上金鑰後存檔。
   - 免費金鑰：https://aistudio.google.com/apikey ，不要啟用帳單。
   - `.env` 只放在這台 Mac，不要傳給別人或放進雲端資料夾。
   - 沒設定時，已存的回答照常顯示，新問題請在 AI 教練切到「Ollama 本機」。
5. 打開「終端機」，輸入 `bash `（後面有空格），把這個資料夾裡的 `start.command` 拖進視窗，按 Return。第一次會在資料夾裡建立 `.venv` 並下載 numpy 與 google-genai（約 40 MB）。
6. 另開一個終端機視窗，在這個資料夾執行 `PYTHONPATH=src .venv/bin/python check_demo_cache.py`，應顯示「快取命中 40 筆，缺少 0 筆」。這個檢查不會啟動模型推論。
7. 瀏覽器開啟 COURTSIDE 後，依 `demo-script.md` 的流程把第 1–9 步走一次。

## 會場

Ollama 與已存的回答不需要網路（套件和模型都已在家裝好）；Gemini 回答新問題需要網路，每題約 5 秒。照第 5 步啟動即可；每次啟動都會把展示標註重設成初始狀態。

## 限制

- 模型 qwen3:8b 加上 16384 的 context 約需 8 GB 記憶體，建議 Mac 有 16 GB 以上統一記憶體。
- 自訂問題在 Mac 上現場推論，速度依晶片而定，請在家先測一題的時間。
- Gemini 的每日上限 40 次是這台 Mac 自己的計數；Google 的免費額度與桌機共用同一把金鑰的額度。
- 展示包只含展示第 10 步那段已轉好的影片（觀測修正版）；上傳新影片需要的影片分析工具（nbacv）不在展示包內。
