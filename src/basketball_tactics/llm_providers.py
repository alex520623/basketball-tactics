"""Replaceable model providers: Gemini Developer API (default) and local Ollama.

Each provider takes a system prompt, a JSON payload and a JSON schema and returns the
model's JSON text. Errors become ReviewError with fixed messages: the API key, raw
upstream bodies and SDK messages never reach the browser, the cache or a log.
No provider retries, falls back to another model or switches to a paid model.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import threading

from basketball_tactics.llm import ReviewError

DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_DAILY_LIMIT = 40
DEFAULT_MAX_OUTPUT_TOKENS = 4096
PROVIDERS = ("gemini", "ollama")
_ENV_NAMES = {"LLM_PROVIDER", "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_DAILY_LIMIT", "GEMINI_MAX_OUTPUT_TOKENS", "GEMINI_THINKING_LEVEL", "GEMINI_TIMEOUT_S"}
_PLACEHOLDER_KEYS = {"", "your_api_key_here", "YOUR_API_KEY", "your-gemini-api-key"}
CLOUD_NOTICE = "Gemini 是雲端分析：送出問題時，程式整理的戰術事實（球員姓名、步驟、距離與秒數）會傳到 Google；免費方案的內容可能被 Google 用來改善產品。不傳影片、追蹤座標、球員 ID 或整份 SportVU 檔。"


def env_values(path):
    """Read only the LLM settings from a local .env file (never the OpenAI key)."""
    values = {}
    if path is None or not Path(path).is_file():
        return values
    path = Path(path)
    if path.stat().st_size > 8192:
        raise ReviewError("config_invalid", "本機設定檔過大。", 503)
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, separator, value = line.partition("=")
        name = name.strip()
        if separator and name in _ENV_NAMES:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[name] = value
    return values


def _int(value, default, low, high, name):
    if value in (None, ""):
        return default
    if not re.fullmatch(r"[0-9]{1,6}", str(value)) or not low <= int(value) <= high:
        raise ReviewError("config_invalid", f"{name} 需為 {low}–{high} 的整數。", 503)
    return int(value)


@dataclass(frozen=True)
class GeminiConfig:
    api_key: str = field(default="", repr=False)
    model: str = DEFAULT_GEMINI_MODEL
    default_provider: str = "gemini"
    daily_limit: int = DEFAULT_DAILY_LIMIT
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS
    thinking_level: str = "low"
    timeout_s: int = 120

    @classmethod
    def load(cls, env_file=None, environ=None):
        environ = os.environ if environ is None else environ
        local = env_values(env_file)
        get = lambda name, default="": str(environ.get(name, local.get(name, default))).strip()
        key = get("GEMINI_API_KEY")
        model = get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
        provider = (get("LLM_PROVIDER") or "gemini").lower()
        thinking = get("GEMINI_THINKING_LEVEL", "low").lower()
        if not re.fullmatch(r"gemini-[a-z0-9][a-z0-9.\-]{0,80}", model):
            raise ReviewError("config_invalid", "GEMINI_MODEL 格式不合法，請填 Gemini 模型代碼。", 503)
        if re.search(r"(?:^|-)pro(?:-|$)|ultra", model):
            # Pro and Ultra models have no free tier; never call one from this app.
            raise ReviewError("config_invalid", "GEMINI_MODEL 只接受有免費額度的 Flash／Flash-Lite 模型。", 503)
        if provider not in PROVIDERS:
            raise ReviewError("config_invalid", "LLM_PROVIDER 只能是 gemini 或 ollama。", 503)
        if thinking not in {"", "none", "minimal", "low", "medium", "high"}:
            raise ReviewError("config_invalid", "GEMINI_THINKING_LEVEL 只能是 none、minimal、low、medium 或 high。", 503)
        if any(c in key for c in "\r\n \t") or len(key) > 200:
            raise ReviewError("config_invalid", "GEMINI_API_KEY 格式不合法。", 503)
        if key in _PLACEHOLDER_KEYS:
            key = ""
        return cls(key, model, provider,
                   _int(get("GEMINI_DAILY_LIMIT"), DEFAULT_DAILY_LIMIT, 0, 10000, "GEMINI_DAILY_LIMIT"),
                   _int(get("GEMINI_MAX_OUTPUT_TOKENS"), DEFAULT_MAX_OUTPUT_TOKENS, 256, 8192, "GEMINI_MAX_OUTPUT_TOKENS"),
                   "" if thinking == "none" else thinking,
                   _int(get("GEMINI_TIMEOUT_S"), 120, 10, 300, "GEMINI_TIMEOUT_S"))


def pacific_today(now=None):
    """Gemini free-tier daily quotas reset at midnight Pacific time."""
    now = now or datetime.now(timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        return now.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()
    except Exception:  # Missing tz database: Pacific standard time is close enough for a local cap.
        return (now - timedelta(hours=8)).date().isoformat()


class DailyQuota:
    """Local request counter. It is this app's own cap, not Google's remaining quota."""

    def __init__(self, path, clock=pacific_today):
        self.path, self.clock, self.lock = Path(path), clock, threading.Lock()

    def _read(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) and all(isinstance(v, int) for v in data.values()) else {}
        except (OSError, ValueError):
            return {}

    def used(self):
        with self.lock:
            return self._read().get(self.clock(), 0)

    def reserve(self, limit):
        """Count one request before it is sent: a failed call may still use Google's quota."""
        with self.lock:
            data, today = self._read(), self.clock()
            if data.get(today, 0) >= limit:
                raise ReviewError("daily_limit", f"已達本機設定的每日 Gemini 請求上限（{limit} 次，太平洋時間午夜重置）。可改用本機 Ollama，或調整 GEMINI_DAILY_LIMIT。", 429)
            data = {today: data.get(today, 0) + 1}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(data), encoding="utf-8")
            temporary.replace(self.path)
            return data[today]


GEMINI_MESSAGES = {
    400: ("gemini_rejected", "Gemini 拒絕這次請求（格式或模型設定不符）；未自動重試。"),
    401: ("gemini_auth", "Gemini API Key 無效或已失效；請在本機 .env 重新設定，勿貼到對話或前端。"),
    403: ("gemini_forbidden", "這把 Gemini API Key 沒有使用此模型的權限，或 API 未啟用。"),
    404: ("gemini_model_missing", "找不到設定的 Gemini 模型，請核對 GEMINI_MODEL。"),
    429: ("gemini_rate_limited", "Gemini 免費額度或速率限制已達上限，稍後再試，或改用本機 Ollama。不會自動重試。"),
    500: ("gemini_unavailable", "Gemini 服務暫時發生錯誤；未自動重試。"),
    503: ("gemini_unavailable", "Gemini 服務暫時過載或無法使用；未自動重試，可稍後再試或改用本機 Ollama。"),
    504: ("gemini_timeout", "Gemini 回應逾時；未自動重試。"),
}


def gemini_error(status):
    code, message = GEMINI_MESSAGES.get(status, ("gemini_error", "Gemini 請求失敗；未自動重試。"))
    # 429 and 503 keep their meaning for the browser, which offers the switch to Ollama.
    return ReviewError(code, message, status if status in (401, 403, 429, 503) else 502)


# Gemini rejected the length/count limits with 400 "too many states for serving" (2026-12-17).
# The server-side validators (validate_review, coach_answer) still enforce every dropped limit.
GEMINI_DROPPED_KEYWORDS = frozenset({"uniqueItems", "minLength", "maxLength", "minItems", "maxItems"})


def gemini_schema(schema):
    """Drop JSON Schema keywords Gemini's response schema rejects; the server validates them."""
    if isinstance(schema, dict):
        return {k: gemini_schema(v) for k, v in schema.items() if k not in GEMINI_DROPPED_KEYWORDS}
    if isinstance(schema, list):
        return [gemini_schema(v) for v in schema]
    return schema


class GeminiProvider:
    name = "gemini"

    def __init__(self, config, *, client_factory=None, timeout_s=None):
        self.config, self.timeout_s = config, timeout_s or config.timeout_s
        self.client_factory = client_factory or self._sdk_client
        self._client = None

    @property
    def model(self):
        return self.config.model

    @property
    def configured(self):
        return bool(self.config.api_key)

    def _sdk_client(self):
        from google import genai
        from google.genai import types
        return genai.Client(api_key=self.config.api_key, http_options=types.HttpOptions(
            timeout=self.timeout_s * 1000, retry_options=types.HttpRetryOptions(attempts=1)))

    def generate(self, system_prompt, payload, schema, *, max_output_tokens=None):
        if not self.configured:
            raise ReviewError("gemini_not_configured", "尚未設定 GEMINI_API_KEY；沒有呼叫 Gemini。請在本機 .env 設定，或改用本機 Ollama。", 503)
        from google.genai import errors, types
        limit = min(max_output_tokens or self.config.max_output_tokens, self.config.max_output_tokens)
        options = {"system_instruction": system_prompt, "temperature": 0.2, "max_output_tokens": limit,
                   "response_mime_type": "application/json", "response_json_schema": gemini_schema(schema), "candidate_count": 1}
        if self.config.thinking_level:
            options["thinking_config"] = types.ThinkingConfig(thinking_level=self.config.thinking_level.upper())
        try:
            if self._client is None:
                self._client = self.client_factory()
            response = self._client.models.generate_content(
                model=self.config.model, contents=json.dumps(payload, ensure_ascii=False), config=types.GenerateContentConfig(**options))
        except errors.APIError as exc:
            raise gemini_error(getattr(exc, "code", 0) or 0) from None
        except ReviewError:
            raise
        except Exception as exc:  # httpx timeouts and connection errors; the SDK message is not shown.
            name = type(exc).__name__.lower()
            if "timeout" in name:
                raise ReviewError("gemini_timeout", "Gemini 回應逾時；未自動重試。", 504) from None
            raise ReviewError("gemini_connection", "無法連線到 Gemini；請檢查網路。未自動重試。", 503) from None
        return self._text(response)

    def _text(self, response):
        candidates = getattr(response, "candidates", None) or []
        finish = str(getattr(candidates[0], "finish_reason", "") or "") if candidates else ""
        if "MAX_TOKENS" in finish:
            raise ReviewError("gemini_truncated", "Gemini 回答超過輸出上限而被截斷；未顯示不完整的回答。")
        if finish and not finish.endswith("STOP"):
            raise ReviewError("gemini_blocked", "Gemini 沒有完成這次回答（可能被安全設定攔下）。")
        text = getattr(response, "text", None)
        if not isinstance(text, str) or not text.strip():
            raise ReviewError("gemini_empty", "Gemini 沒有回傳可讀取的內容。")
        usage = getattr(response, "usage_metadata", None)
        counts = {k: v for k, v in (("prompt_tokens", getattr(usage, "prompt_token_count", None)),
                                    ("output_tokens", getattr(usage, "candidates_token_count", None)),
                                    ("thinking_tokens", getattr(usage, "thoughts_token_count", None))) if isinstance(v, int)}
        version = getattr(response, "model_version", None)
        return {"text": text, "usage": counts, "model_version": version if isinstance(version, str) and len(version) < 120 else None}


class OllamaProvider:
    """Local qwen3:8b through the fixed loopback transport of local_llm."""
    name = "ollama"

    def __init__(self, transport, model, digest_reader):
        self.transport, self.model, self.digest_reader = transport, model, digest_reader

    def generate(self, system_prompt, payload, schema, *, max_output_tokens=1536):
        digest = self.digest_reader()
        response = self.transport("/api/chat", {"model": self.model, "stream": False, "think": False, "keep_alive": "10m",
            "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
            "format": schema, "options": {"temperature": 0, "num_ctx": 8192, "num_predict": max_output_tokens}})
        if not isinstance(response, dict) or response.get("done") is not True or response.get("done_reason") == "length" or response.get("model") != self.model:
            raise ReviewError("local_incomplete", "模型輸出未完成或模型不符；未顯示截斷的回答。")
        try:
            text = response["message"]["content"]
        except (KeyError, TypeError):
            raise ReviewError("review_invalid", "本機模型沒有回傳可讀取的內容。") from None
        return {"text": text, "usage": {k: response[k] for k in ("prompt_eval_count", "eval_count") if isinstance(response.get(k), int)},
                "model_version": digest}
