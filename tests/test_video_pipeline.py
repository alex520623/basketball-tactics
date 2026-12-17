"""Phase I2 local pipeline tests. Mock legacy subprocesses; actual inference is opt-in."""
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from basketball_tactics import video_pipeline as pipeline
from basketball_tactics.video_tracking_export import (
    RAW_FILENAMES, convert_coordinates, find_raw_dir, parse_probe_frames, tracking_from_raw,
)


def write_fixture(raw):
    raw.mkdir(parents=True, exist_ok=True)
    # Synthetic input shape taken from the prior Phase I0 exporter, not real game data.
    files = {
        "analysis.json": {
            "frames_processed": 5, "tracks": [
                {"track_id": 11, "first_frame": 0, "role": "team_0", "role_confidence": .7,
                 "court_trajectory_smoothed_cm": [
                     [0, 0, 0, 0, 0], [1, 100, 200, 1, 0], [2, 100, 200, 0, 0],
                     [3, 500, 500, 0, 1], [3, -1, 500, 0, 1],
                 ]},
                {"track_id": 12, "first_frame": 1, "role": "team_1",
                 "court_trajectory_smoothed_cm": [[1, 2865, 1524, 0, 0], [3, 200, 400, 0, 0]]},
                {"track_id": 13, "first_frame": 0, "role": "referee"},
            ],
        },
        "detections.json": [{"frame": i} for i in range(4)],
        "calib.json": {str(i): {"H": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]} for i in (0, 1, 3)},
        "ball.json": [{"frame": i, "status": "observed", "x": 500, "y": 50} for i in range(4)],
    }
    for name, data in files.items():
        (raw / name).write_text(json.dumps(data), encoding="utf-8")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def test_probe_timestamps_and_coordinates():
    times, first = parse_probe_frames({"frames": [{"best_effort_timestamp_time": x}
                                                  for x in ("1.1", "1.14", "1.18")]})
    assert times == [0, 40, 80] and first == 1.1
    assert convert_coordinates(2865, 1524) == (94.0, 50.0)
    assert convert_coordinates(1432.5, 762) == (47.0, 25.0)
    assert convert_coordinates(-1, 0) is None
    assert convert_coordinates(float("nan"), 0) is None
    with pytest.raises(ValueError, match="non-increasing"):
        parse_probe_frames({"frames": [{"best_effort_timestamp_time": "0"}] * 2})
    with pytest.raises(ValueError, match="invalid timestamp"):
        parse_probe_frames({"frames": [{}]})


def test_raw_export_preserves_strict_policy(tmp_path):
    raw = tmp_path / "raw"
    write_fixture(raw)
    output, qa = tracking_from_raw(raw, [0, 40, 80, 120], clip_id="fixture",
                                   source_video="synthetic.mp4", team0_id="B")
    assert len(output["frames"]) == 4
    assert output["frames"][0]["players"] == [
        {"player_id": "B01", "team_id": "B", "x": 0, "y": 0, "break_before": True}]
    assert output["frames"][1]["players"][0]["player_id"] == "A01"
    assert output["frames"][1]["players"][0]["x"] == 94.0
    assert output["frames"][2]["players"] == []
    assert all(p["break_before"] for p in output["frames"][3]["players"])
    assert all(f["ball"] is None for f in output["frames"])
    assert qa["decoded_frames"] == 4 and qa["reported_frames"] == 5
    assert qa["player_statistics"]["excluded_imputed"] == 1
    assert qa["player_statistics"]["excluded_no_calibration"] == 1
    assert qa["player_statistics"]["excluded_invalid_coordinates"] == 1
    assert qa["player_statistics"]["exported_player_positions"] == 4
    assert qa["player_statistics"]["player_breaks"] == 4
    assert qa["source_ball_status"] == {"observed": 4}
    assert qa["exported_ball_frames"] == 0
    assert qa["role_mapping"] == {"team_0": "B", "team_1": "A"}


def test_invalid_indices_and_duplicate_track(tmp_path):
    raw = tmp_path / "raw"
    write_fixture(raw)
    (raw / "detections.json").write_text('[{"frame": 1}]', encoding="utf-8")
    with pytest.raises(ValueError, match="indices do not match"):
        tracking_from_raw(raw, [0, 40, 80, 120], clip_id="fixture",
                          source_video="fixture.mp4", team0_id="A")
    write_fixture(raw)
    data = read(raw / "analysis.json")
    data["tracks"].append(data["tracks"][0])
    (raw / "analysis.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate source track_id"):
        tracking_from_raw(raw, [0, 40, 80, 120], clip_id="fixture",
                          source_video="fixture.mp4", team0_id="A")


def test_find_unique_raw_dir_and_exact_help_option(tmp_path):
    root = tmp_path / "raw"
    nested = root / "clip"
    write_fixture(nested)
    assert find_raw_dir(root) == nested
    write_fixture(root / "second")
    with pytest.raises(ValueError, match="found 2"):
        find_raw_dir(root)
    assert pipeline.option_present("usage: nbacv [--out OUT]", "--out")
    assert not pipeline.option_present("usage: nbacv [--output-dir DIR]", "--out")


def fake_pipeline(tmp_path, monkeypatch, *, support_out=True, missing_raw=False):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    exe, ffprobe = legacy / "nbacv.exe", tmp_path / "ffprobe.exe"
    video = legacy / "synthetic.mp4"
    for file in (exe, ffprobe, video):
        file.write_bytes(b"synthetic fixture")
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        stream = kwargs["stdout"]
        if "--help" in command:
            stream.write(b"--out OUT --skip-jersey --minimap" if support_out else b"--output-dir DIR --skip-jersey")
        elif "-version" in command:
            stream.write(b"ffprobe fixture version")
        elif "-show_frames" in command:
            data = {"frames": [{"best_effort_timestamp_time": str(i / 25)} for i in range(4)]}
            stream.write(json.dumps(data).encode())
        else:
            assert Path(command[0]) == exe
            assert Path(kwargs["cwd"]) == legacy
            assert "--skip-jersey" in command
            raw_root = Path(command[command.index("--out") + 1])
            if not missing_raw:
                write_fixture(raw_root / "nested")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(pipeline.subprocess, "run", fake_run)
    args = dict(legacy_root=legacy, nbacv=exe, ffprobe=ffprobe, output_dir=tmp_path / "out",
                clip_id="fixture", team0_id="A", is_synthetic=True, minimap=True)
    return video, args, calls


def test_mock_pipeline_end_to_end(tmp_path, monkeypatch):
    video, args, calls = fake_pipeline(tmp_path, monkeypatch)
    receipt = pipeline.run_local_video(video, **args)
    root = args["output_dir"]
    assert receipt["status"] == "passed" and all(x == "passed" for x in receipt["stages"].values())
    assert len(calls) == 4
    assert receipt["tracker_raw_relative_dir"] == "tracker_raw/nested"
    assert receipt["video_sha256"] == hashlib.sha256(video.read_bytes()).hexdigest()
    clip = read(root / receipt["clip_path"])
    assert clip["provenance"]["video_sha256"] == receipt["video_sha256"]
    assert clip["provenance"]["source_file_sha256"] == receipt["tracking_sha256"]
    assert clip["provenance"]["source_kind"] == "video_tracking"
    assert clip["provenance"]["is_synthetic"] is True
    assert clip["quality"]["summary"]["frame_count"] == 4
    assert clip["quality"]["summary"]["trajectory_segment_count"] == 4
    assert not any(f["ball"] for f in clip["frames"])
    assert read(root / "run_manifest.json") == receipt
    with pytest.raises(ValueError, match="already exists"):
        pipeline.run_local_video(video, **args)


@pytest.mark.parametrize("support_out,missing_raw,failed_stage,match", [
    (False, False, "preflight", "does not advertise"),
    (True, True, "tracking", "output directory not found"),
])
def test_pipeline_failure_preserves_receipt(tmp_path, monkeypatch, support_out, missing_raw, failed_stage, match):
    video, args, _ = fake_pipeline(tmp_path, monkeypatch, support_out=support_out, missing_raw=missing_raw)
    with pytest.raises(ValueError, match=match):
        pipeline.run_local_video(video, **args)
    manifest = read(args["output_dir"] / "run_manifest.json")
    assert manifest["status"] == "failed"
    assert manifest["stages"][failed_stage] == "failed"
    assert not (args["output_dir"] / "export").exists()


def test_actual_i2_run():
    supplied = os.environ.get("VIDEO_I2_RUN")
    if not supplied:
        pytest.skip("Set VIDEO_I2_RUN to the actual local MP4 pipeline run directory")
    root = Path(supplied)
    receipt = read(root / "run_manifest.json")
    assert receipt["phase"] == "I2" and receipt["status"] == "passed"
    assert all(stage == "passed" for stage in receipt["stages"].values())
    assert receipt["is_synthetic"] is False
    assert pipeline.sha256_file(receipt["video"]) == receipt["video_sha256"]
    assert pipeline.sha256_file(root / "tracking.json") == receipt["tracking_sha256"]
    assert pipeline.sha256_file(root / receipt["clip_path"]) == receipt["clip_sha256"]
    raw = root / receipt["tracker_raw_relative_dir"]
    assert all(pipeline.sha256_file(raw / name) == receipt["raw_file_sha256"][name] for name in RAW_FILENAMES)
    qa = read(root / "tracking_qa.json")
    clip = read(root / receipt["clip_path"])
    tracking = read(root / "tracking.json")
    manifest = read(root / receipt["manifest_path"])
    summary = clip["quality"]["summary"]
    assert clip["provenance"]["video_sha256"] == qa["video_sha256"] == receipt["video_sha256"]
    assert clip["provenance"]["source_file_sha256"] == receipt["tracking_sha256"]
    assert summary == receipt["quality_summary"]
    assert len(tracking["frames"]) == len(clip["frames"]) == qa["decoded_frames"] == manifest["clips"][0]["frame_count"]
    assert summary["player_observations"] == qa["player_statistics"]["exported_player_positions"] > 0
    assert summary["source_break_count"] == qa["player_statistics"]["player_breaks"]
    assert summary["added_break_count"] == 0
    for original, new in zip(tracking["frames"], clip["frames"], strict=True):
        assert original["frame_index"] == new["frame_index"]
        assert original["t_ms"] == new["t_ms"]
        assert original["ball"] is new["ball"] is None
        assert len(original["players"]) == len(new["players"])
        for p, q in zip(original["players"], new["players"], strict=True):
            for key in ("player_id", "team_id", "x", "y", "break_before"):
                assert p[key] == q[key]
