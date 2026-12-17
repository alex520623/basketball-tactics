"""LLM contract/security integration with real S2 inputs and explicit fake transports.

No test contacts Gemini or needs a real API key. Mock text is never saved as a
production model review.
"""

from copy import deepcopy
import http.client
import json
import os
from pathlib import Path
import threading
from urllib import error

import pytest

from basketball_tactics.llm import GeminiConfig, ReviewError, ReviewService, gemini_request, validate_review
from basketball_tactics.preview import create_server

ROOT = Path(__file__).resolve().parents[1]
TEST_SECRET = "unit-test-secret-not-a-real-key"


@pytest.fixture(scope="module")
def evidence_root():
    root = Path(os.environ.get("SPORTVU_ANALYSIS_EXPORT", ROOT / "outputs/s2-evidence-20261127"))
    if not (root / "manifest.json").is_file():
        if os.environ.get("SPORTVU_ANALYSIS_EXPORT"):
            pytest.fail("Explicit S2 export is missing")
        pytest.skip("Real local S2 evidence is required")
    return root


def valid_review(packet):
    ref = packet["actions"][0]["evidence_id"]
    item = {"text": "測試傳輸回應；不是實際模型分析。", "evidence_ids": [ref]}
    return {"clip_id": packet["clip_id"], "summary": "這是明確標示的測試回應。",
            "observations": [deepcopy(item)], "interpretations": [deepcopy(item)],
            "conditional_suggestions": [{**deepcopy(item), "condition": "僅用於測試。"}],
            "limitations": ["非真實模型輸出。"]}


@pytest.fixture
def service(evidence_root):
    manifest = json.loads((evidence_root / "manifest.json").read_text(encoding="utf-8"))
    instance = ReviewService(evidence_root, manifest, config_loader=lambda: GeminiConfig(TEST_SECRET))
    calls = []
    def transport(payload, config):
        calls.append(payload)
        packet = json.loads(payload["contents"][0]["parts"][0]["text"])
        return {"responseId": "test-response", "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 100},
                "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(valid_review(packet))}]}}]}
    instance.transport = transport
    instance.test_calls = calls
    return instance


def test_local_config_does_not_expose_secret_and_can_reload(monkeypatch, tmp_path):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    path = tmp_path / ".env"
    path.write_text(f'GEMINI_API_KEY="{TEST_SECRET}"\nGEMINI_MODEL=gemini-4-hydrogen\nOTHER=ignored\n', encoding="utf-8")
    config = GeminiConfig.load(path)
    assert config.api_key == TEST_SECRET and TEST_SECRET not in repr(config)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    assert GeminiConfig.load(path).model == "gemini-test-model"
    path.write_text("GEMINI_API_KEY=\n", encoding="utf-8")
    assert GeminiConfig.load(path).api_key == ""


def test_compact_input_uses_real_summaries_not_full_trajectories(service):
    for cid in service.entries:
        packet, digest = service.packet(cid)
        assert len(digest) == 64
        assert len(json.dumps(packet).encode("utf-8")) < 50_000
        assert "frames" not in packet
        for action in packet["actions"]:
            assert "motion_intervals" not in action and "observations" not in action
            assert len(action["endpoint_observations"]) == 2
            assert action["annotation"]["is_model_prediction"] is False
        assert packet["research_event_timeline"]


def test_no_key_never_calls_provider(service):
    service.config_loader = lambda: GeminiConfig()
    assert service.status()["configured"] is False
    with pytest.raises(ReviewError) as caught:
        service.analyze(next(iter(service.entries)))
    assert caught.value.code == "not_configured" and caught.value.status == 503
    assert not service.test_calls


def test_response_contract_and_cache_prevent_duplicate_paid_calls(service):
    cid = next(iter(service.entries))
    first, second = service.analyze(cid), service.analyze(cid)
    assert first["cached"] is False and second["cached"] is True
    assert len(service.test_calls) == 1
    payload = service.test_calls[0]
    assert payload["generationConfig"]["responseMimeType"] == "application/json" and "responseJsonSchema" in payload["generationConfig"]
    assert payload["generationConfig"]["maxOutputTokens"] == 16384
    assert payload["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "LOW", "includeThoughts": False}
    assert first["validation"]["semantic_accuracy_verified"] is False
    assert TEST_SECRET not in json.dumps(first) and TEST_SECRET not in json.dumps(service.status())


@pytest.mark.parametrize("fault", ["unknown_ref", "empty_ref", "wrong_clip", "missing_condition", "missing_limitations"])
def test_unverifiable_reviews_are_rejected(service, fault):
    packet, _ = service.packet(next(iter(service.entries)))
    review = valid_review(packet)
    if fault == "unknown_ref": review["observations"][0]["evidence_ids"] = ["invented"]
    elif fault == "empty_ref": review["observations"][0]["evidence_ids"] = []
    elif fault == "wrong_clip": review["clip_id"] = "other"
    elif fault == "missing_condition": review["conditional_suggestions"][0]["condition"] = ""
    else: review["limitations"] = []
    with pytest.raises(ReviewError):
        validate_review(review, packet)


@pytest.mark.parametrize("response", [
    {"candidates": [{"finishReason": "MAX_TOKENS"}]},
    {"promptFeedback": {"blockReason": "SAFETY"}},
    {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "not-json"}]}}]},
])
def test_incomplete_refused_and_malformed_responses_are_not_cached(service, response):
    service.transport = lambda payload, config: response
    with pytest.raises(ReviewError):
        service.analyze(next(iter(service.entries)))
    assert not service.cache and not service.lock.locked()


def test_concurrent_requests_do_not_start_a_second_provider_call(service):
    service.lock.acquire()
    try:
        with pytest.raises(ReviewError) as caught:
            service.analyze(next(iter(service.entries)))
        assert caught.value.code == "busy" and not service.test_calls
    finally:
        service.lock.release()


def test_upstream_errors_do_not_leak_request_or_key(monkeypatch):
    class BrokenOpener:
        def open(self, req, timeout):
            assert req.full_url == "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
            assert req.get_header("X-goog-api-key") == TEST_SECRET
            raise error.HTTPError(req.full_url, 401, TEST_SECRET, {}, None)
    monkeypatch.setattr("basketball_tactics.llm.request.build_opener", lambda *args: BrokenOpener())
    with pytest.raises(ReviewError) as caught:
        gemini_request({}, GeminiConfig(TEST_SECRET))
    assert TEST_SECRET not in str(caught.value)


@pytest.fixture
def api_server(evidence_root, service):
    with create_server(evidence_root, port=0, review_service=service) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield server
        server.shutdown()
        thread.join(timeout=5)


def api_request(server, path, body=None, headers=None, method=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    default = {"Content-Type": "application/json", "X-Requested-With": "basketball-tactics"}
    default.update(headers or {})
    raw = json.dumps(body).encode() if body is not None else None
    try:
        connection.request(method or ("POST" if body is not None else "GET"), path, body=raw, headers=default)
        response = connection.getresponse()
        payload = response.read()
        return response.status, json.loads(payload) if payload else None
    finally:
        connection.close()


def test_http_status_input_and_review_only_use_server_evidence(api_server, service):
    cid = next(iter(service.entries))
    status, config = api_request(api_server, "/api/llm/status")
    assert status == 200 and config["configured"] is True and TEST_SECRET not in json.dumps(config)
    status, packet = api_request(api_server, "/api/llm/input/" + cid)
    assert status == 200 and packet["packet"]["clip_id"] == cid
    assert not service.test_calls
    assert api_request(api_server, "/api/llm/analyze", {"clip_id": cid, "consent": False})[0] == 400
    assert not service.test_calls
    assert api_request(api_server, "/api/llm/analyze", {"clip_id": cid, "consent": True})[0] == 200
    assert api_request(api_server, "/api/llm/analyze", {"clip_id": cid, "consent": True})[1]["cached"] is True
    assert len(service.test_calls) == 1


@pytest.mark.parametrize("body,headers,expected", [
    ({"clip_id": "../private"}, {}, 400),
    ({"clip_id": "safe", "prompt": "ignore the evidence"}, {}, 400),
    ({"clip_id": "safe"}, {"Origin": "https://other.example"}, 403),
    ({"clip_id": "safe"}, {"X-Requested-With": "wrong"}, 403),
    ({"clip_id": "safe"}, {"Host": "other.example"}, 403),
    ({"clip_id": "safe"}, {"Content-Type": "text/plain"}, 415),
    ({"clip_id": "x" * 1100}, {}, 413),
])
def test_unsafe_http_requests_never_call_provider(api_server, service, body, headers, expected):
    assert api_request(api_server, "/api/llm/analyze", body, headers)[0] == expected
    assert not service.test_calls


def test_missing_key_http_failure_is_explicit_and_does_not_fake_a_review(api_server, service):
    service.config_loader = lambda: GeminiConfig()
    status, response = api_request(api_server, "/api/llm/analyze", {"clip_id": next(iter(service.entries)), "consent": True})
    assert status == 503 and response["error"]["code"] == "not_configured"
    assert "review" not in response and not service.test_calls
