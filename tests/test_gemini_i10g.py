"""Offline fixtures only. All network operations are replaced with fake transports."""
from copy import deepcopy
import json
from urllib import error

import pytest

from basketball_tactics.llm import (
    DEFAULT_MODEL, GeminiConfig, ReviewError, ReviewService, gemini_payload,
    gemini_request, parse_gemini_review, remote_packet, response_metadata,
)


def packet():
    return {"clip_id": "private-game-12", "source": {"input_clip_sha256": "private-hash"},
            "actions": [{"evidence_id": "private-game-12-p321-0-1",
                         "player_id": "321", "player_name": "PRIVATE NAME",
                         "endpoint_observations": [{"nearest_teammate_id": "456",
                                                    "nearest_opponent_id": "789",
                                                    "source_timestamp_ms": 12345,
                                                    "t_ms": 40}]}],
            "research_event_timeline": [{"field": "ball_handler_id", "value": "321"}]}


def review(p):
    return {"clip_id": p["clip_id"], "summary": "測試回應",
            "observations": [{"text": "測試回應", "evidence_ids": [p["actions"][0]["evidence_id"]]}],
            "interpretations": [], "conditional_suggestions": [], "limitations": ["測試資料"]}


def response(p):
    return {"responseId": "fixture", "candidates": [{"finishReason": "STOP",
             "content": {"parts": [{"thought": True, "text": "ignored"},
                                    {"text": json.dumps(review(p))}]}}],
            "usageMetadata": {"promptTokenCount": 90, "candidatesTokenCount": 100,
                              "thoughtsTokenCount": 30, "totalTokenCount": 220}}


def test_minimization_and_reverse_mapping():
    local = packet()
    original = deepcopy(local)
    remote, refs = remote_packet(local)
    serialized = json.dumps(remote)
    for identifier in ("private-game", "private-hash", "PRIVATE NAME", "321", "456", "789", "12345"):
        assert identifier not in serialized
    assert local == original
    assert remote["research_event_timeline"][0]["value"] == remote["actions"][0]["player_id"]
    assert parse_gemini_review(response(remote), remote, refs, local) == review(local)
    payload = gemini_payload(remote, "test")
    assert payload["generationConfig"]["responseMimeType"] == "application/json"
    assert payload["generationConfig"]["maxOutputTokens"] == 16384
    assert payload["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "LOW", "includeThoughts": False}
    assert payload["generationConfig"]["responseJsonSchema"]["properties"]["clip_id"]["enum"] == ["clip-local"]
    assert "private-game" not in json.dumps(payload)
    assert "api_key" not in json.dumps(payload)
    assert response_metadata(response(remote))["usage"]["total_tokens"] == 220


def test_no_provider_fallback_and_explicit_config_reload(monkeypatch, tmp_path):
    for name in ("GEMINI_API_KEY", "GEMINI_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "obsolete-key")
    path = tmp_path / ".env"
    path.write_text("OPENAI_API_KEY=obsolete-file-key\n", encoding="utf-8")
    assert GeminiConfig.load(path).api_key == ""
    assert GeminiConfig.load(path).model == DEFAULT_MODEL
    path.write_text("GEMINI_API_KEY=mock-one\n", encoding="utf-8")
    assert GeminiConfig.load(path).api_key == "mock-one"
    path.write_text("GEMINI_API_KEY=mock-two\n", encoding="utf-8")
    assert GeminiConfig.load(path).api_key == "mock-two"
    monkeypatch.setenv("GEMINI_API_KEY", "mock-env")
    assert GeminiConfig.load(path).api_key == "mock-env"
    assert "mock-env" not in repr(GeminiConfig.load(path))


def test_http_429_is_redacted_and_not_retried(monkeypatch):
    calls = []
    class Fake:
        def open(self, req, timeout):
            calls.append(req)
            assert req.full_url.endswith("/" + DEFAULT_MODEL + ":generateContent")
            assert req.get_header("X-goog-api-key") == "fixture-secret"
            assert "fixture-secret" not in req.full_url
            raise error.HTTPError(req.full_url, 429, "fixture-secret", {}, None)
    monkeypatch.setattr("basketball_tactics.llm.request.build_opener", lambda *args: Fake())
    with pytest.raises(ReviewError) as e:
        gemini_request({}, GeminiConfig("fixture-secret"))
    assert e.value.code == "quota_exhausted" and e.value.status == 429 and len(calls) == 1
    assert "fixture-secret" not in str(e.value)


@pytest.mark.parametrize("fault", ["blocked", "truncated", "wrong_ref", "malformed", "tool_call"])
def test_invalid_provider_response_is_never_displayed(fault):
    local = packet()
    remote, refs = remote_packet(local)
    r = response(remote)
    parts = r["candidates"][0]["content"]["parts"]
    if fault == "blocked":
        r["promptFeedback"] = {"blockReason": "SAFETY"}
    elif fault == "truncated":
        r["candidates"][0]["finishReason"] = "MAX_TOKENS"
    elif fault == "wrong_ref":
        v = review(remote)
        v["observations"][0]["evidence_ids"] = ["invented"]
        parts[1]["text"] = json.dumps(v)
    elif fault == "malformed":
        parts[1]["text"] = "not JSON"
    else:
        parts.append({"functionCall": {"name": "unrequested"}})
    with pytest.raises(ReviewError):
        parse_gemini_review(r, remote, refs, local)


def test_s2_service_works_without_local_sportvu_data(monkeypatch, tmp_path):
    calls = []
    local = packet()
    def fake(payload, config):
        calls.append(payload)
        return response(json.loads(payload["contents"][0]["parts"][0]["text"]))
    service = ReviewService(tmp_path, {"clips": []}, transport=fake,
                            config_loader=lambda: GeminiConfig("mock-key"))
    monkeypatch.setattr(service, "packet", lambda _: (local, "a" * 64))
    first = service.analyze(local["clip_id"])
    assert first["review"] == review(local) and first["provider"] == "gemini"
    assert first["input_evidence_sha256"] == "a" * 64
    assert first["validation"]["semantic_accuracy_verified"] is False
    assert service.analyze(local["clip_id"])["cached"] and len(calls) == 1


def test_custom_model_does_not_get_unsupported_thinking_config():
    remote, _ = remote_packet(packet())
    payload = gemini_payload(remote, "test", model="gemini-test-model")
    assert payload["generationConfig"]["maxOutputTokens"] == 6000
    assert "thinkingConfig" not in payload["generationConfig"]


@pytest.mark.parametrize("finish,expected", [
    ("MAX_TOKENS", "MAX_TOKENS"), ("SAFETY", "SAFETY"),
    ("fixture-secret", "UNKNOWN"), (None, "MISSING"),
])
def test_failed_generation_reports_only_safe_metadata(finish, expected):
    local = packet()
    remote, refs = remote_packet(local)
    r = response(remote)
    r["candidates"][0]["finishReason"] = finish
    r["candidates"][0]["finishMessage"] = "fixture-secret"
    r["candidates"][0]["content"]["parts"][1]["text"] = "fixture-private-output"
    r["responseId"] = "fixture-private-id"
    r["usageMetadata"]["totalTokenCount"] = "fixture-secret"
    with pytest.raises(ReviewError) as e:
        parse_gemini_review(r, remote, refs, local)
    message = str(e.value)
    assert f"finishReason={expected}" in message
    assert "thought_tokens=30" in message and "output_tokens=100" in message
    assert "fixture-secret" not in message and "fixture-private" not in message
    assert e.value.code == "upstream_incomplete"


def test_block_reason_allowlist_and_missing_candidates():
    local = packet()
    remote, refs = remote_packet(local)
    with pytest.raises(ReviewError) as e:
        parse_gemini_review({"promptFeedback": {"blockReason": "SAFETY"},
                             "usageMetadata": {"promptTokenCount": 90}}, remote, refs, local)
    assert e.value.code == "model_refused"
    assert "blockReason=SAFETY" in str(e.value) and "input_tokens=90" in str(e.value)


def test_failure_not_cached_and_explicit_retry_only(monkeypatch, tmp_path):
    local = packet()
    calls = []
    def fake(payload, config):
        calls.append(payload)
        r = response(json.loads(payload["contents"][0]["parts"][0]["text"]))
        r["candidates"][0]["finishReason"] = "MAX_TOKENS"
        return r
    service = ReviewService(tmp_path, {"clips": []}, transport=fake,
                            config_loader=lambda: GeminiConfig("mock-key"))
    monkeypatch.setattr(service, "packet", lambda _: (local, "a" * 64))
    with pytest.raises(ReviewError, match="MAX_TOKENS"):
        service.analyze(local["clip_id"])
    assert len(calls) == 1 and not service.cache
