"""I4A: audit an existing I3 run and make a conservative replay candidate.

No model retraining, interpolation, re-identification, or coordinate changes.
Calibration metadata and unverified visual cut candidates are screening signals,
not ground-truth evidence of positional accuracy.
"""
from __future__ import annotations

import argparse
import collections
import copy
import json
import math
from pathlib import Path
import re

from basketball_tactics.video_adapter import make_export
from basketball_tactics.video_pipeline import sha256_file
from basketball_tactics.video_tracking_export import RAW_FILENAMES, load_json, write_json


def require(condition, message):
    if not condition:
        raise ValueError(message)


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def valid_h(h):
    if not isinstance(h, list) or len(h) != 3:
        return False
    if any(not isinstance(r, list) or len(r) != 3 or not all(finite(v) for v in r) for r in h):
        return False
    scale = max(abs(v) for row in h for v in row)
    if scale == 0:
        return False
    a,b,c = (v/scale for v in h[0])
    d,e,f = (v/scale for v in h[1])
    g,j,k = (v/scale for v in h[2])
    det = a*(e*k-f*j)-b*(d*k-f*g)+c*(d*j-e*g)
    return math.isfinite(det) and det != 0.0


def fit_reasons(record, *, min_inliers, max_reproj_cm):
    reasons = []
    n, error = record.get("inliers"), record.get("median_reproj_cm")
    if type(n) is not int or n < min_inliers:
        reasons.append("fit_insufficient_inliers")
    if not finite(error) or not 0 <= error <= max_reproj_cm:
        reasons.append("fit_reprojection_over_limit_or_unknown")
    return reasons


def calibration_screen(calibration, timestamps, candidate_cuts, *, min_inliers=6,
                       max_reproj_cm=60.0, max_propagation_ms=200):
    """Per-frame H, fit quality, propagation-anchor quality and cut boundary guard."""
    require(type(min_inliers) is int and min_inliers >= 4, "min_inliers must be >=4")
    require(finite(max_reproj_cm) and max_reproj_cm > 0, "invalid reprojection threshold")
    require(type(max_propagation_ms) is int and max_propagation_ms >= 0, "invalid propagation time")
    n = len(timestamps)
    require(isinstance(calibration, dict) and n > 0 and timestamps[0] == 0 and
            all(type(t) is int for t in timestamps) and
            all(b > a for a,b in zip(timestamps,timestamps[1:])), "invalid input timestamps/calibration")
    require(all(type(i) is int and 0 < i < n for i in candidate_cuts), "cut frame out of range")
    cuts = sorted(set(candidate_cuts))
    rows = []
    for i,t in enumerate(timestamps):
        record = calibration.get(str(i), {})
        require(isinstance(record, dict), "malformed calibration record")
        source = record.get("source")
        h_ok = valid_h(record.get("H"))
        reasons = []
        anchor = None
        elapsed = None
        if not h_ok:
            reasons.append("missing_or_invalid_homography")
        elif source == "fit":
            reasons.extend(fit_reasons(record, min_inliers=min_inliers, max_reproj_cm=max_reproj_cm))
        elif source == "propagated":
            anchor, hops = record.get("anchor"), record.get("hops")
            if (type(anchor) is not int or not 0 <= anchor < n or anchor == i or
                    type(hops) is not int or hops != abs(anchor-i)):
                reasons.append("invalid_propagation_anchor")
            else:
                elapsed = abs(t-timestamps[anchor])
                a = calibration.get(str(anchor), {})
                if not isinstance(a,dict) or a.get("source") != "fit" or not valid_h(a.get("H")):
                    reasons.append("invalid_propagation_anchor")
                elif fit_reasons(a, min_inliers=min_inliers, max_reproj_cm=max_reproj_cm):
                    reasons.append("anchor_fit_quality_rejected")
                if elapsed > max_propagation_ms:
                    reasons.append("propagation_elapsed_over_limit")
                if any(min(i,anchor)<cut<=max(i,anchor) for cut in cuts):
                    reasons.append("propagation_crosses_candidate_cut")
        else:
            reasons.append("unrecognized_calibration_source")
        rows.append({"frame_index": i, "t_ms": t, "calibration_source": source,
                     "homography_present_valid": h_ok, "anchor_frame": anchor,
                     "anchor_elapsed_ms": elapsed, "candidate_cut": i in cuts,
                     "accepted": not reasons, "reasons": reasons})
    return rows


def observation_summary(frames):
    per_frame = [len(f["players"]) for f in frames]
    ids = {p["player_id"] for f in frames for p in f["players"]}
    return {"frames": len(frames), "player_observations": sum(per_frame),
            "frames_with_players": sum(c > 0 for c in per_frame),
            "empty_player_frames": per_frame.count(0), "mean_players_per_frame": round(sum(per_frame)/len(frames),6),
            "unique_track_ids": len(ids), "track_breaks": sum(p["break_before"] for f in frames for p in f["players"]),
            "ball_observed_frames": sum(f["ball"] is not None for f in frames),
            "player_count_distribution": {str(k):v for k,v in sorted(collections.Counter(per_frame).items())}}


def screen_tracking(tracking, rows, cuts):
    """Keep a subset of observed player points; all frame clocks/IDs/xy are unchanged."""
    candidate = copy.deepcopy(tracking)
    require(len(candidate["frames"]) == len(rows), "screen length mismatch")
    last_seen = {}
    new_breaks = 0
    for i,(frame,row) in enumerate(zip(candidate["frames"],rows,strict=True)):
        require(frame["frame_index"] == row["frame_index"] == i and frame["t_ms"] == row["t_ms"],
                "screen frame mismatch")
        require(frame["ball"] is None, "I4A expects strict null-ball video input")
        before = len(frame["players"])
        if not row["accepted"]:
            frame["players"] = []
        for point in frame["players"]:
            pid = point["player_id"]
            must_break = last_seen.get(pid) != i-1 or i in cuts
            if must_break and not point["break_before"]:
                point["break_before"] = True
                new_breaks += 1
            last_seen[pid] = i
        row["original_player_count"] = before
        row["candidate_player_count"] = len(frame["players"])
        row["rejected_player_count"] = before - len(frame["players"])
    return candidate,new_breaks


def pixel_ball_observations(ball_records,timestamps,width,height,video_sha256):
    """Retain only observed image-space ball records in a separate QA file."""
    seen = set()
    observations = []
    skipped = collections.Counter()
    for row in ball_records:
        i = row.get("frame")
        require(type(i) is int and 0 <= i < len(timestamps) and i not in seen, "invalid duplicate ball frame index")
        seen.add(i)
        if row.get("status") != "observed":
            skipped[str(row.get("status"))] += 1
            continue
        xy, conf = row.get("xy"),row.get("conf")
        if (not isinstance(xy,list) or len(xy)!=2 or not all(finite(v) for v in xy) or
                not 0 <= xy[0] < width or not 0 <= xy[1] < height):
            skipped["invalid_observed_xy"] += 1
            continue
        observations.append({"frame_index":i,"t_ms":timestamps[i],"x_px":xy[0],"y_px":xy[1],
                             "detector_confidence":conf if finite(conf) and 0<=conf<=1 else None})
    require(len(seen)==len(timestamps),"raw ball records do not cover every frame")
    return {"coordinate_system":"encoded_frame_pixels_top_left", "width":width,"height":height,
            "video_sha256":video_sha256,"status":"observed_only_image_space_not_court_position",
            "observations":observations,"excluded_status_counts":dict(skipped),
            "warning":"No projection of an airborne ball onto the court; all exported court ball fields remain null."}


def _read_valid_i3(root):
    outer = load_json(root/"run_manifest.json")
    require(outer.get("phase")=="I3" and outer.get("status")=="passed" and
            all(v=="passed" for v in outer.get("stages",{}).values()),"I3 source run must have passed")
    inner = load_json(root/"pipeline/run_manifest.json")
    require(inner.get("phase")=="I2" and inner.get("status")=="passed" and
            inner.get("video_source")==outer.get("source") and inner.get("video_sha256")==outer.get("video_sha256"),
            "I3/I2 provenance mismatch")
    require(isinstance(outer.get("video_sha256"),str) and re.fullmatch(r"[a-f0-9]{64}",outer["video_sha256"]),
            "invalid video hash")
    path = root/"pipeline/tracking.json"
    require(sha256_file(path)==outer["tracking_sha256"]==inner["tracking_sha256"], "tracking hash mismatch")
    clip_path=(root/outer["clip_path"]).resolve()
    require(clip_path.is_relative_to(root.resolve()) and sha256_file(clip_path)==outer["clip_sha256"]==inner["clip_sha256"],
            "source clip hash/path mismatch")
    clip=load_json(clip_path)
    require(clip["provenance"]["video_sha256"]==outer["video_sha256"] and
            clip["provenance"]["source_file_sha256"]==outer["tracking_sha256"], "source clip provenance mismatch")
    raw=(root/"pipeline"/inner["tracker_raw_relative_dir"]).resolve()
    require(raw.is_relative_to((root/"pipeline/tracker_raw").resolve()), "raw directory outside tracker_raw")
    for name in RAW_FILENAMES:
        require(sha256_file(raw/name)==inner["raw_file_sha256"][name],f"raw hash mismatch: {name}")
    data=load_json(path)
    if outer.get("segment") is not None:
        from basketball_tactics.video_segment import validate_segment_receipt
        validate_segment_receipt(outer["source"],outer["segment"],outer["video_sha256"],len(data["frames"]))
        require(data["video_start_ms"]==outer["segment"]["first_frame_source_ms"]==clip["provenance"]["video_start_ms"],"segment source time mismatch")
    require(len(data["frames"])==inner["timing"]["decoded_frames"]==len(clip["frames"]), "source frame count mismatch")
    for f,g in zip(data["frames"],clip["frames"],strict=True):
        require(f["frame_index"]==g["frame_index"] and f["t_ms"]==g["t_ms"] and f["ball"]==g["ball"],
                "source tracking/clip frame mismatch")
        require(len(f["players"])==len(g["players"]) and all(
            all(p[k]==q[k] for k in ("player_id","team_id","x","y","break_before"))
            for p,q in zip(f["players"],g["players"],strict=True)), "source tracking/clip point mismatch")
    return outer,inner,raw,data


def run_quality(i3_run,scene_scan,out,*,min_inliers=6,max_reproj_cm=60.0,max_propagation_ms=200):
    root,out=Path(i3_run).resolve(),Path(out).resolve()
    require(not out.exists() and not out.is_relative_to(root),"new output outside I3 required")
    outer,inner,raw,tracking=_read_valid_i3(root)
    scan=load_json(scene_scan)
    timestamps=[f["t_ms"] for f in tracking["frames"]]
    require(scan.get("classification")=="unverified_scene_change_candidates" and scan.get("video_sha256")==outer["video_sha256"]
            and scan.get("frame_count")==len(timestamps), "scene scan is not aligned to I3 video")
    # Verify scan input is complete and self-consistent, not a list of alleged verified cuts.
    scores=scan.get("frame_pair_scores")
    require(isinstance(scores,list) and len(scores)==len(timestamps)-1 and
            all(row.get("frame_index")==i and type(row.get("candidate")) is bool
                for i,row in enumerate(scores,1)), "scene scan pair index mismatch")
    cuts=scan.get("candidate_frame_indices")
    require(cuts==[r["frame_index"] for r in scores if r["candidate"]],"scene cut list mismatch")
    require(scan.get("decoded_dimensions")==[outer["media"]["width"],outer["media"]["height"]],
            "decoded/encoded dimensions mismatch; do not interpret pixel coordinates")
    calibration=load_json(raw/"calib.json")
    rows=calibration_screen(calibration,timestamps,cuts,min_inliers=min_inliers,
                            max_reproj_cm=max_reproj_cm,max_propagation_ms=max_propagation_ms)
    candidate,new_breaks=screen_tracking(tracking,rows,set(cuts))
    baseline_stats,candidate_stats=observation_summary(tracking["frames"]),observation_summary(candidate["frames"])
    require(candidate_stats["player_observations"]>0,"screen removed every observation; cannot offer candidate replay")
    ball=pixel_ball_observations(load_json(raw/"ball.json"),timestamps,outer["media"]["width"],
                                outer["media"]["height"],outer["video_sha256"])
    report={"phase":"I4A","classification":"conservative_candidate_not_accuracy_ground_truth",
            "baseline_source_clip_sha256":outer["clip_sha256"],"baseline_tracking_sha256":outer["tracking_sha256"],
            "video_sha256":outer["video_sha256"],"scene_scan_sha256":sha256_file(scene_scan),
            "policy":{"min_inliers":min_inliers,"max_reproj_cm":max_reproj_cm,
                      "max_propagation_ms":max_propagation_ms,"cut_policy":"unverified_candidates_break_and_reject_cross_anchor",
                      "coordinates":"preserve_only","id_policy":"no_reidentification",
                      "ball_policy":"court_null_image_observed_sidecar"},
            "calibration_valid_h_frames":sum(r["homography_present_valid"] for r in rows),
            "screen_accepted_frames":sum(r["accepted"] for r in rows),
            "screen_rejected_frames":sum(not r["accepted"] for r in rows),
            "rejection_reason_counts":dict(collections.Counter(reason for r in rows for reason in r["reasons"])),
            "candidate_cut_indices":cuts,"new_breaks_on_retained_points":new_breaks,
            "baseline":baseline_stats,"candidate":candidate_stats,
            "retained_observation_fraction":round(candidate_stats["player_observations"]/baseline_stats["player_observations"],6),
            "ball_pixel_observations":len(ball["observations"]), "per_frame":rows,
            "warnings":["Thresholds are provisional engineering screens, not a calibrated accuracy measure.",
                        "Candidate cuts may be false positives; they do not prove a new shot.",
                        "Discarding questionable positions reduces coverage, not necessarily coordinate error.",
                        "Track IDs are anonymous fragments; same ID across shots is not a confirmed identity."]}
    out.mkdir(parents=True,exist_ok=False)
    write_json(out/"candidate_tracking.json",candidate)
    write_json(out/"quality_report.json",report)
    write_json(out/"ball_image_observations.json",ball)
    manifest,clip=make_export(candidate,source_name="candidate_tracking.json",
                              source_sha256=sha256_file(out/"candidate_tracking.json"),
                              video_sha256=outer["video_sha256"],video_source=outer["source"],
                              nominal_interval_ms=inner["timing"]["nominal_interval_ms"],
                              gap_threshold_ms=inner["timing"]["gap_threshold_ms"])
    clip["quality"]["screening"]={k:report[k] for k in (
        "classification","policy","baseline_source_clip_sha256","baseline_tracking_sha256",
        "scene_scan_sha256","screen_accepted_frames","screen_rejected_frames","candidate_cut_indices",
        "retained_observation_fraction")}
    clip["quality"]["screening"]["report_sha256"]=sha256_file(out/"quality_report.json")
    clip["quality"]["warnings"].append({"code":"I4A_SCREENED_CANDIDATE",
        "message":f"I4A 品質篩選候選：保留 {candidate_stats['player_observations']}/{baseline_stats['player_observations']} 估測觀測；尚未驗證座標精準度。"})
    for cut in cuts:
        clip["quality"]["warnings"].append({"code":"UNVERIFIED_SCENE_CANDIDATE","frame_index":cut,
                                             "message":"可能切鏡，軌跡保守中斷；待人工確認。"})
    entry=manifest["clips"][0]
    entry["label"] += " · I4A 品質篩選候選"
    manifest["dataset"]["adoption_status"]="local_video_quality_screen_candidate"
    for doc in (manifest,clip):
        require(len(json.dumps(doc,ensure_ascii=False,indent=2,allow_nan=False).encode("utf-8"))+1<=10*1024*1024,
                "quality candidate exceeds preview size limit")
    write_json(out/"export/manifest.json",manifest)
    clip_path=out/"export"/entry["path"]
    write_json(clip_path,clip)
    receipt={"phase":"I4A","status":"passed","classification":report["classification"],
             "source_i3_run":str(root),"video_sha256":outer["video_sha256"],
             "baseline_tracking_sha256":outer["tracking_sha256"],
             "baseline_clip_sha256":outer["clip_sha256"],
             "scene_scan_sha256":report["scene_scan_sha256"],
             "report_sha256":sha256_file(out/"quality_report.json"),
             "candidate_tracking_sha256":sha256_file(out/"candidate_tracking.json"),
             "ball_image_sha256":sha256_file(out/"ball_image_observations.json"),
             "clip_path":clip_path.relative_to(out).as_posix(),"clip_sha256":sha256_file(clip_path),
             "baseline":baseline_stats,"candidate":candidate_stats}
    write_json(out/"run_manifest.json",receipt)
    print(json.dumps(receipt,ensure_ascii=False,indent=2))
    return receipt


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--i3-run",type=Path,required=True)
    p.add_argument("--scene-scan",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--min-inliers",type=int,default=6)
    p.add_argument("--max-reproj-cm",type=float,default=60.0)
    p.add_argument("--max-propagation-ms",type=int,default=200)
    args=p.parse_args(argv)
    try:
        run_quality(args.i3_run,args.scene_scan,args.out,min_inliers=args.min_inliers,
                    max_reproj_cm=args.max_reproj_cm,max_propagation_ms=args.max_propagation_ms)
    except (ValueError,OSError,KeyError,TypeError,OverflowError) as exc:
        p.exit(1,f"I4A quality screening failed: {exc}\n")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
