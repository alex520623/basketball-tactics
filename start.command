#!/bin/bash
# COURTSIDE demo launcher for macOS. Run in Terminal:  bash start.command
set -u
cd "$(dirname "$0")"
PORT=8019
MODEL_DIGEST="500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41"

PY=""
for c in python3.12 /Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12 /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12; do
  if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "找不到 Python 3.12。請到 https://www.python.org/downloads/macos/ 安裝 Python 3.12 的 macOS installer，再執行一次。"
  exit 1
fi
if ! .venv/bin/python -c "import numpy, google.genai" >/dev/null 2>&1; then
  echo "第一次執行：建立 .venv 並安裝 numpy==2.3.4 與 google-genai==3.11.1（需要網路）…"
  [ -x .venv/bin/python ] || "$PY" -m venv .venv
  .venv/bin/python -m pip install --quiet "numpy==2.3.4" "google-genai==3.11.1" || {
    echo "安裝套件失敗；請確認有網路後再執行一次。"; exit 1; }
fi
PY=.venv/bin/python

if [ -d ollama-models ]; then
  mkdir -p "$HOME/.ollama/models"
  # -n keeps files the Mac already has.
  cp -Rn ollama-models/ "$HOME/.ollama/models/" 2>/dev/null
fi

if ! curl -s -m 2 http://127.0.0.1:11434/api/tags >/dev/null; then
  if [ -d /Applications/Ollama.app ]; then
    echo "啟動 Ollama…"
    open -a Ollama
    for i in $(seq 1 30); do curl -s -m 2 http://127.0.0.1:11434/api/tags >/dev/null && break; sleep 1; done
  fi
fi
TAGS="$(curl -s -m 3 http://127.0.0.1:11434/api/tags || true)"
if [ -z "$TAGS" ]; then
  echo "注意：Ollama 沒有在執行。片段、步驟和回合結果照常顯示，AI 教練會顯示未連線。"
elif ! printf '%s' "$TAGS" | grep -q "$MODEL_DIGEST"; then
  echo "注意：找不到與桌機相同的 qwen3:8b（$MODEL_DIGEST）。"
  echo "兩個快捷問題會改成現場推論，回答內容可能和排練時不同。"
fi

# The stored Gemini answers were made with this model; keep it unless .env names another.
grep -q '^GEMINI_MODEL=' .env 2>/dev/null || export GEMINI_MODEL="gemini-3.1-flash-lite"
if [ -f .env ] && grep -q '^GEMINI_API_KEY=..' .env; then
  echo "Gemini：已設定金鑰（.env）。需要網路；沒網路時請在 AI 教練切到「Ollama 本機」。"
else
  echo "注意：沒有設定 Gemini 金鑰。要用 Gemini，請把 env.example 複製成 .env 並填入 GEMINI_API_KEY；已存的回答仍會顯示。"
fi

mkdir -p outputs/annotations
cp outputs/annotations/demo-seed-all.json outputs/annotations/demo.json
echo "已重設展示標註。瀏覽器會開啟 http://localhost:$PORT ；結束時在這個視窗按 Control-C。"
(sleep 2; open "http://localhost:$PORT") &
PYTHONPATH=src exec "$PY" -m basketball_tactics.preview --data-dir outputs/demo-library --port "$PORT" \
  --annotations outputs/annotations/demo.json
