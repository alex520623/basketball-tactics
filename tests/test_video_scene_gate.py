import json
import os
from pathlib import Path
import pytest

from basketball_tactics.video_scene_gate import apply_gate, validate_ranges
from basketball_tactics.video_pipeline import sha256_file


def test_gate_preserves_clock_and_points_and_restarts_track():
    f=[{"frame_index":i,"t_ms":40*i,"players":[{"player_id":"A01","team_id":"A","x":10+i,"y":5,
        "break_before":i==0}],"ball":None} for i in range(5)]
    before={"frames":f}
    out,excluded=apply_gate(before,[{"start_frame":1,"end_frame":2,"reason":"closeup"}],{1,4})
    assert excluded=={1,2}
    assert [len(x["players"]) for x in out["frames"]]==[1,0,0,1,1]
    assert [x["t_ms"] for x in out["frames"]]==[0,40,80,120,160]
    assert len(before["frames"][1]["players"])==1
    assert out["frames"][3]["players"][0]["x"]==13
    assert out["frames"][3]["players"][0]["break_before"]
    assert out["frames"][4]["players"][0]["break_before"]


def test_ranges_reject_overlap_and_out_of_bounds():
    with pytest.raises(ValueError):
        validate_ranges([{"start_frame":2,"end_frame":4,"reason":"closeup"}],4)
    with pytest.raises(ValueError):
        validate_ranges([{"start_frame":0,"end_frame":1,"reason":"a"},{"start_frame":1,"end_frame":2,"reason":"b"}],4)


def test_actual_i4b2():
    supplied=os.environ.get("VIDEO_I4B2_RUN")
    if not supplied:pytest.skip("Set VIDEO_I4B2_RUN to the locally generated candidate")
    root=Path(supplied)
    read=lambda p:json.loads(Path(p).read_text(encoding="utf-8-sig"))
    rec=read(root/"run_manifest.json")
    report=read(root/"scene_review_report.json")
    i4a=Path(os.environ["VIDEO_I4A_RUN"])
    old=read(i4a/"candidate_tracking.json")
    new=read(root/"tracking.json")
    i4rec=read(i4a/"run_manifest.json")
    assert rec["phase"]=="I4B2" and rec["status"]=="passed"
    assert rec["video_sha256"]==i4rec["video_sha256"]
    assert rec["source_i4a_tracking_sha256"]==sha256_file(i4a/"candidate_tracking.json")
    assert rec["source_i4a_clip_sha256"]==i4rec["clip_sha256"]
    for name,key in [("tracking.json","tracking_sha256"),("scene_review_report.json","report_sha256"),
                     ("ball_image_observations.json","ball_image_sha256"),(rec["clip_path"],"clip_sha256")]:
        assert sha256_file(root/name)==rec[key]
    cal=Path(os.environ["VIDEO_I4B2_CALIBRATION"])
    assert sha256_file(cal/"calibration_report.json")==rec["calibration_report_sha256"]
    cr=read(cal/"calibration_report.json")
    assert not cr["applied_to_replay"] and cr["status"]=="completed"
    assert cr["frame_index"]==219 and cr["candidate"]["heldout"]["n"]==7
    assert sha256_file(cal/"calibration_comparison.jpg")==cr["comparison_sha256"]
    assert report["reviewed_cut_indices"]==[314,360] and report["excluded_frames"]==70
    assert len(old["frames"])==len(new["frames"])==384
    assert all(v["ball"] is None for v in new["frames"])
    removed=0
    for i,(b,c) in enumerate(zip(old["frames"],new["frames"],strict=True)):
        assert b["frame_index"]==c["frame_index"]==i and b["t_ms"]==c["t_ms"]
        if i>=314:
            assert not c["players"]
            removed+=len(b["players"])
        else:
            assert len(b["players"])==len(c["players"])
            for p,q in zip(b["players"],c["players"],strict=True):
                assert all(p[k]==q[k] for k in ("player_id","team_id","x","y"))
    assert removed==rec["removed_player_observations"]==12
    assert rec["summary"]["player_observations"]==827
    clip=read(root/rec["clip_path"])
    assert clip["quality"]["scene_review"]["report_sha256"]==rec["report_sha256"]
    assert clip["quality"]["summary"]["player_observations"]==827
    trial=report["scene_heuristic_review"]
    assert trial["reviewed_pairs"]==6 and trial["trial"]["candidate_indices"]==[314,360]
