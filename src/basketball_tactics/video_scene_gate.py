"""I4B2: use clip-specific reviewed shot decisions, never auto-adopt a tuned heuristic."""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

from basketball_tactics.video_adapter import make_export
from basketball_tactics.video_pipeline import sha256_file
from basketball_tactics.video_quality import _read_valid_i3, observation_summary, require
from basketball_tactics.video_tracking_export import load_json,write_json


def validate_ranges(ranges,n):
    excluded=set()
    last=-1
    for r in ranges:
        start,end=r["start_frame"],r["end_frame"]
        require(type(start) is int and type(end) is int and last<start<=end<n and start>=0,
                "invalid, unordered or overlapping excluded ranges")
        require(isinstance(r["reason"],str) and bool(r["reason"]),"missing exclusion reason")
        excluded.update(range(start,end+1))
        last=end
    return excluded


def apply_gate(data,ranges,cuts):
    frames=data["frames"]
    n=len(frames)
    excluded=validate_ranges(ranges,n)
    require(all(type(x) is int and 0<x<n for x in cuts),"invalid reviewed cut")
    candidate=copy.deepcopy(data)
    last_seen={}
    for i,f in enumerate(candidate["frames"]):
        require(f["frame_index"]==i and f["ball"] is None,"unexpected tracking frame")
        if i in excluded:f["players"]=[]
        for p in f["players"]:
            pid=p["player_id"]
            if last_seen.get(pid)!=i-1 or i in cuts:p["break_before"]=True
            last_seen[pid]=i
    return candidate,excluded


def verify_annotation(a, review, manifest, scene, video_hash, n):
    require(a["classification"]=="manual_visual_review_clip_specific" and
            a["video_sha256"]==manifest["video_sha256"]==video_hash and
            a["frame_count"]==manifest["frame_count"]==n and a["dimensions"]==manifest["dimensions"],
            "annotation is not bound to this clip")
    require(a["review_manifest_sha256"]==sha256_file(review/"review_manifest.json"),"review manifest hash mismatch")
    scores={r["frame_index"]:r for r in scene["frame_pair_scores"]}
    require(len(scores)==n-1 and set(scores)==set(range(1,n)),"invalid scene score alignment")
    pair_map={r["frame_index"]:r["review_image"] for r in manifest["near_cut_pairs"]}
    require(len(a["pair_labels"])==len(pair_map),"review labels incomplete")
    seen=set()
    cuts=set()
    for r in a["pair_labels"]:
        i=r["frame_index"]
        require(type(i) is int and i not in seen and i in pair_map and r["image"]==pair_map[i],
                "review pair/frame mismatch")
        seen.add(i)
        file=(review/r["image"]).resolve()
        require(file.is_relative_to(review) and sha256_file(file)==r["sha256"]==manifest["files_sha256"][r["image"]],
                "review pair hash mismatch")
        require(r["label"] in ("cut","no_cut"),"unknown review label")
        if r["label"]=="cut":cuts.add(i)
    excluded=validate_ranges(a["excluded_ranges"],n)
    require(all(r["start_frame"] in cuts for r in a["excluded_ranges"]),"excluded ranges need reviewed shot boundary")
    trial=a["heuristic_trial"]
    require(0<trial["histogram_threshold"]<=1 and 0<trial["gray_difference_threshold"]<=1,
            "invalid heuristic thresholds")
    suggested={i for i,r in scores.items() if r["histogram_distance"]>=trial["histogram_threshold"]
               and r["mean_abs_gray_difference"]>=trial["gray_difference_threshold"]}
    base={i for i,r in scores.items() if r["candidate"]}
    def performance(proposed):
        return {"candidate_indices":sorted(proposed),"reviewed_true_positive":len(cuts&proposed),
                "reviewed_false_positive":len((seen-cuts)&proposed),"reviewed_false_negative":len(cuts-proposed),
                "reviewed_true_negative":len((seen-cuts)-proposed),"unreviewed_candidate_indices":sorted(proposed-seen)}
    return cuts,excluded,{"scope":"reviewed_pairs_only_tuned_on_same_clip_not_heldout","reviewed_pairs":len(seen),
                          "old":performance(base),"trial":performance(suggested),"trial_thresholds":trial}


def run(i3,i4a,review,annotation,calibration,out):
    i3,i4a,review,annotation,calibration,out=map(lambda p:Path(p).resolve(),(i3,i4a,review,annotation,calibration,out))
    require(not out.exists() and not any(out.is_relative_to(x) for x in (i3,i4a,review,calibration)),
            "new output outside sources required")
    outer,inner,raw,baseline=_read_valid_i3(i3)
    prior=i4a/"candidate"
    rec=load_json(prior/"run_manifest.json")
    require(rec["phase"]=="I4A" and rec["status"]=="passed" and
            rec["video_sha256"]==outer["video_sha256"] and rec["baseline_tracking_sha256"]==outer["tracking_sha256"],
            "I4A provenance mismatch")
    for name,key in (("candidate_tracking.json","candidate_tracking_sha256"),("quality_report.json","report_sha256"),
                     ("ball_image_observations.json","ball_image_sha256")):
        require(sha256_file(prior/name)==rec[key],f"I4A hash mismatch: {name}")
    clip_path=(prior/rec["clip_path"]).resolve()
    require(clip_path.is_relative_to(prior) and sha256_file(clip_path)==rec["clip_sha256"],"I4A clip hash mismatch")
    scan_path=i4a/"scene/scene_scan.json"
    require(sha256_file(scan_path)==rec["scene_scan_sha256"],"scene hash mismatch")
    scan=load_json(scan_path)
    m=load_json(review/"review_manifest.json")
    require(m["phase"]=="I4B1" and m["status"]=="passed" and m["source_i4a_clip_sha256"]==rec["clip_sha256"] and
            m["source_i4a_report_sha256"]==rec["report_sha256"] and m["source_scene_sha256"]==rec["scene_scan_sha256"] and
            m["source_i3_tracking_sha256"]==outer["tracking_sha256"],"I4B1 source mismatch")
    a=load_json(annotation)
    old=load_json(prior/"candidate_tracking.json")
    n=len(old["frames"])
    require(n==len(baseline["frames"])==m["frame_count"],"frame count mismatch")
    cuts,excluded,trial=verify_annotation(a,review,m,scan,outer["video_sha256"],n)
    lab=load_json(calibration/"calibration_report.json")
    require(lab["status"]=="completed" and lab["video_sha256"]==outer["video_sha256"] and
            lab["annotation_sha256"]==sha256_file(annotation) and lab["applied_to_replay"] is False and
            sha256_file(calibration/"calibration_comparison.jpg")==lab["comparison_sha256"],"calibration reference mismatch")
    candidate,excluded2=apply_gate(old,a["excluded_ranges"],cuts)
    require(excluded2==excluded,"excluded range mismatch")
    stats0,stats1=observation_summary(old["frames"]),observation_summary(candidate["frames"])
    require(stats1["player_observations"]>0,"empty candidate")
    require(stats0==rec["candidate"],"I4A summary mismatch")
    removed=sum(len(old["frames"][i]["players"]) for i in excluded)
    require(stats0["player_observations"]-stats1["player_observations"]==removed,"gate changed retained points")
    ball=load_json(prior/"ball_image_observations.json")
    before_ball=len(ball["observations"])
    ball["observations"]=[v for v in ball["observations"] if v["frame_index"] not in excluded]
    ball["excluded_by_reviewed_scene_gate"]=before_ball-len(ball["observations"])
    ball["classification"]="observed_pixel_sidecar_reviewed_scene_gate_not_court_xy"
    report={"phase":"I4B2","classification":"clip_specific_reviewed_scene_gate_candidate_not_position_accuracy",
            "video_sha256":outer["video_sha256"],"annotation_sha256":sha256_file(annotation),
            "source_i4a_clip_sha256":rec["clip_sha256"],"source_i4a_tracking_sha256":rec["candidate_tracking_sha256"],
            "source_review_sha256":sha256_file(review/"review_manifest.json"),
            "calibration_report_sha256":sha256_file(calibration/"calibration_report.json"),
            "calibration_adopted":False,"reviewed_cut_indices":sorted(cuts),
            "excluded_ranges":a["excluded_ranges"],"review_scope":a["review_scope"],
            "excluded_frames":len(excluded),"retained_frames":n-len(excluded),
            "i4a_summary":stats0,"candidate_summary":stats1,"removed_player_observations":removed,
            "removed_ball_pixel_observations":before_ball-len(ball["observations"]),
            "retained_region_player_coverage":stats1["frames_with_players"]/(n-len(excluded)),
            "scene_heuristic_review":trial,
            "warnings":["Only the reviewed clip receives these range exclusions; thresholds are tuned on that clip.",
                        "Frames and clocks retained, no coordinates moved, no re-identification or ball court coordinates.",
                        "The single-frame calibration reference is not applied to trajectories."] }
    out.mkdir(parents=True,exist_ok=False)
    write_json(out/"tracking.json",candidate)
    write_json(out/"scene_review_report.json",report)
    write_json(out/"ball_image_observations.json",ball)
    manifest,clip=make_export(candidate,source_name="tracking.json",source_sha256=sha256_file(out/"tracking.json"),
                              video_sha256=outer["video_sha256"],video_source=outer["source"],
                              nominal_interval_ms=inner["timing"]["nominal_interval_ms"],
                              gap_threshold_ms=inner["timing"]["gap_threshold_ms"])
    prior_clip=load_json(clip_path)
    clip["quality"]["prior_screening"]=prior_clip["quality"]["screening"]
    clip["quality"]["scene_review"]={k:report[k] for k in ("classification","reviewed_cut_indices","excluded_ranges","review_scope",
                                      "excluded_frames","removed_player_observations","calibration_adopted","source_i4a_clip_sha256")}
    clip["quality"]["scene_review"]["report_sha256"]=sha256_file(out/"scene_review_report.json")
    clip["quality"]["warnings"].append({"code":"I4B2_REVIEWED_SCENE_GATE","message":
        f"此片段人工檢查後排除 {len(excluded)} 格非戰術畫面；原有時間軸保留。座標尚未重新校正。"})
    manifest["dataset"]["adoption_status"]="clip_specific_reviewed_scene_gate_candidate"
    entry=manifest["clips"][0];entry["label"]+=" · I4B2 鏡頭審查"
    write_json(out/"export/manifest.json",manifest)
    cpath=out/"export"/entry["path"];write_json(cpath,clip)
    receipt={"phase":"I4B2","status":"passed","video_sha256":outer["video_sha256"],
             "source_i4a_tracking_sha256":rec["candidate_tracking_sha256"],"source_i4a_clip_sha256":rec["clip_sha256"],
             "annotation_sha256":report["annotation_sha256"],"report_sha256":sha256_file(out/"scene_review_report.json"),
             "tracking_sha256":sha256_file(out/"tracking.json"),"ball_image_sha256":sha256_file(out/"ball_image_observations.json"),
             "calibration_report_sha256":report["calibration_report_sha256"],
             "clip_path":cpath.relative_to(out).as_posix(),"clip_sha256":sha256_file(cpath),
             "summary":stats1,"removed_player_observations":removed}
    write_json(out/"run_manifest.json",receipt)
    print(json.dumps(receipt,ensure_ascii=False,indent=2))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("i3-run","i4a-run","review","annotation","calibration","out"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args(argv)
    try:run(a.i3_run,a.i4a_run,a.review,a.annotation,a.calibration,a.out)
    except (ValueError,KeyError,TypeError,OSError,IndexError) as exc:p.exit(1,f"Scene gate failed: {exc}\n")


if __name__=="__main__":
    main()
