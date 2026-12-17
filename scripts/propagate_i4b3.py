"""Clip-specific I4B3: static floor-feature motion from an annotated anchor.
The output is quarantined experimental evidence, never the production replay.
"""
from __future__ import annotations
import argparse
from collections import Counter
from pathlib import Path
import math

from scripts.export_i4b_review import read, sha, require, write, banner, save_jpg, verify_source
from scripts.calibrate_i4b2 import metrics, oriented_prior, draw_lines

LIMITS={"min_features":25,"min_inlier_ratio":0.65,"ransac_px":2.5,
        "max_median_residual_px":1.5,"max_forward_backward_px":1.5,
        "min_support_area_px2":4500,"min_support_span_px":80,
        "max_checkpoint_mean_px":15.0,"max_checkpoint_max_px":35.0,
        "person_mask_confidence":0.35,"proxy_box_confidence":0.45,"max_proxy_box_distance_px":30.0}


def project(h,pts,np):
    pts=np.asarray(pts,dtype=float).reshape(-1,2)
    z=np.column_stack([pts,np.ones(len(pts))])@h.T
    ok=np.isfinite(z).all(axis=1)&(np.abs(z[:,2])>1e-10)
    out=np.full((len(pts),2),np.nan)
    out[ok]=z[ok,:2]/z[ok,2,None]
    return out


def normal(h,np):
    h=np.asarray(h,dtype=float)
    n=np.linalg.norm(h)
    require(h.shape==(3,3) and np.isfinite(h).all() and n>0 and
            np.linalg.matrix_rank(h)==3,"singular/nonfinite homography")
    return h/n


def people_mask(shape,boxes,cv2,np):
    h,w=shape
    m=np.full((h,w),255,np.uint8)
    for x1,y1,x2,y2,conf in boxes:
        if conf<LIMITS["person_mask_confidence"]:continue
        a=(max(0,int(math.floor(x1))-7),max(0,int(math.floor(y1))-7))
        b=(min(w-1,int(math.ceil(x2))+7),min(h-1,int(math.ceil(y2))+7))
        if a[0]<=b[0] and a[1]<=b[1]:cv2.rectangle(m,a,b,0,-1)
    return m


def floor_mask(h_image_to_ft,shape,boxes,cv2,np):
    height,width=shape
    yy,xx=np.indices((height,width),dtype=np.float32)
    H=h_image_to_ft
    z=H[2,0]*xx+H[2,1]*yy+H[2,2]
    with np.errstate(divide="ignore",invalid="ignore"):
        x=(H[0,0]*xx+H[0,1]*yy+H[0,2])/z
        y=(H[1,0]*xx+H[1,1]*yy+H[1,2])/z
    # Only the annotated basket half and plausible ground pixels.
    floor=(np.isfinite(x)&np.isfinite(y)&(np.abs(z)>1e-9)&(x>=-0.5)&(x<=47.5)&(y>=-0.5)&(y<=50.5))
    return np.where(floor,people_mask(shape,boxes,cv2,np),0).astype(np.uint8)


def step(prev,nxt,old_h,old_boxes,new_boxes,cv2,np):
    mask=floor_mask(old_h,prev.shape,old_boxes,cv2,np)
    features=cv2.goodFeaturesToTrack(prev,maxCorners=500,qualityLevel=.008,minDistance=8,mask=mask,blockSize=7)
    if features is None or len(features)<LIMITS["min_features"]:
        return None,{"reason":"insufficient_floor_features","features":0 if features is None else len(features)}
    lk=dict(winSize=(31,31),maxLevel=3,criteria=(cv2.TERM_CRITERIA_COUNT|cv2.TERM_CRITERIA_EPS,30,.01))
    target,status,_=cv2.calcOpticalFlowPyrLK(prev,nxt,features,None,**lk)
    if target is None or status is None:return None,{"reason":"forward_flow_missing"}
    back,status2,_=cv2.calcOpticalFlowPyrLK(nxt,prev,target,None,**lk)
    if back is None or status2 is None:return None,{"reason":"backward_flow_missing"}
    a,b,c=features.reshape(-1,2),target.reshape(-1,2),back.reshape(-1,2)
    fb=np.linalg.norm(a-c,axis=1)
    height,width=nxt.shape
    finite=np.isfinite(b).all(axis=1)&np.isfinite(fb)
    ok=(status.ravel()==1)&(status2.ravel()==1)&finite&(fb<=LIMITS["max_forward_backward_px"])
    ok &= (b[:,0]>=1)&(b[:,0]<width-1)&(b[:,1]>=1)&(b[:,1]<height-1)
    inds=np.flatnonzero(ok)
    if len(inds):
        pix=np.rint(b[inds]).astype(int)
        pm=people_mask(nxt.shape,new_boxes,cv2,np)
        inds=inds[pm[pix[:,1],pix[:,0]]>0]
    a,b=a[inds],b[inds]
    if len(a)<LIMITS["min_features"]:return None,{"reason":"insufficient_forward_backward_matches","matches":len(a)}
    G,inliers=cv2.findHomography(a,b,cv2.RANSAC,LIMITS["ransac_px"],maxIters=2000,confidence=.995)
    if G is None or inliers is None:return None,{"reason":"ransac_failed","matches":len(a)}
    keep=inliers.ravel().astype(bool)
    aa,bb=a[keep],b[keep]
    ratio=float(keep.mean())
    diag={"matches":len(a),"inliers":len(aa),"inlier_ratio":ratio}
    if len(aa)<LIMITS["min_features"] or ratio<LIMITS["min_inlier_ratio"]:
        return None,{**diag,"reason":"insufficient_ransac_consensus"}
    hull=float(cv2.contourArea(cv2.convexHull(aa.astype(np.float32))))
    span=np.ptp(aa,axis=0)
    residual=np.linalg.norm(project(G,aa,np)-bb,axis=1)
    med=float(np.median(residual))
    diag.update({"support_area_px2":hull,"support_span_px":[float(x) for x in span],"median_residual_px":med})
    if (hull<LIMITS["min_support_area_px2"] or min(span)<LIMITS["min_support_span_px"]
            or not math.isfinite(med) or med>LIMITS["max_median_residual_px"]):
        if not math.isfinite(med):diag["median_residual_px"]=None
        return None,{**diag,"reason":"weak_spatial_support_or_residual"}
    try:
        # Refuse a local projective fold: same orientation and finite 3x3 transform.
        G=normal(G,np)
        denominator=np.column_stack([aa,np.ones(len(aa))])@G[2,:]
        if not np.all(np.linalg.det(G)*np.sign(denominator)>0):
            return None,{**diag,"reason":"orientation_fold"}
        h_new=normal(old_h@np.linalg.inv(G),np)
        prev_world=project(old_h,aa,np)
        new_world=project(h_new,bb,np)
        if not np.isfinite(new_world).all() or not np.isfinite(prev_world).all():
            return None,{**diag,"reason":"nonfinite_world_projection"}
        world_med=float(np.median(np.linalg.norm(new_world-prev_world,axis=1)))
        if not math.isfinite(world_med) or world_med>0.5:
            return None,{**diag,"reason":"world_consistency_failed"}
        return h_new,{**diag,"median_world_consistency_ft":world_med,"reason":"accepted_local_motion"}
    except (ValueError,np.linalg.LinAlgError):
        return None,{**diag,"reason":"invalid_transform"}


def get_frames(video,n,w,h,lo,hi,cv2):
    cap=cv2.VideoCapture(str(video))
    require(cap.isOpened(),"cannot decode source video")
    frames={}
    try:
        i=0
        while True:
            ok,frame=cap.read()
            if not ok:break
            require(i<n and frame.shape[:2]==(h,w),"video dimensions/frame count mismatch")
            if lo<=i<=hi:frames[i]=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
            i+=1
    finally:cap.release()
    require(i==n and len(frames)==hi-lo+1,"source decode count mismatch")
    return frames


def reprojection_rows(old,eligible,raw,qa,legacy_h,detections,w,h,np):
    tracks={t["track_id"]:t for t in raw["tracks"]}
    mapping={r["player_id"]:r for r in qa["player_id_mapping"]}
    require(len(mapping)==len(qa["player_id_mapping"]),"duplicate player mapping")
    raw_by_id={tid:{r[0]:r[1:] for r in t["court_trajectory_cm"]} for tid,t in tracks.items()}
    status_by_id={tid:{r[0]:r[3] for r in t["court_trajectory_smoothed_cm"]} for tid,t in tracks.items()}
    rows=[]; rejected=Counter()
    for i,H in sorted(eligible.items()):
        for p in old["frames"][i]["players"]:
            pid=p["player_id"]; m=mapping.get(pid)
            if m is None or m["team_id"]!=p["team_id"]:rejected["missing_mapping"]+=1;continue
            tid=m["source_track_id"]
            old_xy=raw_by_id.get(tid,{}).get(i)
            if old_xy is None or status_by_id.get(tid,{}).get(i)!=0:
                rejected["missing_observed_raw_point"]+=1;continue
            try:
                inv=np.linalg.inv(np.asarray(legacy_h[str(i)]["H"],dtype=float))
                px=project(inv,[old_xy],np)[0]
                new=project(H,[px],np)[0]
            except (KeyError,ValueError,TypeError,np.linalg.LinAlgError):
                rejected["invalid_prior_inverse"]+=1;continue
            if not (np.isfinite(px).all() and 0<=px[0]<w and 0<=px[1]<h):
                rejected["proxy_outside_image"]+=1;continue
            box_dist=[float(np.linalg.norm(px-np.array([(x1+x2)/2,y2])))
                      for x1,y1,x2,y2,conf in detections[i]["persons"] if conf>=LIMITS["proxy_box_confidence"]]
            dist=min(box_dist,default=float("inf"))
            if dist>LIMITS["max_proxy_box_distance_px"]:
                rejected["no_nearby_detector_bottom_center"]+=1;continue
            if not (np.isfinite(new).all() and 0<=new[0]<=47 and 0<=new[1]<=50):
                rejected["reprojected_outside_annotated_half"]+=1;continue
            rows.append({"frame_index":i,"player_id":pid,"team_id":p["team_id"],"source_track_id":tid,
                         "raw_prior_cm":[float(x) for x in old_xy],"pixel_proxy":[float(x) for x in px],
                         "nearest_detector_bottom_center_distance_px":dist,"old_smoothed_ft":[p["x"],p["y"]],
                         "new_ft":[float(x) for x in new],"break_before_original":p["break_before"]})
    return rows,dict(rejected)


def run(i3,i4a,i4b1,i4b2,config,out):
    import cv2
    import numpy as np
    i3,i4a,i4b1,i4b2,config,out=map(lambda p:Path(p).resolve(),(i3,i4a,i4b1,i4b2,config,out))
    require(not out.exists() and not any(out.is_relative_to(x) for x in (i3,i4a,i4b1,i4b2)),"new output path required")
    o,inner,a,video,raw,_,_,_=verify_source(i3,i4a)
    c=read(config); review=i4b1/"review"; rm=read(review/"review_manifest.json")
    cb=i4b2/"candidate"; cal=i4b2/"calibration/calibration_report.json"; cr=read(cal); rr=read(cb/"run_manifest.json")
    require(c["classification"]=="clip_specific_independent_checkpoint_line_annotations" and
            c["video_sha256"]==o["video_sha256"]==rm["video_sha256"]==rr["video_sha256"]==cr["video_sha256"]
            and c["review_manifest_sha256"]==sha(review/"review_manifest.json") and
            c["i4b2_calibration_sha256"]==sha(cal)==rr["calibration_report_sha256"] and rr["status"]=="passed"
            and c["i4b2_tracking_sha256"]==sha(cb/"tracking.json")==rr["tracking_sha256"]
            and c["i4b2_clip_sha256"]==sha(cb/rr["clip_path"])==rr["clip_sha256"],"source provenance mismatch")
    require(cr["candidate_passes_provisional_line_check"] is True and cr["applied_to_replay"] is False,
            "anchor was not accepted as a reference")
    require(c["anchor_frame"]==cr["frame_index"]==219 and c["orientation"]==cr["orientation"],"anchor orientation mismatch")
    require(sha(i3/"pipeline/tracking_qa.json")==c["i3_tracking_qa_sha256"],"I3 mapping hash mismatch")
    old=read(cb/"tracking.json"); n=len(old["frames"]);w,h=c["dimensions"]
    require(n==c["frame_count"]==rm["frame_count"] and list(c["dimensions"])==rm["dimensions"],"frame dimensions mismatch")
    scene=read(cb/"scene_review_report.json")
    require(sha(cb/"scene_review_report.json")==rr["report_sha256"] and scene["reviewed_cut_indices"]==[314,360],"scene gate mismatch")
    checkpoints=c["checkpoints"]; anchor=c["anchor_frame"]
    require(sorted(x["frame_index"] for x in checkpoints)==[195,274],"unexpected checkpoint intervals")
    for ck in checkpoints:
        name=ck["image"];p=(review/name).resolve()
        require(p.is_relative_to(review.resolve()) and sha(p)==ck["sha256"]==rm["files_sha256"][name]
                and any(s["frame_index"]==ck["frame_index"] and s["original_image"]==name for s in rm["samples"]),
                "checkpoint image hash/index mismatch")
        require(all(0<=x<w and 0<=y<h for line in ck["lines"] for x,y in line["pixels"]),"checkpoint pixel outside image")
    detections=read(raw/"detections.json");legacy_h=read(raw/"calib.json")
    require(len(detections)==n and all(d["frame"]==i for i,d in enumerate(detections)),"detection frames mismatch")
    frames=get_frames(video,n,w,h,195,274,cv2)
    anchor_h=normal(cr["candidate"]["H_image_to_ft"],np)
    out.mkdir(parents=True,exist_ok=False)
    records=[]; accepted={}; trial_pts={anchor:anchor_h}
    for ck in checkpoints:
        target=ck["frame_index"];direction=1 if target>anchor else -1
        trial={anchor:anchor_h}; details=[]
        for i in range(anchor+direction,target+direction,direction):
            j=i-direction
            H,diag=step(frames[j],frames[i],trial[j],detections[j]["persons"],detections[i]["persons"],cv2,np)
            details.append({"from_frame":j,"to_frame":i,**diag})
            if H is None:break
            trial[i]=H
        lines=ck["lines"]; reached=target in trial
        base_h,flip=oriented_prior(legacy_h[str(target)]["H"],lines,np)
        prior=metrics(base_h,lines,np)
        candidate=metrics(trial[target],lines,np) if reached else None
        passed=bool(reached and candidate["mean_px"]<=LIMITS["max_checkpoint_mean_px"] and
                    candidate["max_px"]<=LIMITS["max_checkpoint_max_px"] and candidate["mean_px"]<prior["mean_px"])
        if passed:accepted.update(trial)
        trial_pts.update(trial)
        ip=review/ck["image"]
        img=cv2.imdecode(np.frombuffer(ip.read_bytes(),np.uint8),cv2.IMREAD_COLOR)
        require(img is not None and img.shape[:2]==(h,w),"checkpoint image unreadable")
        left=draw_lines(img,base_h,[],lines,cv2,np)
        right=draw_lines(img,trial[target],[],lines,cv2,np) if reached else img
        jpg=out/f"checkpoint_{target:05d}.jpg"
        save_jpg(jpg,np.hstack([banner(left,"Existing H (best mirror on checkpoint)",cv2,np),
                                banner(right,"Propagated candidate" if reached else "Checkpoint not reached",cv2,np)]),cv2)
        records.append({"checkpoint_frame":target,"reached":reached,"passed_provisional_interval_gate":passed,
                        "trial_frames":sorted(trial),"prior_best_mirror":flip,"prior_line_error":prior,
                        "candidate_line_error":candidate,"steps":details,"comparison_image":jpg.name,
                        "comparison_sha256":sha(jpg)})
    # Anchor alone is not an interval. Only checkpoint-validated continuous intervals are eligible.
    overlap=sorted(accepted)
    rows,rejected=reprojection_rows(old,accepted,read(raw/"analysis.json"),read(i3/"pipeline/tracking_qa.json"),
                                    legacy_h,detections,w,h,np)
    write(out/"homographies.json",{"orientation":c["orientation"],"frames":[{"frame_index":i,
          "H_image_to_ft":H.tolist(),"eligible_for_local_candidate":i in accepted} for i,H in sorted(trial_pts.items())]})
    write(out/"reprojected_points.json",{"orientation":c["orientation"],"rows":rows})
    report={"phase":"I4B3","status":"completed","classification":"clip_specific_motion_propagation_experiment",
            "video_sha256":c["video_sha256"],"config_sha256":sha(config),"anchor_frame":anchor,
            "anchor_calibration_sha256":sha(cal),"source_i4b2_tracking_sha256":rr["tracking_sha256"],
            "source_i4b2_clip_sha256":rr["clip_sha256"],"limits":LIMITS,"checkpoints":records,
            "eligible_frames":overlap,"homographies_sha256":sha(out/"homographies.json"),
            "reprojected_points_sha256":sha(out/"reprojected_points.json"),"reprojected_observation_count":len(rows),
            "rejected_observation_reasons":rejected,
            "warning":"Checkpoint line samples are approximate; passing endpoints is not per-frame validation. Pixel proxies invert rounded unsmoothed prior court points, and nearby detector bottoms do not verify identity. No production change."}
    write(out/"propagation_report.json",report)
    print("Checkpoint results:",[(r["checkpoint_frame"],r["reached"],r["passed_provisional_interval_gate"]) for r in records])
    print("Eligible frames:",len(overlap),"Reprojected observations:",len(rows))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("i3-run","i4a-run","i4b1-run","i4b2-run","config","out"):p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    try:run(a.i3_run,a.i4a_run,a.i4b1_run,a.i4b2_run,a.config,a.out)
    except (ValueError,KeyError,TypeError,OSError) as exc:p.exit(1,f"Propagation failed: {exc}\n")


if __name__=="__main__":main()
