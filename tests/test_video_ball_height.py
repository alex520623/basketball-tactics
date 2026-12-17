"""Synthetic camera geometry and operator-run actual segment regression."""
import math
import os
from pathlib import Path

import numpy as np
import pytest

from basketball_tactics.video_ball_height import (
    SCALE, estimate_camera, height_candidates, ground_xy_unbounded, build_verified_sweep,
)
from basketball_tactics.video_ball_projection import build_verified_proxy
from basketball_tactics.video_full_roster import sha,json_bytes


def synthetic():
    width,height=854,480
    C=np.array([47.,-45.,30.])
    forward=np.array([47.,25.,0.])-C
    forward/=np.linalg.norm(forward)
    right=np.cross(forward,[0.,0.,1.]);right/=np.linalg.norm(right)
    down=np.cross(forward,right)
    R=np.vstack([right,down,forward])
    t=-R@C
    K=np.array([[730.,0.,width/2],[0.,730.,height/2],[0.,0.,1.]])
    G=K@np.column_stack([R[:,0],R[:,1],t])
    H=SCALE@np.linalg.inv(G)
    return width,height,C,K,R,t,H.tolist()


def test_height_corrects_outside_projection_of_airborne_ball():
    w,h,C,K,R,t,H=synthetic()
    # Camera is on the negative-y sideline. The ball is above the far part
    # of the court. Its zero-height line of sight hits beyond the baseline.
    xyz=np.array([45.,43.,10.])
    p=K@(R@xyz+t);px=(p[:2]/p[2]).tolist()
    ground=ground_xy_unbounded(H,px)
    assert ground[1]>50
    cam,reason,diag=estimate_camera(H,w,h)
    assert reason is None and cam is not None,diag
    assert math.dist(cam["C"],C)<1.5
    options,reason=height_candidates(cam,px,w,h)
    by={p["z_ft"]:p for p in options}
    assert not by[0]["usable"]
    assert by[10]["usable"]
    assert math.dist(by[10]["xy_ft"],xyz[:2])<1.5
    assert math.dist(by[0]["xy_ft"],ground)<1e-7
    assert by[10]["pixel_self_fit_error"]<4.


def test_focal_sign_and_homogeneous_scaling_invariance():
    w,h,C,K,R,t,H=synthetic()
    original,reason,_=estimate_camera(H,w,h)
    assert reason is None
    alt,reason,_=estimate_camera((-7.3*np.array(H)).tolist(),w,h)
    assert reason is None
    assert np.allclose(original["C"],alt["C"],atol=1e-7)


def test_invalid_or_degenerate_homography_rejected():
    cam,reason,_=estimate_camera([[0,0,0],[0,0,0],[0,0,0]],854,480)
    assert cam is None and reason=="invalid_h"
    # Orthographic fronto-parallel mapping supplies no focal constraint.
    cam,reason,_=estimate_camera(np.eye(3).tolist(),854,480)
    assert cam is None and reason in {"focal_at_search_boundary","focal_ambiguous","nonmetric_homography"}


def test_actual_segment_regression():
    path=os.environ.get("VIDEO_I10R8B_SEGMENT")
    if not path:pytest.skip("Operator supplies accepted full-video I5B root")
    root=Path(path)
    before=(root/"import_manifest.json").read_bytes()
    old=build_verified_proxy(root)
    d,_=build_verified_sweep(root)
    assert d["r5_sha256"]==sha(json_bytes(old))
    if old["clip_id"]=="video-segment-y-rbAhT_o--jQ-8000-14000":
        assert d["r5_sha256"]=="e84b520b0b1fd803d96a792560a02bd9ee4df22dc6999ed7128b1cbae9cc1e16"
        assert d["r7_sha256"]=="e5a26c27f52142d23c35b8a499289b049361d0aa265a8272ecac1fdcb1d308d8"
        assert d["summary"]["r5_outside_court_raw_observations"]==35
        assert d["summary"]["r5_supported_frames"]==112
    assert d["summary"]["frames"]==len(old["frames"])
    for f,g in zip(d["frames"],old["frames"],strict=True):
        assert f["players"]==g["players"] and f["r5_ball"]==g["ball"]
        assert f["t_ms"]==g["t_ms"] and f["shot_id"]==g["shot_id"]
        for p in f["height_candidates"]:
            if p["usable"]:
                assert p["positive_depth"] and p["in_court"]
                assert 0<=p["xy_ft"][0]<=94 and 0<=p["xy_ft"][1]<=50
        assert f["usable_height_options_ft"]==[p["z_ft"] for p in f["height_candidates"] if p["usable"]]
    assert sum(bool(f["usable_height_options_ft"]) for f in d["frames"])==d["summary"]["frames_with_usable_height_option"]
    assert d["summary"]["selected_height_frames"]==0 and d["summary"]["ball_observed_frames"]==0
    assert (root/"import_manifest.json").read_bytes()==before
