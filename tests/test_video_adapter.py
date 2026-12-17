"""Synthetic fixtures test mechanics; the optional baseline verifies actual CV export."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import threading

import pytest

from basketball_tactics.video_adapter import convert_file, make_export
from basketball_tactics.preview import create_server


def point(pid="A01", team="A", x=30.2, y=18.5, broken=False):
    return {"player_id": pid, "team_id": team, "x": x, "y": y, "break_before": broken}


def ball(broken=False):
    return {"x": 30.8, "y": 18.9, "z": None, "break_before": broken}


@pytest.fixture
def source():
    return {"clip_id": "fixture", "source_video": "fixture.mp4", "video_start_ms": 12000,
            "coordinate_system": {"unit": "ft", "court_length": 94, "court_width": 50,
                                  "origin": "top_left", "x_direction": "right", "y_direction": "down"},
            "teams": [{"team_id": "A", "name": "白隊"}, {"team_id": "B", "name": "黑隊"}],
            "frames": [
                {"frame_index": 0, "t_ms": 0, "players": [point(broken=True)], "ball": ball(True)},
                {"frame_index": 1, "t_ms": 40, "players": [], "ball": None},
                {"frame_index": 2, "t_ms": 82, "players": [point(), point("B01", "B", x=95)],
                 "ball": ball()},
                {"frame_index": 3, "t_ms": 120, "players": [point(broken=True)], "ball": ball()},
            ]}


def make(source):
    return make_export(source, source_name="fixture.json", source_sha256="a" * 64,
                       is_synthetic=True)


def test_contract_and_missing_values(source):
    manifest, clip = make(source)
    entry = manifest["clips"][0]
    assert entry == {"clip_id": "video-fixture", "source_kind": "video_tracking",
                     "label": "影片追蹤 · fixture", "path": "clips/video-fixture.json",
                     "frame_count": 4, "duration_ms": 120}
    assert manifest["schema_version"] == clip["schema_version"] == "0.2.0"
    assert clip["provenance"]["is_synthetic"] is True
    assert clip["provenance"]["source_kind"] == "video_tracking"
    assert clip["provenance"]["source_file_kind"] == "tracking_json"
    assert clip["provenance"]["source_clip_id"] == "fixture"
    assert clip["game"] == {"game_id": None, "game_date": None}
    assert all(v is None for v in clip["source_event"].values())
    assert [f["source_timestamp_ms"] for f in clip["frames"]] == [12000, 12040, 12082, 12120]
    assert [f["t_ms"] for f in clip["frames"]] == [0, 40, 82, 120]
    assert all(f[k] is None for f in clip["frames"] for k in
               ("source_moment_index", "period", "game_clock_s", "shot_clock_s", "source_aux"))
    assert clip["frames"][1]["players"] == [] and clip["frames"][1]["ball"] is None
    assert all(t["side"] is None for t in clip["teams"])
    assert {p["player_id"] for p in clip["players"]} == {"A01", "B01"}
    assert all(p["jersey"] is None and p["identity_kind"] == "anonymous_track"
               for p in clip["players"])
    assert clip["frames"][2]["players"][1]["x"] == 95
    assert {w["code"] for w in clip["quality"]["warnings"]} >= {
        "MISSING_BALL", "OUT_OF_COURT", "VIDEO_ESTIMATE", "VIDEO_BREAK_REPAIR"}
    assert clip["quality"]["summary"]["added_break_count"] == 3
    assert clip["quality"]["summary"]["player_observations"] == 4


def test_complete_trajectories_and_no_gap_bridges(source):
    _, clip = make(source)
    tracks = {(t["entity_type"], t["entity_id"]): [(s["start_frame_index"], s["end_frame_index"])
                for s in t["segments"]] for t in clip["trajectories"]}
    assert tracks == {("player", "A01"): [(0, 0), (2, 2), (3, 3)],
                      ("player", "B01"): [(2, 2)], ("ball", "ball"): [(0, 0), (2, 3)]}
    assert clip["frames"][2]["players"][0]["break_before"] is True
    assert clip["frames"][2]["ball"]["break_before"] is True
    assert clip["frames"][3]["ball"]["break_before"] is False
    assert source["frames"][2]["players"][0]["break_before"] is False  # input unchanged


@pytest.mark.parametrize("fault,match", [
    ("duplicate", "duplicate player"), ("unknown_team", "unknown team"),
    ("team_conflict", "team conflict"), ("bad_time", "invalid time"),
    ("gap", "invalid time"), ("bad_index", "frame index"), ("bad_coord", "invalid x"),
    ("extreme", "extreme x"), ("bad_break", "break_before"), ("bad_origin", "top_left"),
    ("bad_id", "clip_id"), ("absent_ball", "ball field"), ("bad_z", "invalid z"),
])
def test_reject_invalid(source, fault, match):
    frames = source["frames"]
    if fault == "duplicate":
        frames[0]["players"].append(point())
    elif fault == "unknown_team":
        frames[0]["players"][0]["team_id"] = "X"
    elif fault == "team_conflict":
        frames[2]["players"][0]["team_id"] = "B"
    elif fault == "bad_time":
        frames[2]["t_ms"] = 40
    elif fault == "gap":
        frames[1]["t_ms"] = 500
    elif fault == "bad_index":
        frames[1]["frame_index"] = 3
    elif fault == "bad_coord":
        frames[0]["players"][0]["x"] = float("nan")
    elif fault == "extreme":
        frames[0]["players"][0]["x"] = -1001
    elif fault == "bad_break":
        frames[0]["players"][0]["break_before"] = 1
    elif fault == "bad_origin":
        source["coordinate_system"]["origin"] = "bottom_left"
    elif fault == "bad_id":
        source["clip_id"] = "../escape"
    elif fault == "absent_ball":
        del frames[1]["ball"]
    elif fault == "bad_z":
        frames[0]["ball"]["z"] = float("inf")
    with pytest.raises(ValueError, match=match):
        make(source)


def test_manifest_paths_hash_no_overwrite_and_http(source, tmp_path):
    path = tmp_path / "source.json"
    path.write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8-sig")
    out = tmp_path / "out"
    manifest, clip = convert_file(path, out, is_synthetic=True)
    assert clip["provenance"]["source_file_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert clip["provenance"]["video_sha256"] is None
    with pytest.raises(FileExistsError):
        convert_file(path, out, is_synthetic=True)
    entry = manifest["clips"][0]
    assert json.loads((out / entry["path"]).read_text(encoding="utf-8")) == clip

    # Loopback only; no LLM request is sent, no API key is required.
    with create_server(out, port=0, env_file=tmp_path / "absent.env") as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for route, status, want in [
                ("/data/manifest.json", 200, manifest),
                ("/data/" + entry["path"], 200, clip),
                ("/data/analysis/video-fixture.json", 404, None),
                ("/data/clips/unlisted.json", 404, None),
            ]:
                conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                try:
                    conn.request("GET", route)
                    response = conn.getresponse()
                    assert response.status == status
                    body = response.read()
                    if want is not None:
                        assert json.loads(body) == want
                finally:
                    conn.close()
        finally:
            server.shutdown()
            thread.join(timeout=5)


def test_real_baseline_preserves_every_observation():
    baseline = os.environ.get("VIDEO_BASELINE")
    export = os.environ.get("VIDEO_EXPORT")
    if not baseline and not export:
        pytest.skip("Set VIDEO_BASELINE and VIDEO_EXPORT to inspect the actual Phase I0/I1 files")
    assert baseline and export, "Both VIDEO_BASELINE and VIDEO_EXPORT required"
    path, root = Path(baseline), Path(export)
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["clips"]) == 1
    entry = manifest["clips"][0]
    clip = json.loads((root / entry["path"]).read_text(encoding="utf-8"))
    assert clip["provenance"]["source_file_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert clip["provenance"]["is_synthetic"] is False
    assert len(raw["frames"]) == len(clip["frames"]) == entry["frame_count"] == 199
    assert entry["duration_ms"] == clip["timeline"]["duration_ms"] == 7920
    seen, breaks = set(), 0
    for original, converted in zip(raw["frames"], clip["frames"], strict=True):
        assert (original["frame_index"], original["t_ms"]) == (converted["frame_index"], converted["t_ms"])
        assert original["ball"] is converted["ball"] is None
        assert len(original["players"]) == len(converted["players"])
        for p, q in zip(original["players"], converted["players"], strict=True):
            assert all(p[k] == q[k] for k in ("player_id", "team_id", "x", "y", "break_before"))
            assert q["position_z_raw"] is None
            seen.add((q["player_id"], converted["frame_index"]))
            breaks += int(q["break_before"])
    covered = set()
    for track in clip["trajectories"]:
        assert track["entity_type"] == "player"
        for seg in track["segments"]:
            start, end = seg["start_frame_index"], seg["end_frame_index"]
            for i in range(start, end + 1):
                key = (track["entity_id"], i)
                assert key in seen and key not in covered
                covered.add(key)
                p = next(p for p in clip["frames"][i]["players"] if p["player_id"] == track["entity_id"])
                assert p["break_before"] == (i == start)
    assert covered == seen and len(seen) == 1153 and breaks == 71
    summary = clip["quality"]["summary"]
    assert summary["unique_track_ids"] == 13
    assert summary["track_ids_by_team"] == {"A": 6, "B": 7}
    assert summary["missing_ball_frames"] == 199
    assert summary["added_break_count"] == 0
    assert summary["trajectory_segment_count"] == 71
    assert not any(k.endswith("_path") for k in entry)
