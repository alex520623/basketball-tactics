"""I10R8B: height-sweep geometric diagnostics, not a selected 3-D ball track."""
from __future__ import annotations
import argparse
from collections import Counter
import html
import json
import math
from pathlib import Path

import numpy as np

from basketball_tactics.video_ball_image_track import build_image_track
from basketball_tactics.video_ball_projection import build_verified_proxy
from basketball_tactics.video_full_roster import json_bytes, sha
from basketball_tactics.video_quality import _read_valid_i3, require, valid_h
from basketball_tactics.video_tracking_export import COURT_LENGTH_CM, COURT_WIDTH_CM, load_json
from basketball_tactics.shorts_source import is_segment

VERSION="video-ball-height-sweep-1.0.0"
HEIGHTS=tuple(range(0,21))
R5_SUPPORTED={"ball_plane_projection","ball_linear_interpolation"}
# Provisional engineering gates; not calibrated confidence or accuracy thresholds.
FOCAL_MIN_WIDTH=.35
FOCAL_MAX_WIDTH=5.
MAX_ORTHO=.12
MAX_LOG_SCALE=.12
MAX_FOCAL_AMBIGUITY_RATIO=2.5
MIN_CAMERA_HEIGHT=5.
MAX_CAMERA_HEIGHT=150.
SCALE=np.diag([COURT_LENGTH_CM/94,COURT_WIDTH_CM/50,1.])


def dehom(v):
    v=np.asarray(v,dtype=float)
    if not np.isfinite(v).all() or abs(v[2])<=1e-10*max(1e-15,float(np.max(np.abs(v)))):
        return None
    return v[:2]/v[2]


def on_court(xy):
    return xy is not None and 0<=xy[0]<=94 and 0<=xy[1]<=50


def visible_ground_samples(H,width,height):
    # Samples are derived from H, *not* independent court landmarks.
    samples=[]
    for u in np.linspace(.05*width,.95*width,13):
        for v in np.linspace(.05*height,.95*height,9):
            q=dehom(H@np.array([u,v,1.]))
            if on_court(q):
                samples.append((q,np.array([u,v])))
    return samples


def estimate_camera(h,width,height):
    """Approximate camera under centered principal point, no distortion/skew,
    square pixels; reject poorly constrained/nonphysical solutions.

    Height is chosen positive on the camera-facing side of the court plane.
    The court X/Y orientation itself may be mirrored by the legacy calibration.
    """
    if not valid_h(h):return None,"invalid_h",{}
    H=np.linalg.solve(SCALE,np.array(h,dtype=float))
    H/=np.max(np.abs(H))
    try:
        G=np.linalg.inv(H)
    except np.linalg.LinAlgError:
        return None,"singular_h",{}
    G/=np.max(np.abs(G))
    cx,cy=width/2,height/2
    def focal_score(f):
        K=np.array([[f,0,cx],[0,f,cy],[0,0,1.]])
        B=np.linalg.solve(K,G)
        a,b=B[:,0],B[:,1]
        na,nb=np.linalg.norm(a),np.linalg.norm(b)
        if min(na,nb)<1e-14:return (math.inf,math.inf,math.inf)
        ortho=abs(float(a@b/(na*nb)))
        ratio=abs(math.log(na/nb))
        return (math.hypot(ortho,ratio),ortho,ratio)
    # Log-spaced objective, independent of arbitrary H matrix scale.
    grid=np.geomspace(width*FOCAL_MIN_WIDTH,width*FOCAL_MAX_WIDTH,181)
    scores=[focal_score(f) for f in grid]
    k=min(range(len(grid)),key=lambda i:scores[i][0])
    f=float(grid[k]);score,orth,ratio=scores[k]
    if not math.isfinite(score):return None,"invalid_focal_objective",{}
    close=[float(v) for v,s in zip(grid,scores) if s[0]<=score+.015]
    diagnostics={"focal_px":f,"orthogonality_residual":orth,"log_axis_scale_ratio":ratio,
                 "focal_near_optimal_span_px":[min(close),max(close)],
                 "focal_span_ratio":max(close)/min(close)}
    if k in (0,len(grid)-1):return None,"focal_at_search_boundary",diagnostics
    if orth>MAX_ORTHO or ratio>MAX_LOG_SCALE:return None,"nonmetric_homography",diagnostics
    if diagnostics["focal_span_ratio"]>MAX_FOCAL_AMBIGUITY_RATIO:
        return None,"focal_ambiguous",diagnostics
    K=np.array([[f,0,cx],[0,f,cy],[0,0,1.]])
    B=np.linalg.solve(K,G)
    scale=2/(np.linalg.norm(B[:,0])+np.linalg.norm(B[:,1]))
    samples=visible_ground_samples(H,width,height)
    diagnostics["visible_ground_grid_samples"]=len(samples)
    if len(samples)<8:return None,"insufficient_visible_ground_grid",diagnostics
    # Homography sign is arbitrary: choose the sign in front of the camera.
    for sign in (1.,-1.):
        b=sign*scale*B
        r1,r2=b[:,0],b[:,1]
        mat=np.column_stack((r1,r2,np.cross(r1,r2)))
        U,_,Vt=np.linalg.svd(mat)
        D=np.eye(3);D[2,2]=np.linalg.det(U@Vt)
        R=U@D@Vt
        t=b[:,2]
        C=-R.T@t
        if C[2]<0:
            # Vertical coordinate is defined as height on the camera side.
            # This can make the court/world convention left-handed.
            R[:,2]*=-1
            C=-R.T@t
        if not np.isfinite(C).all():continue
        if C[2]<MIN_CAMERA_HEIGHT or C[2]>MAX_CAMERA_HEIGHT or abs(C[0]-47)>250 or abs(C[1]-25)>250:continue
        errors=[]
        for q,p in samples:
            v=R@np.array([q[0],q[1],0.])+t
            if v[2]<=1e-8:break
            p2=dehom(K@v)
            if p2 is None:break
            errors.append(float(np.linalg.norm(p2-p)))
        if len(errors)!=len(samples):continue
        med=float(np.median(errors));p90=float(np.percentile(errors,90))
        diagnostics.update(camera_center_ft=C.tolist(),ground_self_fit_median_px=med,ground_self_fit_p90_px=p90)
        diag=math.hypot(width,height)
        if med>max(3.,.015*diag) or p90>max(7.,.04*diag):
            return None,"pose_does_not_reproduce_h",diagnostics
        return {"K":K,"R":R,"t":t,"C":C,"H":H,"G":G},None,diagnostics
    return None,"no_plausible_camera_pose",diagnostics


def ground_xy_unbounded(h,xy):
    """Exact legacy plane projection, not clipped to the court."""
    if not valid_h(h):return None
    H=np.linalg.solve(SCALE,np.array(h,dtype=float))
    return dehom(H@np.array([*xy,1.]))


def height_candidates(camera,xy,width,height):
    """Ray intersects planes at each hypothetical z. Preserve original H at z=0.
    A candidate is usable only if positive depth, in court, and it reprojects
    close to the supplied image center under the approximate camera.
    """
    g=dehom(camera["H"]@np.array([*xy,1.]))
    if g is None:return [],"projection_near_horizon"
    C=camera["C"]
    results=[]
    max_err=max(4.,.02*math.hypot(width,height))
    for z in HEIGHTS:
        q=g+(z/C[2])*(C[:2]-g)
        xyz=np.array([q[0],q[1],z])
        v=camera["R"]@xyz+camera["t"]
        if not np.isfinite(v).all() or abs(v[2])<1e-8:continue
        p=dehom(camera["K"]@v)
        if p is None:continue
        err=float(np.linalg.norm(p-np.asarray(xy)))
        foot=dehom(camera["G"]@np.array([*q,1.]))
        if not np.isfinite(q).all() or not math.isfinite(err):continue
        results.append({"z_ft":z,"xy_ft":q.tolist(),"ground_image_xy_px":None if foot is None else foot.tolist(),
                        "positive_depth":bool(v[2]>0),"in_court":bool(on_court(q)),
                        "pixel_self_fit_error":err,
                        "usable":bool(v[2]>0 and on_court(q) and err<=max_err)})
    return results,None


def build_sweep(proxy,image,calib,screen):
    require(proxy["kind"]=="video-ball-plane-proxy-1.0.0" and proxy["policy"]["accuracy_validated"] is False,
            "R5 input mismatch")
    require(image["kind"]=="ball-image-rts-1.0.0" and image["r5_sha256"]==sha(json_bytes(proxy)),
            "R7 input mismatch")
    width,height=image["image_width"],image["image_height"]
    frames=proxy["frames"];n=len(frames)
    require(n>0 and n==len(image["frames"])==len(screen),"timeline mismatch")
    output=[];reasons=Counter();outside=0;outside_feasible=0;outside_camera=0;usable_count=0;camera_count=0
    for i,(f,g,s) in enumerate(zip(frames,image["frames"],screen,strict=True)):
        require(f["frame_index"]==g["frame_index"]==s["frame_index"]==i and f["t_ms"]==g["t_ms"]==s["t_ms"]
                and f["shot_id"]==g["shot_id"] and len(f["players"])==10,"frame mismatch")
        h=calib.get(str(i),{}).get("H")
        cam,reason,diag=(estimate_camera(h,width,height) if s["accepted"] and s["homography_present_valid"]
                         else (None,"calibration_screen_rejected",{}))
        camera_count+=cam is not None
        xy=g["filtered_image_xy_px"]
        is_outside=g["r5_rejection_reason"]=="projection_outside_court"
        outside+=is_outside;outside_camera+=bool(is_outside and cam is not None)
        candidates=[];candidate_reason=None
        if xy is not None:
            require(len(xy)==2 and all(math.isfinite(v) for v in xy) and 0<=xy[0]<width and 0<=xy[1]<height,
                    "invalid RTS coordinate")
        if cam is not None and xy is not None:
            candidates,candidate_reason=height_candidates(cam,xy,width,height)
        reason=reason or candidate_reason or ("no_image_track" if xy is None else None)
        usable=[v["z_ft"] for v in candidates if v["usable"]]
        if not usable and reason is None:reason="no_in_court_height_candidate"
        reasons[reason or "height_candidates_available"]+=1
        usable_count+=bool(usable)
        outside_feasible+=bool(is_outside and usable)
        plane=ground_xy_unbounded(h,xy) if xy is not None and s["accepted"] else None
        output.append({"frame_index":i,"t_ms":f["t_ms"],"shot_id":f["shot_id"],"players":f["players"],
                       "r5_ball":f["ball"],"raw_image_xy_px":g["raw_image_xy_px"],"rts_image_xy_px":xy,
                       "r5_rejection_reason":g["r5_rejection_reason"],"image_source":g["position_source"],
                       "camera_status":"candidate" if cam is not None else "rejected","camera":diag,
                       "unbounded_plane_xy_ft":None if plane is None else plane.tolist(),
                       "height_candidates":candidates,"usable_height_options_ft":usable,"decision":reason or "height_candidates_available"})
    return {"kind":VERSION,"scope":"unselected_height_hypotheses_not_ball_truth_or_tactical_evidence",
            "clip_id":proxy["clip_id"],"source_hashes":proxy["source_hashes"],"coordinate_system":proxy["coordinate_system"],
            "r5_sha256":sha(json_bytes(proxy)),"r7_sha256":sha(json_bytes(image)),
            "image_width":width,"image_height":height,
            "policy":{"accuracy_validated":False,"use_for_tactical_evidence":False,"height_selected":False,
                      "principal_point":"image_center","square_pixels":True,"zero_skew_and_distortion_assumed":True,
                      "focal_search_width_ratio":[FOCAL_MIN_WIDTH,FOCAL_MAX_WIDTH],
                      "height_grid_ft":list(HEIGHTS),"camera_height_gate_ft":[MIN_CAMERA_HEIGHT,MAX_CAMERA_HEIGHT],
                      "pose_fit":"self_consistency_with_H_not_independent_validation"},
            "summary":{"frames":n,"camera_candidate_frames":camera_count,"image_track_frames":sum(f["rts_image_xy_px"] is not None for f in output),
                       "r5_supported_frames":sum(f["r5_ball"]["position_source"] in R5_SUPPORTED for f in output),
                       "r5_outside_court_raw_observations":outside,"outside_with_camera_candidate":outside_camera,
                       "outside_with_usable_height_option":outside_feasible,"frames_with_usable_height_option":usable_count,
                       "ball_observed_frames":0,"selected_height_frames":0,"accuracy_validated":False,"decisions":dict(reasons)},
            "frames":output}


def build_verified_sweep(root):
    from basketball_tactics.web_import import verify_result, verified_bytes
    root=Path(root).resolve(strict=True)
    receipt,_=verify_result(root)
    require(is_segment(receipt["source"]),"full-video segment required")
    i3=Path(receipt["i3_run"]).resolve(strict=True)
    outer,_,raw,_=_read_valid_i3(i3)
    proxy=build_verified_proxy(root)
    quality=json.loads(verified_bytes(root,receipt["outputs"]["quality_report"],"screened/quality_report.json"))
    pixels=json.loads(verified_bytes(root,receipt["outputs"]["ball_image_observations"],"screened/ball_image_observations.json"))
    image=build_image_track(proxy,pixels["width"],pixels["height"])
    doc=build_sweep(proxy,image,load_json(raw/"calib.json"),quality["per_frame"])
    video=(i3/outer["video_filename"]).resolve()
    require(video.is_relative_to(i3) and outer["video_sha256"]==receipt["video_sha256"],"invalid segment video")
    return doc,video


def main(argv=None):
    p=argparse.ArgumentParser()
    for opt in ("i5b-root","out","summary-out","review-out"):p.add_argument("--"+opt,required=True)
    args=p.parse_args(argv)
    root=Path(args.i5b_root).resolve(strict=True)
    files=[Path(v).resolve() for v in (args.out,args.summary_out,args.review_out)]
    require(len(set(files))==3 and all(not f.exists() and not f.is_relative_to(root) for f in files),"fresh outputs outside input required")
    doc,video=build_verified_sweep(root)
    raw=json_bytes(doc)
    with files[0].open("xb") as f:f.write(raw)
    summary={"kind":VERSION,"clip_id":doc["clip_id"],"sha256":sha(raw),"r5_sha256":doc["r5_sha256"],"r7_sha256":doc["r7_sha256"],
             "summary":doc["summary"],"segment_video_path":str(video),"segment_video_exists":video.is_file()}
    with files[1].open("x",encoding="utf-8") as f:json.dump(summary,f,ensure_ascii=False,allow_nan=False,indent=2)
    template=Path(__file__).with_name("video_ball_height_review.html").read_text(encoding="utf-8")
    serial=json.dumps(doc,ensure_ascii=False,allow_nan=False,separators=(",",":")).replace("<","\\u003c")
    with files[2].open("x",encoding="utf-8") as f:f.write(template.replace("__VIDEO_PATH__",html.escape(str(video))).replace("__CANDIDATE_JSON__",serial))
    print(json.dumps(summary,ensure_ascii=False,allow_nan=False,indent=2))

if __name__=="__main__":main()
