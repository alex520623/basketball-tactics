"""Extend validated I4B3 motion within reviewed game view, then test raw recovery."""
from __future__ import annotations
import argparse
from collections import Counter,defaultdict
from pathlib import Path
import math

from scripts.export_i4b_review import read,sha,require,write,banner,save_jpg,verify_source
from scripts.calibrate_i4b2 import metrics,oriented_prior,draw_lines
from scripts.propagate_i4b3 import step,get_frames,normal,project,LIMITS

# Deliberately conservative: mask score overlay area in the opening shot until frame 55.
GRAPHIC_MASK=[260,815,608,1080,1.0]


def boxes_for(detections,i):
    boxes=list(detections[i]["persons"])
    if i<55:boxes.append(GRAPHIC_MASK)
    return boxes


def arc_error(H,spec,np):
    points=project(H,spec["pixels"],np)
    if not np.isfinite(points).all():return None
    err=np.abs(np.linalg.norm(points-np.asarray(spec["center_ft"]),axis=1)-spec["radius_ft"])
    return {"mean_ft":float(err.mean()),"max_ft":float(err.max()),"n":len(err),
            "all_in_arc_region":bool(np.all(points[:,0]>=spec["center_ft"][0]) and np.all((points[:,1]>=3)&(points[:,1]<=47)))}


def recovery_rows(eligible,analysis,qa,legacy_h,detections,old,w,h,np):
    """Observed, mapped raw points; no interpolated samples and no new track identities."""
    rolemap={t["track_id"]:t for t in analysis["tracks"]}
    old_by_frame=[{p["player_id"]:p for p in f["players"]} for f in old["frames"]]
    proposed=defaultdict(list)
    reject=Counter()
    considered=0
    for mapping in qa["player_id_mapping"]:
        tid,pid,team=mapping["source_track_id"],mapping["player_id"],mapping["team_id"]
        track=rolemap[tid]
        raw={r[0]:r[1:] for r in track["court_trajectory_cm"]}
        for row in track["court_trajectory_smoothed_cm"]:
            i,_,_,status,segment=row
            if i not in eligible or type(status) is not int or status!=0:continue
            considered+=1
            prior=raw.get(i)
            if prior is None:reject["missing_raw_observed_point"]+=1;continue
            try:
                inv=np.linalg.inv(np.asarray(legacy_h[str(i)]["H"],dtype=float))
                pixel=project(inv,[prior],np)[0]
                xy=project(eligible[i],[pixel],np)[0]
            except (KeyError,TypeError,ValueError,np.linalg.LinAlgError):
                reject["invalid_prior_inverse"]+=1;continue
            if not (np.isfinite(pixel).all() and 0<=pixel[0]<w and 0<=pixel[1]<h):
                reject["proxy_outside_image"]+=1;continue
            if not (np.isfinite(xy).all() and 0<=xy[0]<=47 and 0<=xy[1]<=50):
                reject["outside_annotated_half"]+=1;continue
            boxes=[(float(np.linalg.norm(pixel-np.asarray([(x1+x2)/2,y2]))),j,float(conf))
                   for j,(x1,y1,x2,y2,conf) in enumerate(detections[i]["persons"]) if conf>=LIMITS["proxy_box_confidence"]]
            if not boxes or min(boxes)[0]>LIMITS["max_proxy_box_distance_px"]:
                reject["no_nearby_detector_bottom_center"]+=1;continue
            dist,j,conf=min(boxes)
            old_point=old_by_frame[i].get(pid)
            proposed[(i,j)].append({"frame_index":i,"player_id":pid,"team_id":team,"source_track_id":tid,
                 "source_segment":segment,"raw_prior_cm":[float(x) for x in prior],"pixel_proxy":[float(x) for x in pixel],
                 "detector_index":j,"detector_confidence":conf,"detector_distance_px":dist,"new_ft":[float(x) for x in xy],
                 "classification":"retained_i4b2" if old_point else "recovered_raw_observation",
                 "prior_break_before":old_point["break_before"] if old_point else False})
    rows=[]
    for group in proposed.values():
        if len(group)>1:reject["multiple_track_proxies_match_one_detector"]+=len(group)
        else:rows.extend(group)
    rows.sort(key=lambda p:(p["frame_index"],p["player_id"]))
    require(len(rows)+sum(reject.values())==considered,"recovery accounting mismatch")
    return rows,dict(reject),considered


def run(i3,i4a,i4b1,i4b2,i4b3,config,out):
    import cv2
    import numpy as np
    i3,i4a,i4b1,i4b2,i4b3,config,out=map(lambda p:Path(p).resolve(),(i3,i4a,i4b1,i4b2,i4b3,config,out))
    require(not out.exists() and not any(out.is_relative_to(x) for x in (i3,i4a,i4b1,i4b2,i4b3)),"new output required")
    o,inner,a,video,raw,_,_,_=verify_source(i3,i4a)
    c=read(config)
    review=i4b1/"review"; rm=read(review/"review_manifest.json")
    cb=i4b2/"candidate"; m3=i4b3/"motion"; t3=i4b3/"candidate"
    r=read(m3/"propagation_report.json"); hdoc=read(m3/"homographies.json"); t=read(t3/"run_manifest.json"); prior=read(cb/"run_manifest.json")
    require(c["classification"]=="clip_specific_extension_and_raw_observation_recovery" and
            c["video_sha256"]==o["video_sha256"]==r["video_sha256"]==t["video_sha256"]==prior["video_sha256"]==rm["video_sha256"] and
            c["review_manifest_sha256"]==sha(review/"review_manifest.json") and
            c["i4b3_motion_report_sha256"]==sha(m3/"propagation_report.json")==t["propagation_report_sha256"] and
            c["i4b3_homographies_sha256"]==sha(m3/"homographies.json")==r["homographies_sha256"] and
            c["i4b3_tracking_sha256"]==sha(t3/"tracking.json")==t["tracking_sha256"] and
            c["i4b2_tracking_sha256"]==sha(cb/"tracking.json")==prior["tracking_sha256"]==r["source_i4b2_tracking_sha256"] and
            c["i3_tracking_qa_sha256"]==sha(i3/"pipeline/tracking_qa.json"),"extension provenance mismatch")
    require(r["status"]=="completed" and t["status"]=="candidate_created" and
            all(k["passed_provisional_interval_gate"] for k in r["checkpoints"]) and
            r["eligible_frames"]==list(range(195,275)) and c["source_range"]==[195,274] and
            hdoc["orientation"]==c["orientation"],"I4B3 source interval not passed")
    eligible={x["frame_index"]:normal(x["H_image_to_ft"],np) for x in hdoc["frames"] if x["eligible_for_local_candidate"]}
    require(sorted(eligible)==r["eligible_frames"],"source homography interval mismatch")
    old=read(cb/"tracking.json");n=len(old["frames"]);w,h=c["dimensions"]
    require(n==c["frame_count"]==rm["frame_count"]==384 and c["dimensions"]==rm["dimensions"] and c["reviewed_game_range"]==[0,313],"source clock/dimensions mismatch")
    scene=read(cb/"scene_review_report.json")
    require(sha(cb/"scene_review_report.json")==prior["report_sha256"] and scene["reviewed_cut_indices"]==[314,360] and scene["excluded_frames"]==70,"scene review mismatch")
    detections=read(raw/"detections.json");legacy_h=read(raw/"calib.json")
    require(len(detections)==n and all(d["frame"]==i for i,d in enumerate(detections)),"detection frame mismatch")
    require([(d["start_frame"],[x["frame_index"] for x in d["checkpoints"]]) for d in c["directions"]]==[(195,[164,115,55,0]),(274,[313])],"unexpected continuation plan")
    for direction in c["directions"]:
        for ck in direction["checkpoints"]:
            name=ck["image"];p=(review/name).resolve()
            require(p.is_relative_to(review) and sha(p)==ck["sha256"]==rm["files_sha256"][name],"checkpoint image hash mismatch")
            require(all(0<=x<w and 0<=y<h for line in ck["lines"] for x,y in line["pixels"]),"checkpoint annotation outside image")
            if ck["frame_index"]==313:
                require(ck["crop_xywh"]==[0,38,608,1080] and any(p["frame_index"]==314 and p["review_image"]==name for p in rm["near_cut_pairs"]),"313 cut pair mismatch")
            else:
                require(ck["crop_xywh"] is None and any(p["frame_index"]==ck["frame_index"] and p["original_image"]==name for p in rm["samples"]),"checkpoint still mismatch")
    frames=get_frames(video,n,w,h,0,313,cv2)
    out.mkdir(parents=True,exist_ok=False)
    records=[]; attempted=dict(eligible)
    for direction in c["directions"]:
        start=direction["start_frame"]
        halted=False
        for ck in direction["checkpoints"]:
            target=ck["frame_index"];direction_sign=1 if target>start else -1
            lines=ck["lines"]
            base_h,flip=oriented_prior(legacy_h[str(target)]["H"],lines,np)
            prior_error=metrics(base_h,lines,np)
            trial={};details=[]
            if not halted:
                trial={start:eligible[start]}
                for i in range(start+direction_sign,target+direction_sign,direction_sign):
                    j=i-direction_sign
                    H,diag=step(frames[j],frames[i],trial[j],boxes_for(detections,j),boxes_for(detections,i),cv2,np)
                    details.append({"from_frame":j,"to_frame":i,**diag})
                    if H is None:break
                    trial[i]=H
                attempted.update(trial)
            reached=target in trial
            candidate=metrics(trial[target],lines,np) if reached else None
            arc=arc_error(trial[target],ck["arc_check"],np) if reached and "arc_check" in ck else None
            arc_ok=("arc_check" not in ck or (arc is not None and arc["all_in_arc_region"] and arc["mean_ft"]<=0.75 and arc["max_ft"]<=1.5))
            passed=bool(reached and arc_ok and candidate["mean_px"]<=LIMITS["max_checkpoint_mean_px"] and
                        candidate["max_px"]<=LIMITS["max_checkpoint_max_px"] and candidate["mean_px"]<prior_error["mean_px"])
            img=cv2.imdecode(np.frombuffer((review/ck["image"]).read_bytes(),np.uint8),cv2.IMREAD_COLOR)
            require(img is not None,"review image unreadable")
            if ck["crop_xywh"]:
                x,y,cw,ch=ck["crop_xywh"];img=img[y:y+ch,x:x+cw].copy()
            require(img.shape[:2]==(h,w),"review image shape mismatch")
            left=draw_lines(img,base_h,[],lines,cv2,np)
            right=draw_lines(img,trial[target],[],lines,cv2,np) if reached else img
            jpg=out/f"checkpoint_{target:05d}.jpg"
            save_jpg(jpg,np.hstack([banner(left,"Existing H (best mirror)",cv2,np),
                       banner(right,"Extended candidate" if reached else "Not reached / stopped",cv2,np)]),cv2)
            records.append({"start_frame":start,"checkpoint_frame":target,"attempted":not halted,
                "reached":reached,"passed":passed,"prior_line_error":prior_error,"candidate_line_error":candidate,
                "candidate_arc_check":arc,"prior_best_mirror":flip,"steps":details,"comparison_image":jpg.name,"comparison_sha256":sha(jpg)})
            if passed:eligible.update(trial);start=target
            else:halted=True
    qa=read(i3/"pipeline/tracking_qa.json")
    rows,rejected,considered=recovery_rows(eligible,read(raw/"analysis.json"),qa,legacy_h,detections,old,w,h,np)
    write(out/"homographies.json",{"orientation":c["orientation"],"frames":[{"frame_index":i,"H_image_to_ft":H.tolist(),
            "eligible":i in eligible} for i,H in sorted(attempted.items())]})
    write(out/"recovered_points.json",{"orientation":c["orientation"],"rows":rows})
    classifications=Counter(x["classification"] for x in rows)
    report={"phase":"I4B4","status":"completed","classification":"clip_specific_extended_calibration_raw_recovery_experiment",
        "video_sha256":c["video_sha256"],"config_sha256":sha(config),"source_i4b3_motion_sha256":sha(m3/"propagation_report.json"),
        "source_i4b3_tracking_sha256":t["tracking_sha256"],"source_i4b2_tracking_sha256":prior["tracking_sha256"],
        "source_range":c["source_range"],"eligible_frames":sorted(eligible),"checkpoints":records,
        "homographies_sha256":sha(out/"homographies.json"),"recovered_points_sha256":sha(out/"recovered_points.json"),
        "considered_mapped_raw_observations":considered,"reprojection_row_count":len(rows),
        "classification_counts":dict(classifications),"rejection_reasons":rejected,
        "warning":"Endpoint checks do not certify every frame; previously excluded raw samples may remain false person tracks. Nearby detector boxes do not prove identity. No production adoption."}
    write(out/"extension_report.json",report)
    print("Checkpoint results:",[(k["checkpoint_frame"],k["reached"],k["passed"]) for k in records])
    print("Eligible frames:",len(eligible),"observations:",len(rows),"recovered:",classifications["recovered_raw_observation"])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for x in ("i3-run","i4a-run","i4b1-run","i4b2-run","i4b3-run","config","out"):p.add_argument("--"+x,type=Path,required=True)
    a=p.parse_args()
    try:run(a.i3_run,a.i4a_run,a.i4b1_run,a.i4b2_run,a.i4b3_run,a.config,a.out)
    except (ValueError,KeyError,TypeError,OSError) as exc:p.exit(1,f"Extension failed: {exc}\n")


if __name__=="__main__":main()
