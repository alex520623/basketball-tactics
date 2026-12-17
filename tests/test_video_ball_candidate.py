"""I10R8A offline synthetic validation and accepted-segment regression."""
from copy import deepcopy
import os
from pathlib import Path

import pytest
from basketball_tactics.video_ball_candidate import (
    build_candidate, build_verified_candidate, player_candidate,
    SUPPORTED, NEW_SUPPORTED, R5_SUPPORTED,
)
from basketball_tactics.video_ball_projection import build_verified_proxy
from basketball_tactics.video_full_roster import json_bytes, sha

H=[[2865/940,0.,0.],[0.,1524/500,-1524/5],[0.,0.,1.]]


def players():
    return [{"player_id":f"{team}{j:02}", "team_id":team,
             "position_source":"observed" if team=="A" and j==1 else "forward_fill",
             "x":20. if j==1 else 50.+j, "y":7. if j==1 else 20.+j}
            for team in "AB" for j in range(1,6)]


def ball(src,x=20.,y=7.):
    return {"x":x,"y":y,"z":None,"position_source":src,"break_before":True}


def fixture():
    # First 2 supported by R5, next 3 are valid RTS plane candidates,
    # next 3 image points are out of court but close to a matching visible box.
    # Final 2 contain no image track (new shot).
    n=10
    box=[184.,85.,216.,170.,.9]
    fr=[]; ir=[]; det=[]; screen=[]
    for i in range(n):
        shot=1 if i<8 else 2
        t=100*i
        src="ball_plane_projection" if i==0 else "ball_linear_interpolation" if i==1 else "ball_forward_hold" if i<8 else "hypothetical_ball"
        fr.append({"frame_index":i,"t_ms":t,"shot_id":shot,"players":players(),"ball":ball(src)})
        xy=[200.,170.] if i<5 else [200.,90.] if i<8 else None
        ir.append({"frame_index":i,"t_ms":t,"shot_id":shot,"filtered_image_xy_px":xy,
                   "raw_image_xy_px":xy,"position_source":"rts_at_measurement" if xy else "missing",
                   "selected_image_anchor":xy is not None,"chain_id":1 if xy else None,
                   "r5_rejection_reason":"projection_outside_court" if 5<=i<8 else None})
        det.append({"frame":i,"persons":[box]})
        screen.append({"frame_index":i,"t_ms":t,"accepted":True,"homography_present_valid":True})
    p={"kind":"video-ball-plane-proxy-1.0.0","policy":{"accuracy_validated":False},
       "clip_id":"fixture","source_hashes":{},"coordinate_system":{"unit":"ft"},
       "frames":fr,"shots":[{"shot_id":1,"start_frame_index":0,"end_frame_index":7},
                             {"shot_id":2,"start_frame_index":8,"end_frame_index":9}]}
    im={"kind":"ball-image-rts-1.0.0","r5_sha256":sha(json_bytes(p)),"frames":ir,
        "image_width":854,"image_height":600}
    cal={str(i):{"H":H} for i in range(n)}
    return p,im,cal,screen,det


def test_two_recovery_sources_preserve_r5_and_shots():
    args=fixture();before=deepcopy(args)
    d=build_candidate(*args)
    assert args==before
    assert [f["ball"]["position_source"] for f in d["frames"]]==[
        "ball_plane_projection","ball_linear_interpolation",
        *["rts_plane_candidate"]*3,*["player_nearby_candidate"]*3,
        *["r8_center_placeholder"]*2]
    assert d["summary"]["r8_candidate_frames"]==6
    assert d["summary"]["r8_recovered_outside_court_candidates"]==3
    assert d["summary"]["r5_supported_frames"]==2
    assert d["summary"]["ball_observed_frames"]==0
    assert d["frames"][8]["ball"]["break_before"]
    assert d["frames"][5]["ball"]["nearby_slot_id"]=="A01"
    assert all(f["players"]==g["players"] for f,g in zip(d["frames"],args[0]["frames"]))


def test_person_ambiguity_and_unobserved_slot_never_snapped():
    box=[184.,85.,216.,170.,.9]
    value,reason=player_candidate((200.,90.),[box,box],players(),H,854,600)
    assert value is None and reason=="ambiguous_person_boxes"
    pp=players()
    pp[0]["position_source"]="backward_fill"
    value,reason=player_candidate((200.,90.),[box],pp,H,854,600)
    assert value is None and reason=="no_observed_slot_matches_person"
    pp=players()
    pp[1].update(x=20.3,y=7.,position_source="observed")
    value,reason=player_candidate((200.,90.),[box],pp,H,854,600)
    assert value is None and reason=="ambiguous_observed_slots"


def test_run_with_missing_support_does_not_accept_singleton():
    p,im,cal,s,det=fixture()
    s[6]["accepted"]=False
    d=build_candidate(p,im,cal,s,det)
    assert all(d["frames"][i]["ball"]["position_source"] not in NEW_SUPPORTED for i in (5,6,7))
    assert d["audit"][6]["decision"]=="calibration_screen_rejected"


def test_nearby_r5_conflict_rejects_candidate_run():
    p,im,cal,s,det=fixture()
    for i in (2,3,4):
        im["frames"][i]["filtered_image_xy_px"]=[600.,300.]
    d=build_candidate(p,im,cal,s,det)
    assert d["audit"][2]["decision"]=="conflict_with_nearby_r5"
    assert all(d["frames"][i]["ball"]["position_source"] not in NEW_SUPPORTED for i in (2,3,4))


def test_mismatched_sidecar_refused():
    p,im,cal,s,det=fixture()
    im["r5_sha256"]="0"*64
    with pytest.raises(ValueError):build_candidate(p,im,cal,s,det)


def test_actual_segment_regression():
    value=os.environ.get("VIDEO_I10R8A_SEGMENT")
    if not value:pytest.skip("Operator supplies accepted full-video I5B root")
    root=Path(value)
    before=(root/"import_manifest.json").read_bytes()
    old=build_verified_proxy(root)
    doc,_=build_verified_candidate(root)
    assert doc["r5_sha256"]==sha(json_bytes(old))
    if old["clip_id"]=="video-segment-y-rbAhT_o--jQ-8000-14000":
        assert doc["r5_sha256"]=="e84b520b0b1fd803d96a792560a02bd9ee4df22dc6999ed7128b1cbae9cc1e16"
        assert doc["summary"]["r5_supported_frames"]==112
    assert len(doc["frames"])==len(old["frames"])
    for f,g in zip(doc["frames"],old["frames"],strict=True):
        assert f["players"]==g["players"] and f["r5_ball"]==g["ball"]
        b=f["ball"];orig=g["ball"]
        assert 0<=b["x"]<=94 and 0<=b["y"]<=50 and b["z"] is None
        if orig["position_source"] in R5_SUPPORTED:
            assert (b["x"],b["y"],b["position_source"])==(orig["x"],orig["y"],orig["position_source"])
    assert doc["summary"]["r8_supported_or_candidate_frames"]==sum(f["ball"]["position_source"] in SUPPORTED for f in doc["frames"])
    assert doc["summary"]["ball_observed_frames"]==0
    assert (root/"import_manifest.json").read_bytes()==before
