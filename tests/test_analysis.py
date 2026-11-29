"""Numerical and discontinuity checks using real research clips and explicit faults."""

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pytest

from basketball_tactics.analysis import analyze_clip, export_analysis_collection

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def research_clips():
    root = Path(os.environ.get("SPORTVU_RESEARCH_EXPORT", ROOT / "outputs/s1-research-annotations-20261127"))
    if not (root / "manifest.json").is_file():
        if os.environ.get("SPORTVU_RESEARCH_EXPORT"):
            pytest.fail("Explicit research collection is missing")
        pytest.skip("Real aligned research clips are required")
    result = []
    for entry in json.loads((root / "manifest.json").read_text(encoding="utf-8"))["clips"]:
        data = (root / entry["path"]).read_bytes()
        clip = json.loads(data)
        if clip.get("research_annotations"):
            result.append((clip, hashlib.sha256(data).hexdigest()))
    return result


@pytest.mark.parametrize("index", [0, 1, 2])
def test_real_motion_agrees_with_vectorized_source_calculation(research_clips, index):
    clip, digest = research_clips[index]
    before = deepcopy(clip)
    analysis = analyze_clip(clip, digest)
    assert clip == before
    assert analysis["source"]["input_clip_sha256"] == digest
    for action in analysis["actions"]:
        first, last = action["range"]["start_frame_index"], action["range"]["end_frame_index"]
        frames = clip["frames"][first:last + 1]
        points = np.array([[p["x"], p["y"]] for f in frames for p in f["players"] if p["player_id"] == action["player_id"]])
        times = np.array([f["source_timestamp_ms"] for f in frames], dtype=np.int64)
        dt = np.diff(times) / 1000
        distances = np.linalg.norm(np.diff(points, axis=0), axis=1)
        assert action["motion"]["observed_path_length_ft"] == pytest.approx(distances.sum())
        assert action["motion"]["mean_speed_ft_s"] == pytest.approx(distances.sum() / dt.sum())
        assert action["motion"]["peak_speed_ft_s"] == pytest.approx((distances / dt).max())
        assert action["quality"]["motion_coverage_ratio"] == 1
        assert action["annotation"]["is_model_prediction"] is False
        for observation in action["observations"]:
            frame = clip["frames"][observation["frame_index"]]
            actor = next(p for p in frame["players"] if p["player_id"] == action["player_id"])
            opponents = [p for p in frame["players"] if p["team_id"] != actor["team_id"]]
            expected = np.linalg.norm(np.array([[p["x"], p["y"]] for p in opponents]) - [actor["x"], actor["y"]], axis=1).min()
            assert observation["nearest_opponent_distance_ft"] == pytest.approx(expected)


@pytest.mark.parametrize("index", [0, 1, 2])
def test_distances_speeds_and_absolute_turning_are_rotation_translation_invariant(research_clips, index):
    clip, digest = research_clips[index]
    baseline = analyze_clip(clip, digest)
    rotated = deepcopy(clip)
    # Explicit transformation of the real clip, never used as a display fixture.
    for frame in rotated["frames"]:
        for point in frame["players"] + ([frame["ball"]] if frame["ball"] else []):
            point["x"], point["y"] = -point["y"] + 123, point["x"] - 77
    result = analyze_clip(rotated, digest)
    for a, b in zip(baseline["actions"], result["actions"]):
        for key in ("observed_path_length_ft", "mean_speed_ft_s", "peak_speed_ft_s", "total_abs_heading_change_deg"):
            assert b["motion"][key] == pytest.approx(a["motion"][key], abs=1e-9)
        for key in ("ball", "nearest_teammate", "nearest_opponent"):
            for metric in ("mean_ft", "min_ft", "max_ft"):
                assert b["spatial"][key][metric] == pytest.approx(a["spatial"][key][metric], abs=1e-9)


@pytest.mark.parametrize("fault", ["missing_actor", "trajectory_break"])
def test_missing_or_broken_trajectory_never_bridges_the_gap(research_clips, fault):
    original, digest = research_clips[0]
    clip = deepcopy(original)
    baseline = analyze_clip(original, digest)["actions"][0]
    pid, start, end = baseline["player_id"], baseline["range"]["start_frame_index"], baseline["range"]["end_frame_index"]
    index = (start + end) // 2
    if fault == "missing_actor":
        clip["frames"][index]["players"] = [p for p in clip["frames"][index]["players"] if p["player_id"] != pid]
    else:
        next(p for p in clip["frames"][index]["players"] if p["player_id"] == pid)["break_before"] = True
    action = analyze_clip(clip, digest)["actions"][0]
    assert action["quality"]["motion_coverage_ratio"] < 1
    assert action["motion"]["net_displacement_ft"] is None
    assert action["quality"]["excluded_intervals"][fault] == (2 if fault == "missing_actor" else 1)
    assert all(i["end_frame_index"] != index for i in action["motion_intervals"])
    if fault == "missing_actor":
        assert all(i["start_frame_index"] != index for i in action["motion_intervals"])
        assert action["quality"]["missing_actor_frames"] == 1


def test_missing_ball_reduces_spatial_coverage_without_changing_actor_motion(research_clips):
    clip, digest = research_clips[0]
    baseline = analyze_clip(clip, digest)["actions"][0]
    changed = deepcopy(clip)
    changed["frames"][baseline["range"]["start_frame_index"]]["ball"] = None
    action = analyze_clip(changed, digest)["actions"][0]
    assert action["motion"] == baseline["motion"]
    assert action["spatial"]["ball"]["count"] == baseline["spatial"]["ball"]["count"] - 1
    assert action["quality"]["missing_ball_distance_frames"] == 1


def test_missing_nearest_opponent_is_marked_as_incomplete_not_a_new_matchup(research_clips):
    clip, digest = research_clips[0]
    baseline = analyze_clip(clip, digest)["actions"][0]
    changed = deepcopy(clip)
    observation = baseline["observations"][0]
    frame = changed["frames"][observation["frame_index"]]
    frame["players"] = [p for p in frame["players"] if p["player_id"] != observation["nearest_opponent_id"]]
    action = analyze_clip(changed, digest)["actions"][0]
    assert action["quality"]["incomplete_opponent_frames"] == 1
    assert action["observations"][0]["nearest_opponent_distance_ft"] >= observation["nearest_opponent_distance_ft"]


def test_single_frame_action_has_no_fabricated_speed_or_direction(research_clips):
    original, digest = research_clips[0]
    clip = deepcopy(original)
    sample = next(s for s in clip["research_annotations"]["samples"] if s["player_actions"])
    clip["research_annotations"]["samples"] = [sample]
    action = analyze_clip(clip, digest)["actions"][0]
    assert action["motion"]["mean_speed_ft_s"] is None
    assert action["motion"]["peak_speed_ft_s"] is None
    assert action["motion"]["net_heading_deg"] is None
    assert action["quality"]["motion_coverage_ratio"] is None


def test_analysis_export_refuses_existing_target_before_writing(tmp_path):
    target = tmp_path / "existing"
    target.mkdir()
    marker = target / "keep.txt"
    marker.write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError):
        export_analysis_collection(tmp_path / "not-needed", target)
    assert marker.read_text(encoding="utf-8") == "keep"
