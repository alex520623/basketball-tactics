"""I4A conservative screening; explicit real-run acceptance via VIDEO_I4A_RUN."""
import json
import os
from pathlib import Path

import pytest

from basketball_tactics.video_quality import (
    calibration_screen, observation_summary, pixel_ball_observations, screen_tracking, valid_h,
)
from basketball_tactics.video_pipeline import sha256_file

H = [[1,0,0],[0,1,0],[0,0,1]]


def fit(inliers=7,error=30):
    return {"H":H,"source":"fit","inliers":inliers,"median_reproj_cm":error}


def propagated(anchor,hops):
    return {"H":H,"source":"propagated","anchor":anchor,"hops":hops}


def test_homography_and_fit_metadata():
    assert valid_h(H)
    assert not valid_h([[1,2,3],[2,4,6],[3,6,9]])
    assert not valid_h(None)
    assert not valid_h([[1,0,0],[0,float("nan"),0],[0,0,1]])
    rows=calibration_screen({"0":fit(),"1":fit(5),"2":fit(error=61),"3":{"H":None}},
                            [0,40,80,120],[])
    assert [r["accepted"] for r in rows]==[True,False,False,False]
    assert rows[1]["reasons"]==["fit_insufficient_inliers"]
    assert rows[3]["reasons"]==["missing_or_invalid_homography"]


def test_propagation_time_anchor_and_cut():
    cal={"0":fit(),"1":propagated(0,1),"2":propagated(0,2),
         "3":fit(error=70),"4":propagated(3,1),"5":propagated(6,1),"6":fit()}
    r=calibration_screen(cal,[0,40,80,120,160,200,240],[2],max_propagation_ms=50)
    assert r[1]["accepted"]
    assert set(r[2]["reasons"])=={"propagation_elapsed_over_limit","propagation_crosses_candidate_cut"}
    assert r[4]["reasons"]==["anchor_fit_quality_rejected"]
    assert r[5]["accepted"] # backward propagation within the same shot is allowed
    with pytest.raises(ValueError,match="cut frame"):
        calibration_screen(cal,[0,40,80,120,160,200,240],[7])


def test_only_drop_points_or_break_continuity():
    f=[{"frame_index":i,"t_ms":i*40,"players":[{"player_id":"A01","team_id":"A",
        "x":float(i),"y":12.3,"break_before":i==0}],"ball":None} for i in range(5)]
    tracking={"frames":f}
    rows=[{"frame_index":i,"t_ms":i*40,"accepted":i!=1} for i in range(5)]
    candidate,extra=screen_tracking(tracking,rows,{4})
    assert rows[1]["rejected_player_count"]==1
    assert len(candidate["frames"])==5 and len(f[1]["players"])==1
    assert candidate["frames"][1]["players"]==[]
    assert candidate["frames"][2]["players"][0]["break_before"] is True
    assert candidate["frames"][4]["players"][0]["break_before"] is True
    assert extra==2
    assert observation_summary(candidate["frames"])["player_observations"]==4
    assert observation_summary(candidate["frames"])["track_breaks"]==3
    for i in (0,2,3,4):
        p=candidate["frames"][i]["players"][0]
        assert p["x"]==f[i]["players"][0]["x"] and p["y"]==12.3 and p["player_id"]=="A01"


def test_pixel_ball_is_not_court_ball():
    ball=[{"frame":0,"status":"observed","xy":[80,120],"conf":.8},
          {"frame":1,"status":"interpolated","xy":[81,122]},
          {"frame":2,"status":"missing","xy":None},
          {"frame":3,"status":"observed","xy":[900,122]}]
    r=pixel_ball_observations(ball,[0,33,67,100],608,1080,"a"*64)
    assert r["coordinate_system"]=="encoded_frame_pixels_top_left"
    assert r["observations"]==[{"frame_index":0,"t_ms":0,"x_px":80,"y_px":120,"detector_confidence":.8}]
    assert r["excluded_status_counts"]=={"interpolated":1,"missing":1,"invalid_observed_xy":1}
    with pytest.raises(ValueError,match="cover every frame"):
        pixel_ball_observations(ball[:3],[0,33,67,100],608,1080,"a"*64)


def test_actual_i4a_run():
    supplied=os.environ.get("VIDEO_I4A_RUN")
    if not supplied:
        pytest.skip("Set VIDEO_I4A_RUN to the local I4A candidate directory")
    root=Path(supplied)
    read=lambda f:json.loads(Path(f).read_text(encoding="utf-8-sig"))
    r=read(root/"run_manifest.json")
    assert r["phase"]=="I4A" and r["status"]=="passed"
    assert sha256_file(root/"quality_report.json")==r["report_sha256"]
    assert sha256_file(root/"ball_image_observations.json")==r["ball_image_sha256"]
    assert sha256_file(root/"candidate_tracking.json")==r["candidate_tracking_sha256"]
    assert sha256_file(root/r["clip_path"])==r["clip_sha256"]
    report=read(root/"quality_report.json")
    original=Path(r["source_i3_run"])/"pipeline/tracking.json"
    assert sha256_file(original)==r["baseline_tracking_sha256"]
    base=read(original)
    candidate=read(root/"candidate_tracking.json")
    clip=read(root/r["clip_path"])
    assert observation_summary(base["frames"])==r["baseline"]==report["baseline"]
    assert observation_summary(candidate["frames"])==r["candidate"]==report["candidate"]
    assert r["baseline"]["frames"]==r["candidate"]["frames"]==len(clip["frames"])
    assert 0<r["candidate"]["player_observations"]<=r["baseline"]["player_observations"]
    assert clip["provenance"]["video_sha256"]==r["video_sha256"]
    assert clip["quality"]["screening"]["report_sha256"]==r["report_sha256"]
    assert clip["quality"]["summary"]["player_observations"]==r["candidate"]["player_observations"]
    cuts=set(report["candidate_cut_indices"])
    last={}
    for i,(before,after,final,row) in enumerate(zip(base["frames"],candidate["frames"],clip["frames"],report["per_frame"],strict=True)):
        assert before["frame_index"]==after["frame_index"]==final["frame_index"]==i
        assert before["t_ms"]==after["t_ms"]==final["t_ms"] and final["ball"] is None
        if not row["accepted"]:
            assert after["players"]==[]
        orig={p["player_id"]:p for p in before["players"]}
        assert len(after["players"])==len(final["players"])
        for p,q in zip(after["players"],final["players"],strict=True):
            original=orig[p["player_id"]]
            assert all(p[k]==original[k]==q[k] for k in ("player_id","team_id","x","y"))
            assert p["break_before"]==q["break_before"]
            if original["break_before"] or last.get(p["player_id"])!=i-1 or i in cuts:
                assert p["break_before"]
            last[p["player_id"]]=i
