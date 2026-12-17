"""I5B orchestration and real local run verification."""
import json
import os
from pathlib import Path

import pytest

from basketball_tactics import video_import as imp
from basketball_tactics.shorts_source import source_descriptor
from basketball_tactics.video_pipeline import sha256_file

URL = "https://www.youtube.com/shorts/E_xample123"


def test_permission_before_io(tmp_path):
    with pytest.raises(ValueError, match="permission"):
        imp.run_import(output_dir=tmp_path/"out", legacy_root=tmp_path/"missing",
                       url=URL, authorized_download=True)
    assert not (tmp_path/"out").exists()


def test_reuse_excludes_new_acquisition(tmp_path):
    with pytest.raises(ValueError, match="reuse"):
        imp.run_import(output_dir=tmp_path/"out", legacy_root=tmp_path,
                       reuse_i3_run=tmp_path, url=URL, authorized_download=True,
                       permission_attested=True)


def test_failed_screen_does_not_publish(tmp_path, monkeypatch):
    legacy = tmp_path/"legacy"
    legacy.mkdir()
    python = legacy/"python.exe"
    python.write_bytes(b"test")
    prior = tmp_path/"prior"
    prior.mkdir()
    video = prior/"source.mp4"
    video.write_bytes(b"mock only")
    outer = {"source": source_descriptor(URL, "authorized_download", permission_attested=True),
             "video_sha256": sha256_file(video), "media": {"duration_seconds": 8},
             "clip_sha256": "baseline"}
    inner = {"video": str(video), "timing": {"decoded_frames": 199}}
    monkeypatch.setattr(imp, "_read_valid_i3", lambda root: (outer, inner, None, None))
    def forbidden(*a, **k):
        pytest.fail("reuse must not download or rerun tracking")
    def scan(*a, **k):
        raise RuntimeError("mock failed scene scan")
    monkeypatch.setattr(imp, "run_shorts", forbidden)
    monkeypatch.setattr(imp, "run_command", scan)
    out = tmp_path/"out"
    with pytest.raises(RuntimeError, match="mock failed scene scan"):
        imp.run_import(output_dir=out, legacy_root=legacy, legacy_python=python,
                       reuse_i3_run=prior, permission_attested=True)
    r = json.loads((out/"import_manifest.json").read_text())
    assert r["status"] == "failed" and r["outputs"] is None
    assert r["stages"] == {"i3":"passed","scene_scan":"failed","i4a":"pending","publish":"pending"}
    assert not (out/"screened").exists()


def test_actual_i5b_run():
    supplied = os.environ.get("VIDEO_I5B_RUN")
    if not supplied:
        pytest.skip("Set VIDEO_I5B_RUN to an I5B import directory")
    root = Path(supplied)
    r = imp.load_json(root/"import_manifest.json")
    assert r["phase"] == "I5B" and r["status"] == "passed"
    assert all(x == "passed" for x in r["stages"].values())
    assert r["accuracy_validated"] is r["clip_specific_i4b_calibration_applied"] is False
    assert r["viewer_data_dir"] == "screened/export"
    for item in r["outputs"].values():
        path = (root/item["path"]).resolve()
        assert path.is_relative_to(root.resolve()) and sha256_file(path) == item["sha256"]
    source, inner, _, baseline = imp._read_valid_i3(Path(r["i3_run"]))
    assert r["video_sha256"] == source["video_sha256"] == sha256_file(inner["video"])
    assert r["source"] == source["source"]
    screened = imp.load_json(root/r["outputs"]["tracking"]["path"])
    clip = imp.load_json(root/r["outputs"]["viewer_clip"]["path"])
    assert screened["coordinate_system"] == baseline["coordinate_system"]
    assert len(screened["frames"]) == len(baseline["frames"]) == len(clip["frames"]) == r["summary"]["frames"]
    for a,b,c in zip(baseline["frames"],screened["frames"],clip["frames"],strict=True):
        assert a["frame_index"] == b["frame_index"] == c["frame_index"]
        assert a["t_ms"] == b["t_ms"] == c["t_ms"]
        assert a["ball"] is b["ball"] is c["ball"] is None
        old = {p["player_id"]:p for p in a["players"]}
        for p,q in zip(b["players"],c["players"],strict=True):
            assert all(old[p["player_id"]][k] == p[k] == q[k] for k in ("player_id","team_id","x","y"))
            assert p["break_before"] == q["break_before"]
            assert p["break_before"] or not old[p["player_id"]]["break_before"]
    if r["mode"] == "reuse_i3":
        assert Path(r["i3_run"]).resolve() != (root/"i3").resolve()


def test_fresh_orchestration_publish(tmp_path, monkeypatch):
    legacy = tmp_path/"legacy"
    legacy.mkdir()
    python, nbacv, ffprobe = (legacy/n for n in ("python.exe","nbacv.exe","ffprobe.exe"))
    for f in (python, nbacv, ffprobe):
        f.write_bytes(b"mock tool")
    out = tmp_path/"out"
    calls = []
    def write(p, value):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(value), encoding="utf-8")
        return sha256_file(p)
    video = tmp_path/"mock.mp4"
    video.write_bytes(b"mock")
    outer = {"source":source_descriptor(URL,"authorized_download",permission_attested=True),
             "video_sha256":sha256_file(video),"media":{"duration_seconds":8},
             "clip_sha256":"baseline-clip","tracking_sha256":"baseline-tracking"}
    inner = {"video":str(video),"timing":{"decoded_frames":1}}
    def acquire(url, **kw):
        assert url == URL and kw["mode"] == "authorized_download" and kw["permission_attested"]
        assert kw["output_dir"] == out/"i3"
        kw["output_dir"].mkdir()
        calls.append("i3")
    def read_i3(root):
        assert root == out/"i3"
        return outer,inner,None,None
    def scan(command, log, **kw):
        assert command[0] == python and command[2] == "--video" and command[3] == video
        write(out/"scene/scene_scan.json", {"mock":True})
        calls.append("scene")
    def screen(root, scene, target):
        assert root == out/"i3"
        calls.append("i4a")
        stats={"frames":1,"player_observations":1,"frames_with_players":1,"empty_player_frames":0,"ball_observed_frames":0}
        report={"retained_observation_fraction":1,"screen_accepted_frames":1,"screen_rejected_frames":0,
                "candidate_cut_indices":[],"ball_pixel_observations":0}
        return {"status":"passed","video_sha256":outer["video_sha256"],
                "baseline_clip_sha256":outer["clip_sha256"],"baseline_tracking_sha256":outer["tracking_sha256"],
                "candidate":stats,"baseline":stats,
                "candidate_tracking_sha256":write(target/"candidate_tracking.json",{"mock":True}),
                "report_sha256":write(target/"quality_report.json",report),
                "ball_image_sha256":write(target/"ball_image_observations.json",{"mock":True}),
                "clip_path":"export/clips/video.json",
                "clip_sha256":write(target/"export/clips/video.json",{"mock":True}),
                "scene_scan_sha256":sha256_file(scene),
                "_manifest":write(target/"export/manifest.json",{"schema_version":"0.2.0","clips":[{"path":"clips/video.json"}]})}
    monkeypatch.setattr(imp,"run_shorts",acquire)
    monkeypatch.setattr(imp,"_read_valid_i3",read_i3)
    monkeypatch.setattr(imp,"run_command",scan)
    monkeypatch.setattr(imp,"run_quality",screen)
    r=imp.run_import(output_dir=out,legacy_root=legacy,legacy_python=python,nbacv=nbacv,ffprobe=ffprobe,
                     url=URL,authorized_download=True,permission_attested=True)
    assert calls == ["i3","scene","i4a"] and r["status"] == "passed"
    assert r["outputs"]["tracking"]["sha256"] == sha256_file(out/"screened/candidate_tracking.json")
    assert imp.load_json(out/"import_manifest.json") == r
