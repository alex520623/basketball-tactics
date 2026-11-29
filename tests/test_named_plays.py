"""Controlled geometry tests are not real-game tactical ground truth or demo data."""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path

import pytest

from basketball_tactics.named_plays import recognize_named_plays


def example(pattern):
    """Deliberately synthetic unit fixtures, never exported to the viewer."""
    def mix(a, b, t, start, end):
        f = min(1, max(0, (t-start)/(end-start)))
        return [a[j]+(b[j]-a[j])*f for j in (0, 1)]
    frames = []
    for index in range(101):
        t = index*40
        if pattern == "horns":
            offense = [[34,25], [19,17], [19,33], [5,5], [5,45]]
            ball = mix(offense[0], offense[1], t, 1100, 1600)
        elif pattern == "floppy":
            cutter = mix([6,25], [12,14], t, 1000, 1600) if t <= 1600 else mix([12,14], [20,8], t, 1600, 2200)
            offense = [[34,25], cutter, [12,14], [8,35], [16,37]]
            ball = mix(offense[0], cutter, t, 2300, 2700)
        else:
            cutter = mix([12,25], [27,25], t, 1000, 1800)
            a = mix([19,21], [19,24], t, 1600, 2000)
            b = mix([19,29], [19,26], t, 1600, 2000)
            offense = [[34,8], cutter, a, b, [6,44]]
            ball = mix(offense[0], cutter, t, 2200, 2600)
        points = offense+[[44,4], [44,14], [44,24], [44,34], [44,44]]
        frames.append({"frame_index": index, "t_ms": t, "source_timestamp_ms": 100000+t, "period": 1,
                       "players": [{"player_id": str(j), "team_id": "A" if j < 5 else "B", "x": p[0], "y": p[1], "break_before": index == 0} for j,p in enumerate(points)],
                       "ball": {"x": ball[0], "y": ball[1], "break_before": index == 0}})
    return {"schema_version": "0.2.0", "clip_id": "synthetic-unit-fixture", "coordinate_system": {"unit": "ft", "court_length":94, "court_width":50},
            "players": [{"player_id": str(j)} for j in range(10)], "frames": frames,
            "provenance": {"source_file_sha256": "a"*64}}


@pytest.mark.parametrize("pattern", ["horns", "floppy", "elevator"])
def test_named_temporal_sequences_and_reflection(pattern):
    clip = example(pattern)
    results = recognize_named_plays(clip, "b"*64)
    matches = [c for c in results["candidates"] if c["pattern"] == pattern]
    assert matches, f"Controlled {pattern} sequence was not recognized"
    for c in matches:
        assert c["direction"] == {"basket_side":"left", "confirmed": False, "basis":"Both basket hypotheses checked; formation and sequence fit this side"}
        assert len(c["roles"]) == 5
        assert len({p["player_id"] for p in c["roles"].values()}) == 5
        assert all(len(e["players"]) == 10 for e in c["evidence_frames"])
    reflected = deepcopy(clip)
    for frame in reflected["frames"]:
        frame["players"].reverse()
        for p in frame["players"]+[frame["ball"]]:
            p["x"], p["y"] = 94-p["x"], 50-p["y"]
    reflected_matches = [c for c in recognize_named_plays(reflected, "b"*64)["candidates"] if c["pattern"] == pattern]
    assert len(reflected_matches) == len(matches)
    assert [c["anchor"]["t_ms"] for c in reflected_matches] == [c["anchor"]["t_ms"] for c in matches]
    assert all(c["direction"]["basket_side"] == "right" for c in reflected_matches)


@pytest.mark.parametrize("pattern", ["horns", "floppy", "elevator"])
def test_static_formation_without_followup_does_not_name_a_play(pattern):
    clip = example(pattern)
    for f in clip["frames"]:
        for p, original in zip(f["players"], clip["frames"][0]["players"]):
            p["x"], p["y"] = original["x"], original["y"]
        f["ball"]["x"], f["ball"]["y"] = clip["frames"][0]["ball"]["x"], clip["frames"][0]["ball"]["y"]
    assert recognize_named_plays(clip, "b"*64)["candidates"] == []


@pytest.mark.parametrize("fault", ["missing_ball", "player_missing", "break", "period", "gap"])
def test_no_candidate_bridges_a_fault(fault):
    clip = example("elevator")
    i = 35
    if fault == "missing_ball": clip["frames"][i]["ball"] = None
    elif fault == "player_missing": clip["frames"][i]["players"].pop()
    elif fault == "break": clip["frames"][i]["players"][0]["break_before"] = True
    elif fault == "period":
        for f in clip["frames"][i:]: f["period"] = 2
    else:
        for f in clip["frames"][i:]: f["t_ms"] += 400
    for c in recognize_named_plays(clip, "b"*64)["candidates"]:
        assert not c["range"]["start_frame_index"] < i <= c["range"]["end_frame_index"]


def test_rules_ignore_labels_and_do_not_mutate_tracking():
    clip = example("horns")
    original = deepcopy(clip)
    expected = recognize_named_plays(clip, "b"*64)
    assert clip == original
    clip["research_annotations"] = {"made_up_label": "Elevator"}
    assert recognize_named_plays(clip, "b"*64) == expected


def test_real_collection_sources_and_measurements():
    root = Path(__file__).resolve().parents[1]/"outputs/named-plays-20261129-v2"
    if not root.exists(): pytest.skip("Real named-pattern export absent")
    manifest = json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["clips"]) == 638
    total = 0
    for entry in manifest["clips"]:
        raw = (root/entry["path"]).read_bytes()
        clip = json.loads(raw)
        data = json.loads((root/entry["named_play_path"]).read_text(encoding="utf-8"))
        assert data["source"]["input_clip_sha256"] == hashlib.sha256(raw).hexdigest()
        assert data["validation"]["independent_accuracy_verified"] is False
        for c in data["candidates"]:
            for evidence in c["evidence_frames"]:
                actual = clip["frames"][evidence["frame_index"]]
                assert evidence["t_ms"] == actual["t_ms"]
                assert evidence["players"] == [{k:p[k] for k in ("player_id","team_id","x","y")} for p in actual["players"]]
            for m in c["measurements"]:
                first = next(p for p in clip["frames"][m["start_frame_index"]]["players"] if p["player_id"] == m["player_id"])
                last = next(p for p in clip["frames"][m["end_frame_index"]]["players"] if p["player_id"] == (m["other_player_id"] if m["kind"] == "distance" else m["player_id"]))
                assert m["value"] == pytest.approx(math.hypot(first["x"]-last["x"],first["y"]-last["y"]))
            total += 1
    assert total > 0


def test_published_collection_preserves_existing_bytes_and_refuses_overwrite():
    from scripts.build_named_play_collection import build_collection
    project = Path(__file__).resolve().parents[1]
    base, root = project/"outputs/tactical-reviews-20261129", project/"outputs/named-plays-20261129-v2"
    if not root.exists(): pytest.skip("Real named-pattern export absent")
    manifest = json.loads((base/"manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["clips"]:
        for field in ("path","analysis_path","review_path","tactics_path","tactical_packet_path","tactical_review_path"):
            if field in entry:
                assert (base/entry[field]).read_bytes() == (root/entry[field]).read_bytes()
    with pytest.raises(FileExistsError): build_collection(base, root)


def test_named_play_http_whitelist_and_traversal(tmp_path):
    import threading
    from basketball_tactics.preview import create_server
    from test_preview import request
    root = Path(__file__).resolve().parents[1]/"outputs/named-plays-20261129-v2"
    if not root.exists(): pytest.skip("Real named-pattern export absent")
    manifest = json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    with create_server(root, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for entry in manifest["clips"][:2]:
                route = "/data/"+entry["named_play_path"]
                status, _, body = request(server, route)
                assert status == 200 and body == (root/entry["named_play_path"]).read_bytes()
                assert request(server, route, "HEAD")[2] == b""
            assert request(server, "/data/named-plays/not-listed.json")[0] == 404
        finally:
            server.shutdown()
            thread.join(timeout=5)
    entry = manifest["clips"][0]
    (tmp_path/"clips").mkdir()
    (tmp_path/entry["path"]).write_bytes((root/entry["path"]).read_bytes())
    bad = {"schema_version":"0.2.0", "clips":[{"clip_id":entry["clip_id"], "path":entry["path"], "named_play_path":"../private.json"}]}
    (tmp_path/"manifest.json").write_text(json.dumps(bad),encoding="utf-8")
    with pytest.raises(ValueError, match="unsafe named-play"):
        create_server(tmp_path, port=0)
