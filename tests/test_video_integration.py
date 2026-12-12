import copy
import hashlib
from http.client import HTTPConnection
import io
import json
import threading
import time
from urllib.parse import urlencode

import pytest

from basketball_tactics.llm import ReviewError
from basketball_tactics.local_llm import LocalReviewService, MODEL
from basketball_tactics.preview import create_server
from basketball_tactics.video_jobs import VideoJobs
from basketball_tactics.video_tracking import VIDEO_COORDINATES, adapt_tracking, video_evidence, video_movements


def exporter_output(job):
    def point(x, broken):
        return {"player_id": "A01", "team_id": "A", "x": x, "y": 10.5, "break_before": broken}

    frames = [{"frame_index": i, "t_ms": ms, "players": players, "ball": None}
              for i, (ms, players) in enumerate([(0, [point(12, True)]), (33, []),
                                                 (66, [point(20, True)]), (101, [point(21, False)])])]
    return ({"clip_id": job["id"], "source_video": job["name"], "video_start_ms": 0,
             "coordinate_system": VIDEO_COORDINATES, "teams": [{"team_id": "A", "name": "分群 A"},
                                                               {"team_id": "B", "name": "分群 B"}], "frames": frames},
            {"clip_id": job["id"], "decoded_frames": 4, "reported_frames": 4, "first_timestamp_ms": 0,
             "last_timestamp_ms": 101, "exported_ball_frames": 0, "null_ball_frames": 4,
             "role_mapping": {"team_0": "A", "team_1": "B"},
             "player_statistics": {"exported_player_positions": 3, "player_breaks": 2}})


def job_meta():
    return {"id": "video-" + "a" * 32, "name": "clip.mp4", "profile": "baseline",
            "video_sha256": "b" * 64, "team0": "unknown", "replay_sha256": "c" * 64}


def complete(service, job_id):
    for _ in range(150):
        job = service.status(job_id)
        if job["state"] != "running":
            return job
        time.sleep(.01)
    pytest.fail("Worker did not finish")


def test_v2_preserves_point_identity_timing_and_broken_trajectories():
    job = job_meta()
    export, qa = exporter_output(job)
    entry, clip = adapt_tracking(export, qa, job)
    assert entry["duration_ms"] == 101
    assert [f["t_ms"] for f in clip["frames"]] == [0, 33, 66, 101]
    assert [f["players"] for f in clip["frames"]] == [f["players"] for f in export["frames"]]
    assert all(f["ball"] is None and f["period"] is None for f in clip["frames"])
    assert clip["trajectories"][0]["segments"] == [{"start_frame_index": 0, "end_frame_index": 0},
                                                   {"start_frame_index": 2, "end_frame_index": 3}]
    evidence = video_evidence(clip)
    assert [f["frame_index"] for f in evidence] == [0, 2, 3]
    assert [f["players"][0][3] for f in evidence] == [1, 2, 2]
    assert [(m["displacement_ft"], m["evidence_ids"]) for m in video_movements(clip)] == [(1, ["f00002", "f00003"])]


def test_qa_recovered_observation_must_match_the_exported_point():
    job = job_meta()
    export, qa = exporter_output(job)
    qa["player_statistics"]["recovered_observed_positions"] = 1
    qa["recovered_observations"] = [{"frame_index": 2, "source_track_id": 7, "player_id": "A01", "detection_index": 3,
                                     "method": "matched_raw_detection", "x": 20, "y": 10.5}]
    adapt_tracking(export, qa, job)
    qa["recovered_observations"][0]["x"] = 22
    with pytest.raises(ValueError, match="回放座標不一致"):
        adapt_tracking(export, qa, job)


@pytest.mark.parametrize("defect", ["ball", "position", "phantom_event", "no_break", "timestamps", "duplicate", "qa_count"])
def test_bad_export_is_rejected(defect):
    job = job_meta()
    export, qa = copy.deepcopy(exporter_output(job))
    source = export["frames"]
    point = source[2]["players"][0]
    if defect == "ball":
        source[0]["ball"] = {"x": 1, "y": 2}
    elif defect == "position":
        point["x"] = float("nan")
    elif defect == "phantom_event":
        export["events"] = [{"type": "pass"}]
    elif defect == "no_break":
        point["break_before"] = False
    elif defect == "timestamps":
        source[2]["t_ms"] = 33
    elif defect == "duplicate":
        source[2]["players"].append(point)
    else:
        qa["player_statistics"]["exported_player_positions"] = 7
    with pytest.raises(ValueError):
        adapt_tracking(export, qa, job)


class FixtureRunner:
    def __init__(self, finish=None):
        self.finish = finish

    def missing(self, profile):
        return []

    def __call__(self, directory, job, stage):
        stage("export")
        if self.finish:
            assert self.finish.wait(4)
        export, qa = exporter_output(job)
        for name, value in [("tracking.json", export), ("tracking_qa.json", qa)]:
            (directory / name).write_text(json.dumps(value), encoding="utf-8")


def test_active_job_isolated_from_duplicates_and_reloads(tmp_path):
    finish = threading.Event()
    service = VideoJobs(tmp_path, FixtureRunner(finish))
    with pytest.raises(ReviewError, match="上傳不完整"):
        service.start(io.BytesIO(b"a"), 2, "clip.mp4", "baseline", "unknown")
    job = service.start(io.BytesIO(b"clip"), 4, "clip.mp4", "baseline", "unknown")
    try:
        with pytest.raises(ReviewError) as busy:
            service.start(io.BytesIO(b"new"), 3, "clip.mp4", "baseline", "unknown")
        assert busy.value.status == 409
        with pytest.raises(ReviewError):
            service.source_media(job["id"])
    finally:
        finish.set()
    assert complete(service, job["id"])["state"] == "ready"
    restarted = VideoJobs(tmp_path, FixtureRunner())
    assert restarted.catalog()["jobs"][0]["positions"] == 3
    path = restarted.resource(job["id"], "replay")
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ReviewError, match="來源已變更"):
        restarted.review_source(job["id"])


def test_slow_motion_exclusion_applies_to_all_versions_and_keeps_artifacts(tmp_path):
    service = VideoJobs(tmp_path, FixtureRunner())

    def process(name, profile):
        job = service.start(io.BytesIO(b"same source"), 11, name, profile, "unknown")
        assert complete(service, job["id"])["state"] == "ready"
        with service.worker:
            return job["id"]

    first = process("baseline.mp4", "baseline")
    second = process("test.mp4", "yolo11x")
    path = service.resource(second, "tracking")
    original_export = path.read_bytes()
    assert service.set_excluded(first, True)["exclusion_reason"] == "slow_motion"
    reopened = VideoJobs(tmp_path, FixtureRunner())
    assert reopened.status(second)["exclusion_reason"] == "slow_motion"
    with pytest.raises(ReviewError, match="慢動作"):
        reopened.review_source(second)
    count = len(list(tmp_path.glob("video-*")))
    with pytest.raises(ReviewError, match="慢動作"):
        reopened.start(io.BytesIO(b"same source"), 11, "renamed.mp4", "baseline", "unknown")
    assert len(list(tmp_path.glob("video-*"))) == count
    assert reopened.source_media(first)[0].read_bytes() == b"same source"
    reopened.set_excluded(second, False)
    assert not reopened.status(first)["exclusion_reason"]
    assert reopened.resource(second, "tracking").read_bytes() == original_export


def test_video_http_and_local_review_share_real_frame_references(tmp_path):
    sportvu = tmp_path / "sportvu"
    (sportvu / "clips").mkdir(parents=True)
    legacy = {"clip_id": "legacy", "path": "clips/legacy.json"}
    manifest = {"schema_version": "0.2.0", "clips": [legacy]}
    (sportvu / "manifest.json").write_text(json.dumps(manifest))
    (sportvu / legacy["path"]).write_text("{}")
    captured = []

    def transport(endpoint, payload=None):
        if not payload:
            return {"models": [{"name": MODEL, "digest": "d" * 64}]}
        evidence = json.loads(payload["messages"][1]["content"])["evidence"]["frames"]
        captured.append(evidence)
        review = {"conditional_suggestions": [{"text": "再核對接應空間。", "condition": "若影片中觀察到跟防。", "evidence_ids": ["f00003"]}]}
        return {"done": True, "model": MODEL, "message": {"content": json.dumps(review)}}

    service = VideoJobs(tmp_path / "video", FixtureRunner())
    local = LocalReviewService(sportvu, manifest, transport=transport, cache_dir=tmp_path / "cache")
    with create_server(sportvu, port=0, video_jobs=service, local_review_service=local) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        response_headers = {}

        def request(method, route, body=None, headers=None):
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                connection.request(method, route, body, headers or {})
                received = connection.getresponse()
                response_headers.clear()
                response_headers.update(received.getheaders())
                return received.status, received.read()
            finally:
                connection.close()

        try:
            headers = {"X-Requested-With": "basketball-tactics", "Content-Type": "application/octet-stream"}
            route = "/api/video/jobs?" + urlencode({"name": "測試影片.mp4", "profile": "baseline", "team0": "unknown"})
            assert request("POST", route, b"clip", {**headers, "Origin": "https://other.invalid"})[0] == 403
            status, result = request("POST", route, b"clip", headers)
            assert status == 202
            cid = json.loads(result)["id"]
            job = complete(service, cid)
            assert job["state"] == "ready"
            status, replay = request("GET", f"/data/clips/{cid}.json")
            assert status == 200 and hashlib.sha256(replay).hexdigest() == job["replay_sha256"]
            assert request("GET", f"/api/video/jobs/{cid}/tracking")[0] == 200
            source_route = f"/api/video/jobs/{cid}/source"
            assert request("GET", source_route) == (200, b"clip")
            assert response_headers["Content-Type"] == "video/mp4"
            assert response_headers["Accept-Ranges"] == "bytes"
            assert response_headers["Cross-Origin-Resource-Policy"] == "same-origin"
            assert request("GET", source_route, headers={"Range": "bytes=1-2"}) == (206, b"li")
            assert response_headers["Content-Range"] == "bytes 1-2/4"
            assert request("GET", source_route, headers={"Range": "bytes=-2"}) == (206, b"ip")
            assert request("HEAD", source_route, headers={"Range": "bytes=2-"}) == (206, b"")
            assert response_headers["Content-Length"] == "2"
            assert request("GET", source_route, headers={"Range": "bytes=99-"}) == (416, b"")
            assert response_headers["Content-Range"] == "bytes */4"
            assert request("GET", source_route, headers={"Range": "bytes=0-0,2-2"}) == (416, b"")
            assert json.loads(request("GET", "/data/manifest.json")[1]) == manifest
            status, answer = request("POST", f"/api/video/jobs/{cid}/analyze", '{"question":""}',
                                     {**headers, "Content-Type": "application/json"})
            assert status == 200
            response = json.loads(answer)
            assert response["citations"][-1] == {"evidence_id": "f00003", "frame_index": 3, "t_ms": 101}
            assert response["reply"]["review"]["observations"][0]["evidence_ids"] == ["f00002", "f00003"]
            assert all(frame["ball_xy"] is None for frame in captured[0])
            action = f"/api/video/jobs/{cid}/exclude"
            json_headers = {**headers, "Content-Type": "application/json"}
            assert request("POST", action, '{"excluded":"yes"}', json_headers)[0] == 400
            assert request("POST", action, '{"excluded":true}', {**json_headers, "Origin": "https://other.invalid"})[0] == 403
            assert request("POST", action, '{"excluded":true}', json_headers)[0] == 200
            assert request("GET", f"/data/clips/{cid}.json")[0] == 409
            assert request("POST", f"/api/video/jobs/{cid}/analyze", '{"question":""}', json_headers)[0] == 409
            assert request("POST", action, '{"excluded":false}', json_headers)[0] == 200
            assert request("GET", f"/data/clips/{cid}.json")[0] == 200
        finally:
            server.shutdown()
            thread.join()
