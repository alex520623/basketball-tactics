"""Validate I4B4 clip-specific extension and recovery; no production adoption."""
from __future__ import annotations
import argparse
import copy
import json
import math
from collections import Counter
from pathlib import Path

from basketball_tactics.video_adapter import make_export
from basketball_tactics.video_pipeline import sha256_file
from basketball_tactics.video_quality import _read_valid_i3,observation_summary,require
from basketball_tactics.video_motion_candidate import project_xy
from basketball_tactics.video_tracking_export import load_json,write_json


def make_sparse(before,rows,eligible):
    candidate=copy.deepcopy(before)
    for f in candidate["frames"]:
        f["players"]=[]
        require(f["ball"] is None,"unexpected court ball")
    last={};used=set();detectors=set()
    for r in sorted(rows,key=lambda x:(x["frame_index"],x["player_id"])):
        i,pid=r["frame_index"],r["player_id"];x,y=r["new_ft"]
        require(i in eligible and (i,pid) not in used and (i,r["detector_index"]) not in detectors and
                type(x) in (int,float) and type(y) in (int,float) and 0<=x<=47 and 0<=y<=50,
                "duplicate/invalid reprojected row")
        used.add((i,pid));detectors.add((i,r["detector_index"]))
        prev=last.get(pid)
        new_break=bool(r["prior_break_before"] or prev is None or prev[0]!=i-1 or
                       prev[1]!=r["source_segment"] or math.dist(prev[2],(x,y))>3.0)
        candidate["frames"][i]["players"].append({"player_id":pid,"team_id":r["team_id"],"x":x,"y":y,"break_before":new_break})
        last[pid]=(i,r["source_segment"],(x,y))
    return candidate


def validate_intervals(report):
    eligible=set(range(195,275))
    last={195:195,274:274}
    stopped=set()
    plan=[(195,164),(195,115),(195,55),(195,0),(274,313)]
    require([r["checkpoint_frame"] for r in report["checkpoints"]]==[x[1] for x in plan],"checkpoint plan mismatch")
    for r,(direction,target) in zip(report["checkpoints"],plan,strict=True):
        require(r["start_frame"]==last[direction] and r["attempted"]==(direction not in stopped),"invalid checkpoint sequence")
        if r["passed"]:
            require(direction not in stopped and r["reached"] and r["candidate_line_error"]["mean_px"]<=15 and
                    r["candidate_line_error"]["max_px"]<=35 and
                    r["candidate_line_error"]["mean_px"]<r["prior_line_error"]["mean_px"],"invalid provisional checkpoint acceptance")
            if target==0:
                arc=r["candidate_arc_check"]
                require(arc is not None and arc["mean_ft"]<=.75 and arc["max_ft"]<=1.5 and arc["all_in_arc_region"],
                        "initial frame arc check not passed")
            eligible.update(range(min(last[direction],target),max(last[direction],target)+1))
            last[direction]=target
        else:stopped.add(direction)
    require(eligible==set(report["eligible_frames"]),"eligible interval mismatch")
    return eligible


def run(i3,i4b2,i4b3,motion,config,out):
    i3,i4b2,i4b3,motion,config,out=map(lambda p:Path(p).resolve(),(i3,i4b2,i4b3,motion,config,out))
    require(not out.exists() and not any(out.is_relative_to(p) for p in (i3,i4b2,i4b3,motion)),"new candidate path required")
    outer,inner,raw,baseline=_read_valid_i3(i3)
    c=load_json(config);r=load_json(motion/"extension_report.json")
    old_path=i4b2/"candidate";oldrec=load_json(old_path/"run_manifest.json")
    prior=load_json(i4b3/"candidate/run_manifest.json")
    require(r["phase"]=="I4B4" and r["status"]=="completed" and
            c["video_sha256"]==r["video_sha256"]==outer["video_sha256"]==oldrec["video_sha256"]==prior["video_sha256"] and
            r["config_sha256"]==sha256_file(config) and r["source_i4b3_motion_sha256"]==sha256_file(i4b3/"motion/propagation_report.json")==c["i4b3_motion_report_sha256"] and
            r["source_i4b3_tracking_sha256"]==prior["tracking_sha256"]==sha256_file(i4b3/"candidate/tracking.json")==c["i4b3_tracking_sha256"] and
            r["source_i4b2_tracking_sha256"]==oldrec["tracking_sha256"]==sha256_file(old_path/"tracking.json")==c["i4b2_tracking_sha256"],
            "source provenance mismatch")
    for name,key in [("homographies.json","homographies_sha256"),("recovered_points.json","recovered_points_sha256")]:
        require(sha256_file(motion/name)==r[key],f"extension hash mismatch {name}")
    eligible=validate_intervals(r)
    for ck in r["checkpoints"]:
        p=(motion/ck["comparison_image"]).resolve()
        require(p.is_relative_to(motion) and sha256_file(p)==ck["comparison_sha256"],"checkpoint image hash mismatch")
    hdoc=load_json(motion/"homographies.json");pdoc=load_json(motion/"recovered_points.json")
    require(hdoc["orientation"]==pdoc["orientation"]==c["orientation"],"orientation mismatch")
    hom={v["frame_index"]:v["H_image_to_ft"] for v in hdoc["frames"] if v["eligible"]}
    require(set(hom)==eligible,"homography eligibility mismatch")
    rows=pdoc["rows"]
    require(len(rows)==r["reprojection_row_count"] and len(rows)+sum(r["rejection_reasons"].values())==r["considered_mapped_raw_observations"],"recovery accounting mismatch")
    require(dict(Counter(p["classification"] for p in rows))==r["classification_counts"],"classification mismatch")
    old=load_json(old_path/"tracking.json");oldpoints={(f["frame_index"],p["player_id"]):p for f in old["frames"] for p in f["players"]}
    require(len(old["frames"])==len(baseline["frames"])==384 and all(f["frame_index"]==g["frame_index"]==i and f["t_ms"]==g["t_ms"]
            for i,(f,g) in enumerate(zip(old["frames"],baseline["frames"],strict=True))),"source timestamps mismatch")
    require(sha256_file(i3/"pipeline/tracking_qa.json")==c["i3_tracking_qa_sha256"],"mapping hash mismatch")
    mapping={p["player_id"]:p for p in load_json(i3/"pipeline/tracking_qa.json")["player_id_mapping"]}
    tracks={p["track_id"]:p for p in load_json(raw/"analysis.json")["tracks"]}
    raw_xy={tid:{r[0]:r[1:] for r in t["court_trajectory_cm"]} for tid,t in tracks.items()}
    status_seg={tid:{r[0]:(r[3],r[4]) for r in t["court_trajectory_smoothed_cm"]} for tid,t in tracks.items()}
    prior_h=load_json(raw/"calib.json");dets=load_json(raw/"detections.json");w,h=c["dimensions"]
    for p in rows:
        i,pid,tid=p["frame_index"],p["player_id"],p["source_track_id"]
        require(i in eligible and mapping[pid]["source_track_id"]==tid and mapping[pid]["team_id"]==p["team_id"] and
                status_seg[tid].get(i)==(0,p["source_segment"]) and raw_xy[tid].get(i)==p["raw_prior_cm"],"raw/mapping provenance mismatch")
        px,py=p["pixel_proxy"];require(0<=px<w and 0<=py<h,"pixel proxy out of image")
        require(math.dist(project_xy(prior_h[str(i)]["H"],px,py),p["raw_prior_cm"])<.05 and
                math.dist(project_xy(hom[i],px,py),p["new_ft"])<1e-5,"reprojection math mismatch")
        choices=[(math.hypot(px-(x1+x2)/2,py-y2),j,float(conf)) for j,(x1,y1,x2,y2,conf) in enumerate(dets[i]["persons"]) if conf>=.45]
        require(bool(choices),"missing detector evidence")
        dist,j,conf=min(choices)
        require(j==p["detector_index"] and conf==p["detector_confidence"] and dist<=30 and abs(dist-p["detector_distance_px"])<1e-5,
                "detector proxy validation mismatch")
        oldp=oldpoints.get((i,pid));kind="retained_i4b2" if oldp else "recovered_raw_observation"
        require(p["classification"]==kind and p["prior_break_before"]==(oldp["break_before"] if oldp else False),"recovery classification not aligned to source")
    candidate=make_sparse(old,rows,eligible)
    conservative=make_sparse(old,[p for p in rows if p["classification"]=="retained_i4b2"],eligible)
    out.mkdir(parents=True,exist_ok=False)
    write_json(out/"tracking.json",candidate);write_json(out/"conservative_tracking.json",conservative)
    rec={"phase":"I4B4","status":"candidate_created" if rows else "completed_no_eligible_observations",
         "classification":"clip_specific_extended_recovery_not_production","video_sha256":outer["video_sha256"],
         "source_i4b3_tracking_sha256":prior["tracking_sha256"],"source_i4b2_tracking_sha256":oldrec["tracking_sha256"],
         "extension_report_sha256":sha256_file(motion/"extension_report.json"),"points_sha256":r["recovered_points_sha256"],
         "tracking_sha256":sha256_file(out/"tracking.json"),"conservative_tracking_sha256":sha256_file(out/"conservative_tracking.json"),
         "eligible_frames":sorted(eligible),"classification_counts":r["classification_counts"],"summary":observation_summary(candidate["frames"]),
         "conservative_summary":observation_summary(conservative["frames"]),"production_adopted":False,"clip_path":None,"clip_sha256":None}
    if rows:
        manifest,clip=make_export(candidate,source_name="tracking.json",source_sha256=rec["tracking_sha256"],
                                  video_sha256=outer["video_sha256"],video_source=outer["source"],
                                  nominal_interval_ms=inner["timing"]["nominal_interval_ms"],gap_threshold_ms=inner["timing"]["gap_threshold_ms"])
        manifest["dataset"]["adoption_status"]=rec["classification"]
        entry=manifest["clips"][0];entry["label"]+=" · I4B4 局部校正及觀測恢復實驗"
        clip["quality"]["extension_experiment"]={"classification":rec["classification"],"eligible_frames":rec["eligible_frames"],
             "extension_report_sha256":rec["extension_report_sha256"],"classification_counts":rec["classification_counts"],"production_adopted":False,"orientation":c["orientation"]}
        clip["quality"]["warnings"].append({"code":"I4B4_RAW_RECOVERY_EXPERIMENT","message":
          "實驗性原始觀測恢復；僅使用既有匿名追蹤 ID，未獨立驗證球員身分、腳點及逐格座標，非正式戰術資料。"})
        write_json(out/"export/manifest.json",manifest)
        clip_path=out/"export"/entry["path"];write_json(clip_path,clip)
        rec["clip_path"]=clip_path.relative_to(out).as_posix();rec["clip_sha256"]=sha256_file(clip_path)
    write_json(out/"run_manifest.json",rec)
    print(json.dumps(rec,ensure_ascii=False,indent=2))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for x in ("i3-run","i4b2-run","i4b3-run","motion","config","out"):p.add_argument("--"+x,type=Path,required=True)
    a=p.parse_args(argv)
    try:run(a.i3_run,a.i4b2_run,a.i4b3_run,a.motion,a.config,a.out)
    except (ValueError,KeyError,TypeError,OSError,IndexError) as exc:p.exit(1,f"Extension candidate failed: {exc}\n")


if __name__=="__main__":main()
