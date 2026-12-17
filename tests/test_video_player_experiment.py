import json
import pytest

from basketball_tactics.video_player_experiment import (
    choose_imgsz, cli_imgsz_default, detection_summary, tracking_proxies, delta,
)


def test_literal_cli_default_does_not_execute(tmp_path):
    p = tmp_path / "cli.py"
    p.write_text('raise RuntimeError("must not execute")\nparser.add_argument("--imgsz", type=int, default=960)\n')
    assert cli_imgsz_default(p) == 960
    assert choose_imgsz(960) == 1280
    assert choose_imgsz(1280) == 1536
    assert choose_imgsz(1536) == 960
    p.write_text('parser.add_argument("--imgsz", default=read_env())')
    assert cli_imgsz_default(p) is None
    assert choose_imgsz(None) == 1280


def test_box_scores_are_separate_from_player_count():
    records = [{"frame": 0, "persons": [[1, 2, 5, 6, .75], [1, 2, 5, 6, .28]]},
               {"frame": 1, "persons": []}]
    summary, counts = detection_summary(records, 2)
    assert counts == [2, 0]
    assert summary["person_boxes"] == 2
    assert summary["frames_with_person_boxes"] == 1
    assert summary["box_counts_at_score_threshold"]["0.5"] == 1
    with pytest.raises(ValueError):
        detection_summary(list(reversed(records)), 2)
    with pytest.raises(ValueError):
        detection_summary([{"frame": 0, "persons": [[1, 2, 3, 4, 2]]}], 1)


def point(pid, team, x, broken):
    return {"player_id": pid, "team_id": team, "x": x, "y": 1, "break_before": broken}


def test_motion_proxies_exclude_discontinuity_and_missing_frames():
    frames = [
        {"frame_index": 0, "t_ms": 0, "players": [point("A01","A", 1, True)], "ball": None},
        {"frame_index": 1, "t_ms": 40, "players": [point("A01","A", 3, False),
                                                  point("B01","B", 1, True)], "ball": None},
        {"frame_index": 2, "t_ms": 80, "players": [point("A01","A", 80, True)], "ball": None},
        {"frame_index": 3, "t_ms": 120, "players": [], "ball": None},
        {"frame_index": 4, "t_ms": 160, "players": [point("A01","A", 1, False)], "ball": None},
    ]
    m = tracking_proxies(frames)
    assert m["continuous_steps"] == 1
    assert m["continuous_speed_p95_ft_s"] == 50.0
    assert m["continuous_steps_over_30_fraction"] == 1
    assert m["frames_with_both_clusters"] == 1
    assert m["longest_empty_run_frames"] == 1
    assert m["player_observations"] == 5
    a = {"screened": m, "detections": {"person_boxes": 10}, "calibration_accepted_frames": 4}
    b = json.loads(json.dumps(a))
    b["screened"]["player_observations"] += 2
    assert delta(a,b)["player_observations"] == 2
