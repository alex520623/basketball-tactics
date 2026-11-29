"""Real-data geometry, invariance and fault checks; no tactical accuracy claims."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import threading

import numpy as np
import pytest

from basketball_tactics.preview import create_server
from basketball_tactics.tactics import detect_screens
from scripts.build_tactical_collection import build_collection
from test_preview import request

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def examples():
    root = ROOT / "outputs/tactical-prototype-20261129"
    if not (root / "manifest.json").is_file():
        pytest.skip("Real local tactical prototype collection is required")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    cases = []
    for entry in manifest["clips"]:
        if entry.get("tactics_path"):
            raw = (root / entry["path"]).read_bytes()
            cases.append((entry, json.loads(raw), json.loads((root / entry["tactics_path"]).read_text(encoding="utf-8")), hashlib.sha256(raw).hexdigest()))
    return root, cases


def test_all_candidates_have_exact_source_points_and_independent_metrics(examples):
    _, cases = examples
    assert len(cases) == 9
    assert sum(bool(data["candidates"]) for _, _, data, _ in cases) == 6
    assert sum(len(data["candidates"]) for _, _, data, _ in cases) == 9
    for _, clip, data, digest in cases:
        assert data["source"]["input_clip_sha256"] == digest
        assert data["validation"] == {"trained_model": False, "independent_tactic_accuracy_verified": False}
        for c in data["candidates"]:
            start, end = c["range"]["start_frame_index"], c["range"]["end_frame_index"]
            roles = {role: value["player_id"] for role, value in c["roles"].items()}
            assert len(set(roles.values())) == 4
            positions = {role: np.array([[p["x"], p["y"]] for f in clip["frames"][start:end + 1] for p in f["players"] if p["player_id"] == pid]) for role, pid in roles.items()}
            h, s, dh = positions["handler"], positions["screener"], positions["handler_defender"]
            assert c["metrics"]["handler_screener_min_ft"] == pytest.approx(np.linalg.norm(h - s, axis=1).min())
            assert c["metrics"]["screener_handler_defender_min_ft"] == pytest.approx(np.linalg.norm(s - dh, axis=1).min())
            assert c["metrics"]["handler_displacement_ft"] == pytest.approx(np.linalg.norm(h[-1] - h[0]))
            for i, e in enumerate(c["evidence_frames"]):
                frame = clip["frames"][start + i]
                assert e["source_timestamp_ms"] == frame["source_timestamp_ms"]
                for role, pid in roles.items():
                    p = next(p for p in frame["players"] if p["player_id"] == pid)
                    assert e["points"][role] == {"player_id": pid, "x": p["x"], "y": p["y"]}


def test_screen_candidates_are_invariant_to_court_reflection_and_roster_order(examples):
    _, clip, data, _ = examples[1][0]
    reflected = deepcopy(clip)
    reflected["players"].reverse()
    for f in reflected["frames"]:
        for point in f["players"] + ([f["ball"]] if f["ball"] else []):
            point["x"], point["y"] = 94 - point["x"], 50 - point["y"]
    actual = detect_screens(reflected)
    assert len(actual) == len(data["candidates"])
    for left, right in zip(actual, data["candidates"]):
        assert left["anchor"] == right["anchor"] and left["roles"] == right["roles"]
        for key, value in right["metrics"].items():
            assert left["metrics"][key] == pytest.approx(value)


def test_stationary_crowding_is_not_a_screen_candidate(examples):
    _, clip, data, _ = examples[1][0]
    changed = deepcopy(clip)
    reference = changed["frames"][data["candidates"][0]["anchor"]["frame_index"]]
    for f in changed["frames"]:
        f["players"], f["ball"] = deepcopy(reference["players"]), deepcopy(reference["ball"])
    assert detect_screens(changed) == []


def test_missing_ball_and_source_break_are_never_bridged(examples):
    _, clip, data, _ = examples[1][0]
    anchor = data["candidates"][0]["anchor"]["frame_index"]
    for fault in ("missing_ball", "ball_break"):
        changed = deepcopy(clip)
        if fault == "missing_ball":
            changed["frames"][anchor]["ball"] = None
        else:
            changed["frames"][anchor]["ball"]["break_before"] = True
        assert all(not (c["range"]["start_frame_index"] < anchor <= c["range"]["end_frame_index"]) for c in detect_screens(changed))


def test_research_labels_are_not_read_by_the_prototype(examples):
    _, clip, data, _ = examples[1][0]
    changed = deepcopy(clip)
    changed["research_annotations"] = {"deliberately_invalid_test_label": "screen"}
    assert detect_screens(changed) == data["candidates"]


def test_existing_baseline_files_are_unchanged(examples):
    root, _ = examples
    base = ROOT / "outputs/full-game-20261128"
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["clips"]:
        for field in ("path", "analysis_path", "review_path"):
            if field in entry:
                assert (root / entry[field]).read_bytes() == (base / entry[field]).read_bytes()


def test_tactical_http_routes_are_explicit_and_support_head(examples):
    root, cases = examples
    with create_server(root, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for entry, _, data, _ in cases:
                route = "/data/" + entry["tactics_path"]
                status, _, body = request(server, route)
                assert status == 200 and json.loads(body) == data
                assert request(server, route, "HEAD")[2] == b""
            assert request(server, "/data/tactics/not-listed.json")[0] == 404
        finally:
            server.shutdown()
            thread.join(timeout=5)


def test_tactical_paths_and_existing_outputs_are_protected(examples, tmp_path):
    root, cases = examples
    entry = {**cases[0][0], "tactics_path": "../private.json"}
    (tmp_path / "clips").mkdir()
    (tmp_path / entry["path"]).write_bytes((root / entry["path"]).read_bytes())
    (tmp_path / "manifest.json").write_text(json.dumps({"schema_version": "0.2.0", "clips": [entry]}), encoding="utf-8")
    with pytest.raises(ValueError, match="unsafe tactics"):
        create_server(tmp_path, port=0)
    with pytest.raises(FileExistsError):
        build_collection("missing.json", root, root)
