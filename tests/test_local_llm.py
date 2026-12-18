"""Local model boundary, real-source binding and cache checks; no model calls."""
from copy import deepcopy
import http.client
import json
from pathlib import Path
import shutil
import threading

import pytest

from basketball_tactics.llm import ReviewError
from basketball_tactics.local_llm import LocalReviewService, MODEL, build_request, candidate_review, canonical, model_input, model_review
from basketball_tactics.preview import create_server
from basketball_tactics.s3_facts import candidate_facts, check_narrative

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "outputs/named-llm-reviews-20261130"
CID = "0021500355-e24-s002"
CANDIDATE = CID + "-play-001"


@pytest.fixture
def local(tmp_path):
    if not (BASE / "manifest.json").exists():
        pytest.skip("Real local evidence unavailable")
    manifest = json.loads((BASE / "manifest.json").read_text(encoding="utf-8"))
    calls = []
    def transport(path, payload=None):
        if path == "/api/tags":
            return {"models": [{"name": MODEL, "digest": "a" * 64}]}
        assert path == "/api/chat" and payload["model"] == MODEL
        calls.append(deepcopy(payload))
        request = json.loads(payload["messages"][1]["content"])
        review = {"assessment": "partially_supports", "summary": "格式測試，非真實分析成果。",
            "observations": [{"text": "格式測試：引用來源。", "evidence_ids": [request["facts"]["steps"][0]["evidence_id"]]}],
            "interpretations": [], "defensive_response": [], "conditional_suggestions": [], "limitations": ["僅供測試，不展示給使用者。"]}
        return {"model": MODEL, "done": True, "done_reason": "stop", "message": {"content": json.dumps(review)}, "eval_count": 100}
    service = LocalReviewService(BASE, manifest, transport=transport, cache_dir=tmp_path / "cache")
    service.test_calls = calls
    service.test_manifest = manifest
    return service


def args(service, question=""):
    request = service.request(CID, CANDIDATE, question)
    return {"clip_id": CID, "candidate_id": CANDIDATE, "question": question, "request_id": request["request_id"]}


def test_manual_binding_preserves_source_but_model_only_receives_facts(local):
    entry = local.entries[CID]
    packet = json.loads((BASE / entry["named_packet_path"]).read_text(encoding="utf-8"))["packets"][0]
    before = deepcopy(packet)
    request = build_request(packet, "  弱側提前接應？  ")
    assert request == local.request(CID, CANDIDATE, "弱側提前接應？")
    assert packet == before and not local.test_calls
    assert request["evidence"]["frames"][0]["xy"] == packet["trajectory"][0]["xy"]
    for field in ("pattern", "name", "definition", "roles", "stages", "anchor"):
        assert field not in request["evidence"]
    assert canonical([1.0, -0.0, 1e-6, 1e-7, 1e21]) == "[1,0,0.000001,1e-7,1e+21]"
    payload = model_input(request, candidate_facts(packet))
    encoded = json.dumps(payload, ensure_ascii=False)
    for field in ("player_id", "xy", "game_clock", "timestamp", "player_tracks"):
        assert field not in encoded
    assert all(p["player_id"] not in encoded for p in packet["players"])
    assert payload["facts"]["candidate"]["name"] == packet["name"]


def test_model_missing_or_offline_never_generates_a_fake_result(local):
    local.transport = lambda *a: {"models": []}
    assert local.status()["ready"] is False
    with pytest.raises(ReviewError, match="尚未備妥"):
        local.analyze(**args(local))
    def unavailable(*a):
        raise ReviewError("local_unavailable", "離線", 503)
    local.transport = unavailable
    assert local.status()["reason"] == "離線" and not local.test_calls


@pytest.mark.parametrize("field,value", [("request_id", "0" * 64), ("candidate_id", "other-candidate"), ("clip_id", "../private"), ("question", "長" * 2001)])
def test_changed_question_ids_or_source_are_rejected_before_inference(local, field, value):
    values = args(local)
    values[field] = value
    with pytest.raises(ReviewError):
        local.analyze(**values)
    assert not local.test_calls


def test_rebuild_source_before_inference_rejects_changed_packet(local, tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    entry = deepcopy(local.entries[CID])
    for key in ("path", "named_play_path", "named_packet_path"):
        target = source / entry[key]
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(BASE / entry[key], target)
    data = json.loads((source / entry["named_packet_path"]).read_text(encoding="utf-8"))
    data["packets"][0]["trajectory"][0]["xy"][0][0] += 1
    (source / entry["named_packet_path"]).write_text(json.dumps(data), encoding="utf-8")
    local.root = source
    with pytest.raises(ReviewError, match="核對"):
        local.request(CID, CANDIDATE)
    assert not local.test_calls


def test_cache_survives_service_restart_and_question_change_calls_model(local):
    values = args(local)
    first = local.analyze(**values)
    assert first["cached"] is False and first["cache_saved"] is True
    assert first["provider"] == "ollama" and first["validation"]["semantic_accuracy_verified"] is False
    assert local.test_calls[0]["think"] is True and local.test_calls[0]["options"]["num_ctx"] == 16384
    assert local.analyze(**values)["cached"] is True
    restarted = LocalReviewService(BASE, local.test_manifest, transport=local.transport, cache_dir=local.cache_dir)
    assert restarted.analyze(**values)["cached"] is True
    assert len(local.test_calls) == 1
    assert local.analyze(**args(local, "另一個問題"))["cached"] is False
    assert len(local.test_calls) == 2 and len(list(local.cache_dir.glob("*.json"))) == 2


def test_corrupt_existing_cache_is_preserved_and_not_displayed(local):
    values = args(local)
    local.analyze(**values)
    path = next(local.cache_dir.glob("*.json"))
    path.write_text("corrupt test cache", encoding="utf-8")
    with pytest.raises(ReviewError, match="快取"):
        local.analyze(**values)
    assert path.read_text() == "corrupt test cache" and len(local.test_calls) == 1


def test_busy_model_has_no_second_inference(local):
    local.lock.acquire()
    try:
        with pytest.raises(ReviewError) as caught:
            local.analyze(**args(local))
        assert caught.value.code == "busy" and not local.test_calls
    finally:
        local.lock.release()


def test_model_reference_conversion_does_not_invent_missing_evidence(local):
    request = local.request(CID, CANDIDATE)
    facts = candidate_facts(local._source_packet(CID, CANDIDATE))
    response = local.transport('/api/chat', {'model': MODEL, 'messages': [{}, {'content': json.dumps(model_input(request, facts))}]})
    raw = json.loads(response['message']['content'])
    raw.update(assessment='insufficient_evidence', tactic_name=None)
    raw['observations'][0]['evidence_ids'] = ['m01', 'm01', 'f00403']
    converted = model_review(raw, request)
    assert converted['observations'][0]['evidence_ids'] == ['m01', 'f00403']
    assert converted['observations'][0]['measurement_keys'] == ['m01']
    assert raw['observations'][0]['evidence_ids'] == ['m01', 'm01', 'f00403']
    raw['observations'][0]['evidence_ids'] = ['f99999']
    with pytest.raises(ReviewError):
        model_review(raw, request)


def test_changing_model_during_analysis_never_caches_a_result(local):
    original = local.transport
    checked = 0
    def transport(path, payload=None):
        nonlocal checked
        response = original(path, payload)
        if path == '/api/tags':
            checked += 1
            response['models'][0]['digest'] = ('a' if checked == 1 else 'b') * 64
        return response
    local.transport = transport
    with pytest.raises(ReviewError, match='版本改變'):
        local.analyze(**args(local))
    assert not list(local.cache_dir.glob('*.json'))


@pytest.mark.parametrize("fault", ["truncated", "wrong_model", "invalid_json", "missing_condition"])
def test_bad_model_response_is_never_cached(local, fault):
    original = local.transport
    def transport(path, payload=None):
        response = original(path, payload)
        if path != "/api/chat":
            return response
        if fault == "truncated": response["done_reason"] = "length"
        elif fault == "wrong_model": response["model"] = "cloud-model"
        elif fault == "invalid_json": response["message"]["content"] = "not-json"
        else:
            review = json.loads(response["message"]["content"])
            review["conditional_suggestions"] = deepcopy(review["observations"])
            response["message"]["content"] = json.dumps(review)
        return response
    local.transport = transport
    with pytest.raises(ReviewError):
        local.analyze(**args(local))
    assert not list(local.cache_dir.glob("*.json")) and not local.lock.locked()


@pytest.fixture
def local_server(local):
    with create_server(BASE, port=0, local_review_service=local) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield server
        server.shutdown()
        thread.join(timeout=5)


def api_request(server, body=None, headers=None, route=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    path = route or ("/api/local-llm/status" if body is None else "/api/local-llm/analyze")
    values = {"Content-Type": "application/json", "X-Requested-With": "basketball-tactics", **(headers or {})}
    try:
        connection.request("GET" if body is None else "POST", path, body=json.dumps(body).encode() if body is not None else None, headers=values)
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


def test_local_http_status_analysis_and_cache(local_server, local):
    status, data = api_request(local_server)
    assert status == 200 and data["ready"] is True and not local.test_calls
    assert api_request(local_server, args(local))[0] == 200
    assert api_request(local_server, args(local))[1]["cached"] is True and len(local.test_calls) == 1


def test_s3_facts_route_only_returns_bound_facts_and_never_calls_the_model(local_server, local):
    values = args(local)
    status, data = api_request(local_server, values, route="/api/local-llm/facts")
    assert status == 200 and data["request_id"] == values["request_id"]
    assert data["facts"]["candidate"]["status"] == "待確認"
    assert "game_clock_s" not in json.dumps(data) and not local.test_calls
    assert api_request(local_server, {**values, "request_id": "0" * 64}, route="/api/local-llm/facts")[0] == 409


@pytest.mark.parametrize("clip_id,step_two,handler,handoff,amount,pair", [
    ("0021500035-e89-s001", (16.80, 421), "Cunningham", (19.60, 491), 2.43, ["Cunningham", "Douglas"]),
    ("0021500476-e204-s001", (6.88, 173), "Hibbert", (7.64, 192), 3.92, ["Hibbert", "Bryant"]),
])
def test_chicago_facts_and_semantic_mismatches_across_two_games(local, clip_id, step_two, handler, handoff, amount, pair):
    facts = candidate_facts(local._source_packet(clip_id, f"{clip_id}-play-001"))
    assert facts["candidate"]["name"] == "Chicago"
    second, third = facts["steps"][1:]
    assert (second["clip_s"], second["frame"], second["inferred_ball_handler"]) == (*step_two, handler)
    row = third["measurements"][0]
    assert (row["clip_s"], row["frame"], row["value_ft"], row["players"]) == (*handoff, amount, pair)
    assert row["clip_s"] == third["clip_s"]
    source = local._source_packet(clip_id, f"{clip_id}-play-001")
    raw_stage_time = source["stages"][-1]["t_ms"] / 1000
    assert raw_stage_time != third["clip_s"]
    part = lambda text, *ids: check_narrative(text, facts, ids)
    good_holder = f"{step_two[0] + .04:.2f}s，推定持球者為 {handler}。"
    assert not part(good_holder, second["evidence_id"])[0]["mismatch"]
    assert not part(good_holder.replace("s，", "s時"), second["evidence_id"])[0]["mismatch"]
    assert part(f"{step_two[0]:.2f}s，推定持球者為 {pair[1]}。", second["evidence_id"])[0]["mismatch"]
    assert part(f"{step_two[0] + .06:.2f}s，推定持球者為 {handler}。", second["evidence_id"])[0]["mismatch"]
    good_distance = f"{handoff[0]:.2f}s，{pair[0]} 與 {pair[1]} 相距 {amount} ft。"
    assert not part(good_distance, row["evidence_id"])[0]["mismatch"]
    assert not part(good_distance.replace(" ft。", "ft的間距。"), row["evidence_id"])[0]["mismatch"]
    assert part(f"步驟3{pair[0]}與{pair[1]}相距{amount} ft。", row["evidence_id"])[0]["mismatch"]
    assert part(f"影格 3，{pair[0]}與{pair[1]}相距{amount} ft。", row["evidence_id"])[0]["mismatch"]
    assert part(good_distance.replace(f"{handoff[0]:.2f}", f"{raw_stage_time:.2f}"), row["evidence_id"])[0]["mismatch"]
    assert part(f"{pair[0]} 與球的距離為 {amount} 英尺。", row["evidence_id"])[0] == {
        "text": f"{pair[0]} 與球的距離為 {amount} ft。", "mismatch": True}
    assert part(good_distance.replace(pair[0], "Otherplayer"), row["evidence_id"])[0]["mismatch"]
    assert part(good_distance.replace(str(amount), "99.71"), row["evidence_id"])[0]["mismatch"]
    bad = part(f"在276.34秒球位於（28.30694，39.32155）。Douglas（201962）持球。{good_distance}", row["evidence_id"])
    assert [p["mismatch"] for p in bad] == [True, True, False]
    assert all(secret not in str(bad) for secret in ("276.34", "28.30694", "39.32155", "201962"))


def test_event_89_observations_render_each_distance_with_the_pair_and_measurement_time(local):
    cid = "0021500035-e89-s001"
    packet = local._source_packet(cid, f"{cid}-play-001")
    request = build_request(packet, "解釋這段戰術")
    facts = candidate_facts(packet)
    screen = "16.80s，Douglas 與 Asik 相距 3.03 ft。"
    handoff = "19.60s，Cunningham 與 Douglas 相距 2.43 ft。"
    raw = {"assessment": "partially_supports", "summary": "這段有部分順序線索。",
           "observations": [{"text": "兩人靠近，與繞出的線索相符。", "evidence_ids": ["f00420", "m01"]},
                            {"text": "仍需核對近距離的交接方式。", "evidence_ids": ["f00490", "m02"]}],
           "interpretations": [], "defensive_response": [], "conditional_suggestions": [], "limitations": ["未確認接觸。"]}
    result, validation = candidate_review(raw, request, facts)
    assert [o["text"] for o in result["observations"]] == [
        screen + raw["observations"][0]["text"], handoff + raw["observations"][1]["text"]]
    assert [o["measurement_keys"] for o in result["observations"]] == [["m01"], ["m02"]]
    assert not validation["mismatches"]

    raw["observations"][0]["text"] = "步驟2的下掩護繞出符合3.03 ft距離的掩護條件。"
    raw["observations"][1]["text"] = "步驟3的交接距離2.43 ft符合手遞手的近距離傳球框架。"
    result, validation = candidate_review(raw, request, facts)
    assert [o["text"] for o in result["observations"]] == [screen, handoff]
    assert not validation["mismatches"]

    raw["observations"][0]["text"] = "下掩護繞出時Douglas與Asik距離3.03 ft，但未觀察到掩護接觸。"
    raw["observations"][1]["text"] = "手遞手交接時Cunningham與Douglas距離2.43 ft，符合近距離球權轉移，但未確認手遞手傳球是否成功。"
    result, validation = candidate_review(raw, request, facts)
    assert [o["text"] for o in result["observations"]] == [
        screen + "但未觀察到掩護接觸。", handoff + "符合近距離球權轉移，但未確認手遞手傳球是否成功。"]
    assert not validation["mismatches"]

    raw["observations"][0]["text"] = "16.80s，Cunningham 與 Asik 相距 3.03 ft。"
    raw["observations"][1]["text"] = "19.76s，Cunningham 與 Douglas 相距 2.43 ft。"
    result, validation = candidate_review(raw, request, facts)
    for i, expected in enumerate((screen, handoff)):
        source, model = validation["mismatches"][f"observations.{i}.text"]
        assert source == {"text": expected, "mismatch": False}
        assert model["mismatch"]
        assert result["observations"][i]["text"] == source["text"] + model["text"]

    raw["observations"] = [{"text": "候選需要核對兩次配合。", "evidence_ids": ["f00420"]}]
    result, validation = candidate_review(raw, request, facts)
    assert result["observations"][1]["text"] == screen + handoff
    assert result["observations"][1]["measurement_keys"] == ["m01", "m02"]


def test_measurement_time_is_checked_even_without_a_step_at_that_time(local):
    cid = "0021500035-e89-s001"
    facts = candidate_facts(local._source_packet(cid, f"{cid}-play-001"))
    handoff = facts["steps"][-1]
    # A second measurement or an older step anchor can have a time of its own.
    handoff.update(clip_s=19.76, frame=495, evidence_id="f00494")
    measurement = handoff["measurements"][0]
    assert measurement["clip_s"] == 19.60
    actual = "19.60s，Cunningham 與 Douglas 相距 2.43 ft。"
    wrong_time = "19.76s，Cunningham 與 Douglas 相距 2.43 ft。"
    assert not check_narrative(actual, facts, ["m02"])[0]["mismatch"]
    assert check_narrative(wrong_time, facts, ["m02"])[0]["mismatch"]
    holder = measurement["inferred_ball_handler"]
    assert holder and not check_narrative(f"19.60s，持球者為 {holder}。", facts, ["m02"])[0]["mismatch"]


def test_s3_flags_foreign_citation_but_keeps_unrelated_sentences(local):
    original = local.transport

    def transport(path, payload=None):
        response = original(path, payload)
        if path == "/api/chat":
            raw = json.loads(response["message"]["content"])
            raw["observations"][0]["evidence_ids"] = ["f99999"]
            raw["summary"] = "資料不足以確認接觸。比賽時鐘 276.34秒。"
            response["message"]["content"] = json.dumps(raw, ensure_ascii=False)
        return response

    local.transport = transport
    data = local.analyze(**args(local))
    assert data["reply"]["review"]["observations"][0]["evidence_ids"] == []
    assert data["evaluation"]["mismatches"]["observations.0.text"][0]["mismatch"]
    assert [row["mismatch"] for row in data["evaluation"]["mismatches"]["summary"]] == [False, True]
    assert "276.34" not in json.dumps(data)


@pytest.mark.parametrize("extra,headers,expected", [
    ({"prompt": "invent data"}, {}, 400), ({"endpoint": "https://other.example"}, {}, 400),
    ({}, {"Origin": "https://other.example"}, 403), ({}, {"Host": "other.example"}, 403),
    ({}, {"X-Requested-With": "wrong"}, 403), ({}, {"Content-Type": "text/plain"}, 415),
    ({"question": "a" * 17000}, {}, 413),
])
def test_local_http_rejects_foreign_origins_and_browser_evidence(local_server, local, extra, headers, expected):
    assert api_request(local_server, {**args(local), **extra}, headers)[0] == expected
    assert not local.test_calls
