"""Validate I4B3 experimental reprojected points and make a separate sparse replay."""
from __future__ import annotations
import argparse
import copy
import json
import math
from pathlib import Path

from basketball_tactics.video_adapter import make_export
from basketball_tactics.video_pipeline import sha256_file
from basketball_tactics.video_quality import _read_valid_i3, observation_summary, require, valid_h
from basketball_tactics.video_tracking_export import load_json,write_json


def project_xy(h,x,y):
    require(valid_h(h),"invalid homography")
    q=[r[0]*x+r[1]*y+r[2] for r in h]
    require(all(math.isfinite(z) for z in q) and abs(q[2])>1e-10,"invalid projected point")
    return q[0]/q[2],q[1]/q[2]


def construct_candidate(before,rows,eligible):
    """Blank unvalidated intervals. Never mix the old orientation/smoothed points."""
    result=copy.deepcopy(before)
    original={(f["frame_index"],p["player_id"]):p for f in before["frames"] for p in f["players"]}
    for f in result["frames"]:
        f["players"]=[]
        require(f["ball"] is None,"expected null court ball")
    seen=set()
    for r in sorted(rows,key=lambda r:(r["frame_index"],r["player_id"])):
        i,pid=r["frame_index"],r["player_id"]
        require(i in eligible and (i,pid) in original and (i,pid) not in seen,"row outside eligible source observations")
        p=original[i,pid]
        x,y=r["new_ft"]
        require(p["team_id"]==r["team_id"] and [p["x"],p["y"]]==r["old_smoothed_ft"] and
                p["break_before"]==r["break_before_original"] and
                type(x) in (int,float) and type(y) in (int,float) and 0<=x<=47 and 0<=y<=50,"row/source mismatch")
        seen.add((i,pid))
        result["frames"][i]["players"].append({"player_id":pid,"team_id":p["team_id"],"x":x,"y":y,
                                               "break_before":p["break_before"] or (i-1,pid) not in seen})
    return result


def run(i3,i4b2,motion,config,out):
    i3,i4b2,motion,config,out=map(lambda p:Path(p).resolve(),(i3,i4b2,motion,config,out))
    require(not out.exists() and not any(out.is_relative_to(p) for p in (i3,i4b2,motion)),"new output outside sources required")
    outer,inner,raw,baseline=_read_valid_i3(i3)
    c=load_json(config); src=i4b2/"candidate"
    rec=load_json(src/"run_manifest.json"); report=load_json(motion/"propagation_report.json")
    require(report["phase"]=="I4B3" and report["status"]=="completed" and
            c["video_sha256"]==outer["video_sha256"]==rec["video_sha256"]==report["video_sha256"]
            and report["config_sha256"]==sha256_file(config) and rec["status"]=="passed"
            and report["source_i4b2_tracking_sha256"]==rec["tracking_sha256"]==sha256_file(src/"tracking.json")==c["i4b2_tracking_sha256"]
            and report["source_i4b2_clip_sha256"]==rec["clip_sha256"]==sha256_file(src/rec["clip_path"])==c["i4b2_clip_sha256"]
            and report["anchor_calibration_sha256"]==c["i4b2_calibration_sha256"]
            and sha256_file(i4b2/"calibration/calibration_report.json")==c["i4b2_calibration_sha256"],"source provenance mismatch")
    for name,key in (("homographies.json","homographies_sha256"),("reprojected_points.json","reprojected_points_sha256")):
        require(sha256_file(motion/name)==report[key],f"motion hash mismatch: {name}")
    eligible=set(report["eligible_frames"])
    require(eligible.issubset(range(195,275)),"unvalidated frame range")
    accepted=set()
    for ck in report["checkpoints"]:
        p=(motion/ck["comparison_image"]).resolve()
        require(p.is_relative_to(motion) and sha256_file(p)==ck["comparison_sha256"],"checkpoint image hash mismatch")
        if ck["passed_provisional_interval_gate"]:
            target=ck["checkpoint_frame"]
            accepted.update(range(min(219,target),max(219,target)+1))
            require(ck["reached"] and ck["candidate_line_error"]["mean_px"]<=15 and
                    ck["candidate_line_error"]["max_px"]<=35 and
                    ck["candidate_line_error"]["mean_px"]<ck["prior_line_error"]["mean_px"],"invalid acceptance record")
    require(accepted==eligible,"eligible frames inconsistent with checkpoint results")
    homdoc=load_json(motion/"homographies.json"); pointdoc=load_json(motion/"reprojected_points.json")
    require(homdoc["orientation"]==pointdoc["orientation"]==c["orientation"],"orientation mismatch")
    hom={r["frame_index"]:r["H_image_to_ft"] for r in homdoc["frames"] if r["eligible_for_local_candidate"]}
    require(set(hom)==eligible,"homography eligibility mismatch")
    rows=pointdoc["rows"]
    require(len(rows)==report["reprojected_observation_count"],"reprojection count mismatch")
    old=load_json(src/"tracking.json")
    require(len(old["frames"])==len(baseline["frames"])==384 and all(
        f["frame_index"]==g["frame_index"]==i and f["t_ms"]==g["t_ms"] for i,(f,g) in enumerate(zip(old["frames"],baseline["frames"],strict=True))),
        "source frame clock mismatch")
    require(sha256_file(i3/"pipeline/tracking_qa.json")==c["i3_tracking_qa_sha256"],"mapping hash mismatch")
    qa=load_json(i3/"pipeline/tracking_qa.json"); mapping={r["player_id"]:r for r in qa["player_id_mapping"]}
    analysis=load_json(raw/"analysis.json"); tracks={t["track_id"]:t for t in analysis["tracks"]}
    raw_points={tid:{r[0]:r[1:] for r in t["court_trajectory_cm"]} for tid,t in tracks.items()}
    smoothed_status={tid:{r[0]:r[3] for r in t["court_trajectory_smoothed_cm"]} for tid,t in tracks.items()}
    prior_h=load_json(raw/"calib.json"); detections=load_json(raw/"detections.json")
    w,h=c["dimensions"]
    for r in rows:
        i,pid=r["frame_index"],r["player_id"]; tid=r["source_track_id"]
        require(i in eligible and mapping[pid]["source_track_id"]==tid and mapping[pid]["team_id"]==r["team_id"]
                and smoothed_status[tid].get(i)==0 and raw_points[tid].get(i)==r["raw_prior_cm"],
                "raw observation/mapping mismatch")
        u,v=r["pixel_proxy"]
        require(0<=u<w and 0<=v<h,"invalid pixel proxy")
        # Independently verify both projections from serialized coordinates, plus detector proximity.
        back=project_xy(prior_h[str(i)]["H"],u,v)
        require(math.dist(back,r["raw_prior_cm"])<0.05,"proxy inverse consistency failed")
        new=project_xy(hom[i],u,v)
        require(math.dist(new,r["new_ft"])<1e-5,"candidate projection inconsistent")
        ds=[math.hypot(u-(x1+x2)/2,v-y2) for x1,y1,x2,y2,conf in detections[i]["persons"] if conf>=.45]
        require(bool(ds) and min(ds)<=30 and abs(min(ds)-r["nearest_detector_bottom_center_distance_px"])<1e-5,
                "proxy/detector distance mismatch")
    candidate=construct_candidate(old,rows,eligible)
    stats=observation_summary(candidate["frames"])
    out.mkdir(parents=True,exist_ok=False)
    write_json(out/"tracking.json",candidate)
    receipt={"phase":"I4B3","status":"candidate_created" if rows else "completed_no_eligible_observations",
             "classification":"local_experimental_reprojection_not_production",
             "video_sha256":outer["video_sha256"],"source_i4b2_tracking_sha256":rec["tracking_sha256"],
             "propagation_report_sha256":sha256_file(motion/"propagation_report.json"),
             "points_sha256":report["reprojected_points_sha256"],"tracking_sha256":sha256_file(out/"tracking.json"),
             "eligible_frames":sorted(eligible),"summary":stats,"clip_path":None,"clip_sha256":None,
             "production_adopted":False}
    if rows:
        manifest,clip=make_export(candidate,source_name="tracking.json",source_sha256=receipt["tracking_sha256"],
                                video_sha256=outer["video_sha256"],video_source=outer["source"],
                                nominal_interval_ms=inner["timing"]["nominal_interval_ms"],
                                gap_threshold_ms=inner["timing"]["gap_threshold_ms"])
        manifest["dataset"]["adoption_status"]="local_experimental_reprojection_not_production"
        entry=manifest["clips"][0];entry["label"]+=" · I4B3 局部實驗"
        clip["quality"]["motion_experiment"]={"classification":receipt["classification"],"eligible_frames":sorted(eligible),
                  "propagation_report_sha256":receipt["propagation_report_sha256"],"production_adopted":False,
                  "orientation":c["orientation"],"warning":"Only approximate reconstructed raw pixel proxies, not verified foot positions. Outside passed intervals blank."}
        clip["quality"]["warnings"].append({"code":"I4B3_LOCAL_EXPERIMENT","message":"局部重新投影實驗，未驗證逐格真值與球員身分；不混用舊座標。"})
        write_json(out/"export/manifest.json",manifest)
        p=out/"export"/entry["path"];write_json(p,clip)
        receipt["clip_path"]=p.relative_to(out).as_posix()
        receipt["clip_sha256"]=sha256_file(p)
    write_json(out/"run_manifest.json",receipt)
    print(json.dumps(receipt,ensure_ascii=False,indent=2))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("i3-run","i4b2-run","motion","config","out"):p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args(argv)
    try:run(a.i3_run,a.i4b2_run,a.motion,a.config,a.out)
    except (ValueError,KeyError,TypeError,OSError,IndexError) as exc:p.exit(1,f"Candidate validation failed: {exc}\n")


if __name__=="__main__":main()
