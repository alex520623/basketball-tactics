"""Annotation store: write, read back after restart, reject bad input, never overwrite an unreadable file."""

import http.client
import json
from pathlib import Path
import threading

import pytest

from basketball_tactics.annotations import AnnotationError, AnnotationStore, latest_annotations
from basketball_tactics.preview import create_server

ROOT = Path(__file__).resolve().parents[1]
EXPORT = ROOT / "outputs" / "named-llm-reviews-20261130"
CLIP = "0021500035-e89-s001"
FRAMES = {CLIP: 570}


def body(**changes):
    value = {"clip_id": CLIP, "candidate_id": CLIP + "-play-001",
             "system": {"pattern": "chicago", "name": "Chicago", "variant": "Chicago 下掩護接續手遞手", "step_starts": [333, 420, 490],
                        "roles": {"initiator": "201967", "receiver": "201962", "screener": "201600"}},
             "answer": "yes", "corrected_pattern": None, "note": "", "step_starts": None, "roles": None}
    value.update(changes)
    return value


def test_written_records_are_read_back_by_a_new_store(tmp_path):
    path = tmp_path / "annotations.json"
    AnnotationStore(path).add_annotation(body(), FRAMES)
    AnnotationStore(path).add_annotation(body(answer="no", corrected_pattern="floppy", note=" 沒有交接 ",
                                              step_starts=[333, 423, 490], roles={"initiator": "201967", "receiver": "201600", "screener": "201962"}), FRAMES)
    data = AnnotationStore(path).read()
    assert [r["answer"] for r in data["annotations"]] == ["yes", "no"]
    [latest] = latest_annotations(data["annotations"])
    assert latest["corrected_pattern"] == "floppy" and latest["note"] == "沒有交接"
    assert latest["step_starts"] == [333, 423, 490] and latest["roles"]["receiver"] == "201600"
    assert latest["created_at"].endswith("+00:00")


def test_unchanged_boundaries_and_roles_are_stored_as_null(tmp_path):
    record = AnnotationStore(tmp_path / "a.json").add_annotation(
        body(step_starts=[333, 420, 490], roles={"initiator": "201967", "receiver": "201962", "screener": "201600"}), FRAMES)
    assert record["step_starts"] is None and record["roles"] is None


@pytest.mark.parametrize("changes", [
    {"answer": "maybe"},
    {"answer": "no"},
    {"answer": "no", "corrected_pattern": "chicago"},
    {"answer": "yes", "corrected_pattern": "floppy"},
    {"step_starts": [333, 333, 490]},
    {"step_starts": [333, 420, 570]},
    {"step_starts": [333, 420]},
    {"roles": {"initiator": "201967", "receiver": "201967", "screener": "201600"}},
    {"roles": {"initiator": "201967", "receiver": "201962"}},
    {"note": "x" * 201},
    {"clip_id": "0021500035-e999-s001"},
    {"candidate_id": "other-play-001"},
    {"extra": 1},
])
def test_invalid_annotations_are_rejected(tmp_path, changes):
    path = tmp_path / "a.json"
    with pytest.raises(AnnotationError):
        AnnotationStore(path).add_annotation(body(**changes), FRAMES)
    assert not path.exists()


def test_prediction_answer_records_correctness(tmp_path):
    store = AnnotationStore(tmp_path / "a.json")
    record = store.add_prediction({"clip_id": CLIP, "candidate_id": CLIP + "-play-001", "options": ["A", "B", "C"],
                                   "correct_index": 2, "choice_index": 0, "stop_ms": 18560, "response_ms": 2300,
                                   "answer_source": "corrected"}, FRAMES)
    assert record["correct"] is False
    assert store.read()["predictions"][0]["response_ms"] == 2300


def test_unreadable_file_is_not_overwritten(tmp_path):
    path = tmp_path / "a.json"
    path.write_text('{"schema_version": "0.1", "annotations": []}', encoding="utf-8")
    with pytest.raises(AnnotationError):
        AnnotationStore(path).add_annotation(body(), FRAMES)
    assert path.read_text(encoding="utf-8") == '{"schema_version": "0.1", "annotations": []}'


def call(server, method, path, payload=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    try:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        sent = {"Host": f"127.0.0.1:{server.server_port}"}
        if data is not None:
            sent.update({"Content-Type": "application/json", "Content-Length": str(len(data)), "X-Requested-With": "basketball-tactics"})
        sent.update(headers or {})
        connection.request(method, path, body=data, headers=sent)
        response = connection.getresponse()
        return response.status, json.loads(response.read() or b"null")
    finally:
        connection.close()


def serve(store):
    instance = create_server(EXPORT, port=0, annotation_store=store)
    thread = threading.Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    return instance, thread


def stop(instance, thread):
    instance.shutdown()
    instance.server_close()
    thread.join(timeout=5)


@pytest.mark.skipif(not (EXPORT / "manifest.json").is_file(), reason="Named-play export missing")
def test_http_annotations_survive_a_server_restart(tmp_path):
    path = tmp_path / "annotations.json"
    instance, thread = serve(AnnotationStore(path))
    try:
        status, saved = call(instance, "POST", "/api/annotations", body(answer="unsure", note="看不出接觸"))
        assert status == 201 and saved["answer"] == "unsure"
        status, error = call(instance, "POST", "/api/annotations", body(answer="no"))
        assert status == 400 and error["error"]["code"] == "invalid_annotation"
        status, _ = call(instance, "POST", "/api/annotations", body(), {"X-Requested-With": "other"})
        assert status == 403
        status, record = call(instance, "POST", "/api/predictions", {"clip_id": CLIP, "candidate_id": CLIP + "-play-001",
                              "options": ["A", "B", "C"], "correct_index": 1, "choice_index": 1, "stop_ms": 1, "response_ms": 1,
                              "answer_source": "unconfirmed"})
        assert status == 201 and record["correct"] is True
    finally:
        stop(instance, thread)
    instance, thread = serve(AnnotationStore(path))
    try:
        status, data = call(instance, "GET", "/api/annotations")
        assert status == 200
        assert [r["note"] for r in data["annotations"]] == ["看不出接觸"] and len(data["predictions"]) == 1
    finally:
        stop(instance, thread)


@pytest.mark.skipif(not (EXPORT / "manifest.json").is_file(), reason="Named-play export missing")
def test_annotations_are_disabled_without_a_store():
    instance, thread = serve(None)
    try:
        assert call(instance, "GET", "/api/annotations")[0] == 404
        assert call(instance, "POST", "/api/annotations", body())[0] == 404
    finally:
        stop(instance, thread)
