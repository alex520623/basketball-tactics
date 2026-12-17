from copy import deepcopy
import os
from pathlib import Path
import pytest

from basketball_tactics.video_ball_projection import (
    build_proxy, build_verified_proxy, project_ball, VERSION, SOURCES,
)
from basketball_tactics.video_full_roster import json_bytes, sha, build_verified_document

# Matrices mapping pixels to centimeters, no real video/position truth claimed.
H=[[28.65,0,0],[0,15.24,0],[0,0,1]]
VIDEO="b"*64


def fixture(times=(0,100,170,300,400),observations=((1,20,30,.8),(3,24,30,.9)),
            rejected=(),cuts=()):
    frames=[]
    starts=[0,*cuts];ends=[i-1 for i in starts[1:]]+[len(times)-1]
    shots=[]
    for s,(a,b) in enumerate(zip(starts,ends),1):
        shots.append({"shot_id":s,"start_frame_index":a,"end_frame_index":b})
        for i in range(a,b+1):
            frames.append({"frame_index":i,"t_ms":times[i],"shot_id":s,
                           "players":[{"player_id":t+str(j),"x":j,"y":j} for t in "AB" for j in range(5)],
                           "ball":{"x":47,"y":25,"position_source":"hypothetical_ball"},
                           "ball_status":"unobserved_display_placeholder"})
    base={"kind":"video-full-roster-display-1.0.0","scope":"display_only_not_tactical_evidence",
          "clip_id":"video-test","policy":{"use_for_tactical_evidence":False,"accuracy_validated":False},
          "source_hashes":{"video_sha256":VIDEO},
          "frames":frames,"shots":shots,"summary":{"frame_count":len(times),"numeric_ball_frames":len(times)}}
    rows=[{"frame_index":i,"t_ms":t,"accepted":i not in rejected,
           "homography_present_valid":True,"calibration_source":"fit"} for i,t in enumerate(times)]
    pixel={"coordinate_system":"encoded_frame_pixels_top_left","status":"observed_only_image_space_not_court_position",
           "video_sha256":VIDEO,"width":100,"height":100,
           "observations":[{"frame_index":i,"t_ms":times[i],"x_px":x,"y_px":y,"detector_confidence":c}
                            for i,x,y,c in observations]}
    return base,pixel,{str(i):{"H":deepcopy(H)} for i in range(len(times))},rows


def run(**kw):
    args=fixture(**kw);before=deepcopy(args)
    r=build_proxy(*args)
    assert args==before
    assert r["kind"]==VERSION
    assert r["base_full_roster_sha256"]==sha(json_bytes(args[0]))
    assert all(a["players"]==b["players"] for a,b in zip(r["frames"],args[0]["frames"]))
    assert r["policy"]["use_for_tactical_evidence"] is False
    assert r["summary"]["ball_observed_frames"]==0
    assert r["summary"]["fully_positioned_10plus1_frames"]==len(r["frames"])
    for f in r["frames"]:
        p=f["ball"]
        assert p["z"] is None and 0<=p["x"]<=94 and 0<=p["y"]<=50
        assert p["position_source"] in SOURCES and p["accuracy_validated"] is False
    return r


def test_apply_image_to_cm_h_not_inverse_and_scale_invariant():
    xy,err=project_ball(50,50,H)
    assert err is None and xy==(47.,25.)
    assert project_ball(50,50,[[v*-7 for v in row] for row in H])==(xy,None)
    assert project_ball(101,50,H)[1]=="projection_outside_court"
    assert project_ball(10,50,[[1,0,0],[0,1,0],[.1,0,-1]])[1]=="projection_near_horizon"
    assert project_ball(10,10,[[1,0,0],[1,0,0],[0,0,1]])[1]=="invalid_h_or_pixel"


def test_interpolation_and_endpoint_holds_actual_timestamps():
    r=run()
    p=[f["ball"] for f in r["frames"]]
    assert [v["position_source"] for v in p]==["ball_backward_hold","ball_plane_projection",
        "ball_linear_interpolation","ball_plane_projection","ball_forward_hold"]
    assert p[0]["x"]==p[1]["x"]
    assert p[2]["x"]==pytest.approx(18.8+(22.56-18.8)*.35)
    assert p[2]["y"]==15
    assert [a["frame_index"] for a in p[2]["anchor_refs"]]==[1,3]
    assert p[4]["x"]==p[3]["x"]
    assert p[0]["break_before"] and p[1]["break_before"] and not p[2]["break_before"] and not p[3]["break_before"]
    assert r["ball_diagnostics"]["selected_proxy_anchors"]==2


def test_reject_large_speed_outlier_keep_two_consistent_anchors():
    r=run(times=(0,100,200,300,400),observations=((0,10,20,.8),(1,95,90,.99),(2,12,20,.7)))
    audit=r["ball_image_audit"]
    assert [x["status"] for x in audit]==["selected_proxy_anchor","rejected","selected_proxy_anchor"]
    assert audit[1]["rejection_reason"]=="temporal_inconsistent_or_unconfirmed"
    assert r["frames"][1]["ball"]["position_source"]=="ball_linear_interpolation"


def test_long_unlinked_gap_holds_with_break_not_interpolation():
    r=run(times=(0,100,400,700,800,900),observations=((0,10,20,.8),(1,11,20,.8),(4,70,20,.9),(5,71,20,.9)))
    assert r["ball_diagnostics"]["coherent_chains"]==2
    assert [r["frames"][i]["ball"]["position_source"] for i in (2,3)]==["ball_blocked_gap_hold"]*2
    assert all(r["frames"][i]["ball"]["break_before"] for i in (2,3,4))


def test_cut_no_borrow_from_previous_shot():
    r=run(times=(0,100,200,300),observations=((0,10,20,.8),(1,11,20,.8)),cuts=(2,))
    assert all(f["ball"]["position_source"]=="hypothetical_ball" for f in r["frames"][2:])


def test_rejected_calibration_low_confidence_and_isolate_fallback():
    r=run(observations=((0,10,20,.1),(1,11,20,.8),(2,12,20,.8)),rejected=(1,))
    assert r["ball_diagnostics"]["selected_proxy_anchors"]==0
    assert r["ball_diagnostics"]["rejection_reasons"]=={
        "detector_confidence_below_gate_or_unknown":1,"calibration_screen_rejected":1,
        "temporal_inconsistent_or_unconfirmed":1}
    assert all(f["ball"]["position_source"]=="hypothetical_ball" for f in r["frames"])


def test_empty_and_invalid_source_not_confused_with_observations():
    r=run(observations=())
    assert r["summary"]["placeholder_ball_frames"]==5
    a,p,h,q=fixture()
    p["video_sha256"]="a"*64
    with pytest.raises(ValueError):build_proxy(a,p,h,q)
    a,p,h,q=fixture()
    p["observations"].append(deepcopy(p["observations"][0]))
    with pytest.raises(ValueError):build_proxy(a,p,h,q)


def test_real_verified_segment():
    root=os.environ.get("VIDEO_I10R5_SEGMENT")
    if not root:
        pytest.fail("Runner must supply full-video segment")
    root=Path(root)
    before=(root/"import_manifest.json").read_bytes()
    d=build_verified_proxy(root)
    base=build_verified_document(root)
    assert d["base_full_roster_sha256"]==sha(json_bytes(base))
    assert (root/"import_manifest.json").read_bytes()==before
    assert len(d["frames"])==len(base["frames"])
    assert all(f["players"]==g["players"] for f,g in zip(d["frames"],base["frames"]))
    assert d["ball_diagnostics"]["pixel_observations"]==d["ball_diagnostics"]["selected_proxy_anchors"]+d["ball_diagnostics"]["rejected_pixel_observations"]
    assert sum(d["summary"]["ball_position_source_counts"].values())==len(d["frames"])
    assert d["summary"]["ball_observed_frames"]==0
    assert d["policy"]["use_for_tactical_evidence"] is False
    # No minimum anchor rate: a result with no trustworthy chain must be
    # reported as zero and held for review, not pass through as accuracy.
