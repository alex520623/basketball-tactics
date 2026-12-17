"""I9A: offline trajectory-gap hypotheses; never publish as observations."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import math
from pathlib import Path

import numpy as np

from basketball_tactics.video_pipeline import sha256_file
from basketball_tactics.video_quality import _read_valid_i3, require, screen_tracking
from basketball_tactics.video_tracking_export import (
    convert_coordinates, load_json, tracking_from_raw, write_json,
)
from basketball_tactics.web_import import verify_result, verified_bytes
import json

HORIZONS = (120, 200, 400)  # elapsed milliseconds BETWEEN observed endpoints
METHODS = ("baseline", "linear", "kalman", "kalman_rts")
SIGMA_MEASUREMENT_FT = 1.0
SIGMA_ACCELERATION_FT_S2 = 20.0
MAX_SPEED_FT_S = 35.0  # provisional plausibility guard, not ground truth
CONTEXT = 6
MIN_HISTORY = 3
MIN_FUTURE = 2


def predict_window(times_ms, points, left, right):
    """Predict ONLY missing samples left+1:right; no masked targets read.

    A causal constant-velocity KF has past context only; RTS uses both sides.
    Times are measured at actual sample timestamps, not a fixed nominal FPS.
    """
    t = np.asarray(times_ms, dtype=float) / 1000
    require(len(t) == len(points) and np.all(np.diff(t) > 0)
            and left >= 2 and right >= left+2 and right < len(t)-1,
            "invalid bracket or timestamp grid")
    require(all(p is None for p in points[left+1:right]), "masked positions must be absent")
    require(all(p is not None for p in points[:left+1]+points[right:]), "context must be observed")
    H = np.array([[1.,0,0,0],[0,1.,0,0]])
    I = np.eye(4)
    R = np.eye(2)*SIGMA_MEASUREMENT_FT**2
    first = points[0]
    x = np.array([*first, 0., 0.])
    P = np.diag([SIGMA_MEASUREMENT_FT**2]*2+[100.]*2)
    filtered_x, filtered_P = [x.copy()], [P.copy()]
    predicted_x, predicted_P, transitions = [None], [None], [None]
    for k in range(1,len(t)):
        dt = t[k]-t[k-1]
        F = np.array([[1,0,dt,0],[0,1,0,dt],[0,0,1,0],[0,0,0,1]],dtype=float)
        G = np.array([[dt*dt/2,0],[0,dt*dt/2],[dt,0],[0,dt]])
        Q = SIGMA_ACCELERATION_FT_S2**2 * (G @ G.T)
        x, P = F @ x, F @ P @ F.T + Q
        predicted_x.append(x.copy()); predicted_P.append(P.copy()); transitions.append(F)
        if points[k] is not None:
            K = np.linalg.solve(H @ P @ H.T + R, H @ P).T
            x = x+K @ (np.asarray(points[k])-H@x)
            A = I-K@H
            P = A@P@A.T+K@R@K.T
            P = (P+P.T)/2
        filtered_x.append(x.copy()); filtered_P.append(P.copy())
    smoothed = [p.copy() for p in filtered_x]
    # State-only RTS backward recursion; covariance of smoothed state isn't exported.
    for k in range(len(t)-2,-1,-1):
        C = np.linalg.solve(predicted_P[k+1], transitions[k+1] @ filtered_P[k]).T
        smoothed[k] = filtered_x[k]+C@(smoothed[k+1]-predicted_x[k+1])
    idx = range(left+1,right)
    a,b = np.asarray(points[left]),np.asarray(points[right])
    return {
        "linear": [(a+(b-a)*(t[k]-t[left])/(t[right]-t[left])).tolist() for k in idx],
        "kalman": [filtered_x[k][:2].tolist() for k in idx],
        "kalman_rts": [smoothed[k][:2].tolist() for k in idx],
    }


def in_court(p):
    return len(p)==2 and all(math.isfinite(v) for v in p) and 0<=p[0]<=94 and 0<=p[1]<=50


def positions_ok(times, points):
    return (all(in_court(p) for p in points) and
            all(math.dist(a,b)*1000/(tb-ta)<=MAX_SPEED_FT_S
                for a,b,ta,tb in zip(points,points[1:],times,times[1:])))


def empty_scores():
    return {m: {"errors": [], "out_of_court": 0} for m in METHODS}


def score_summary(stats, total):
    result = {}
    for m,s in stats.items():
        e = np.asarray(s["errors"], dtype=float)
        result[m] = {"targets":total,"predicted":len(e),"coverage":len(e)/total if total else None,
                     "mae_euclidean_ft":float(e.mean()) if len(e) else None,
                     "rmse_euclidean_ft":float(np.sqrt(np.mean(e**2))) if len(e) else None,
                     "p95_euclidean_ft":float(np.percentile(e,95)) if len(e) else None,
                     "out_of_court_predictions":s["out_of_court"]}
    return result


def add_scores(stats,predictions,truth):
    for m,pred in predictions.items():
        require(len(pred)==len(truth) and all(all(math.isfinite(v) for v in p) for p in pred),
                "nonfinite or incomplete prediction")
        stats[m]["errors"].extend(math.dist(a,b) for a,b in zip(pred,truth))
        stats[m]["out_of_court"] += sum(not in_court(p) for p in pred)


def collect_runs(track, accepted, cuts, segments, raw_pos):
    """Continuous observed runs, with raw numeric values available."""
    runs=[]
    for i,p in sorted(track.items()):
        if not accepted[i] or i in cuts or i not in segments or i not in raw_pos:
            continue
        if (not runs or i!=runs[-1][-1]+1 or p["break_before"]
                or p["team_id"]!=track[runs[-1][-1]]["team_id"]
                or segments[i]!=segments[runs[-1][-1]]):
            runs.append([])
        runs[-1].append(i)
    return runs


def benchmark(tracks, times, accepted, cuts, segments, raw_xy):
    """Disjoint target windows per horizon, identical masked samples for each method/input."""
    results={}
    for horizon in HORIZONS:
        stats={kind:empty_scores() for kind in ("raw_projected","screened_smoothed")}
        windows=[]
        for pid,track in sorted(tracks.items()):
            for run in collect_runs(track,accepted,cuts,segments[pid],raw_xy[pid]):
                # At least 3 earlier observations and 2 observed right-side samples.
                left=MIN_HISTORY-1
                while left+MIN_FUTURE+1 < len(run):
                    right=left+1
                    while right+1<=len(run)-MIN_FUTURE and times[run[right+1]]-times[run[left]]<=horizon:
                        right+=1
                    if right-left<2:
                        left+=1
                        continue
                    # Only evaluate masks near their stated horizon (or report no samples).
                    span=times[run[right]]-times[run[left]]
                    if span < horizon*0.6:
                        left+=1
                        continue
                    begin=max(0,left-CONTEXT+1); end=min(len(run),right+CONTEXT)
                    inds=run[begin:end]; l=left-begin; r=right-begin
                    for kind,values in (
                        ("raw_projected",[raw_xy[pid][i] for i in inds]),
                        ("screened_smoothed",[[track[i]["x"],track[i]["y"]] for i in inds]),
                    ):
                        truth=values[l+1:r]
                        masked=values[:l+1]+[None]*(r-l-1)+values[r:]
                        add_scores(stats[kind],predict_window([times[i] for i in inds],masked,l,r),truth)
                    windows.append({"player_id":pid,"left_frame":run[left],"right_frame":run[right],
                                    "endpoint_span_ms":span,"target_count":right-left-1})
                    left=right  # target windows never overlap at this horizon
        total=sum(w["target_count"] for w in windows)
        results[str(horizon)]={"windows":windows,"target_count":total,"window_count":len(windows),
                               "scores":{k:score_summary(v,total) for k,v in stats.items()}}
    return results


def propose(tracks,times,accepted,cuts,segments,raw_rows):
    """Only bracketed short holes with verified upstream segment and screen continuity.
    Actual predictions are hypotheses; no data concerning a missing player's identity is established.
    """
    candidates=[]; rejected=Counter(); gaps=0
    for pid,track in sorted(tracks.items()):
        indices=sorted(track)
        for a,b in zip(indices,indices[1:]):
            if b==a+1: continue
            gaps+=1
            span=times[b]-times[a]
            if span>max(HORIZONS): rejected["long_gap"]+=1; continue
            if not all(accepted[i] and i not in cuts for i in range(a,b+1)):
                rejected["screen_or_cut"]+=1; continue
            team=track[a]["team_id"]; seg=segments[pid].get(a)
            if seg is None or segments[pid].get(b)!=seg or track[b]["team_id"]!=team:
                rejected["upstream_segment_or_team_change"]+=1; continue
            # A discarded status-0 projection must not be silently 'fixed'.
            if any(i in raw_rows[pid] and (raw_rows[pid][i][0]!=1 or raw_rows[pid][i][1]!=seg)
                   for i in range(a+1,b)):
                rejected["discarded_projection_or_segment_change"]+=1; continue
            prefix=[a]; suffix=[b]
            def adjacent(i,j):
                return (i in track and j in track and accepted[i] and accepted[j]
                        and i not in cuts and j not in cuts and not track[j]["break_before"]
                        and segments[pid].get(i)==seg==segments[pid].get(j)
                        and track[i]["team_id"]==team==track[j]["team_id"])
            while len(prefix)<CONTEXT and prefix[0]>0 and adjacent(prefix[0]-1,prefix[0]):
                prefix.insert(0,prefix[0]-1)
            while len(suffix)<CONTEXT and suffix[-1]+1<len(times) and adjacent(suffix[-1],suffix[-1]+1):
                suffix.append(suffix[-1]+1)
            if len(prefix)<MIN_HISTORY or len(suffix)<MIN_FUTURE:
                rejected["insufficient_context"]+=1; continue
            inds=prefix+list(range(a+1,b))+suffix
            points=[[track[i]["x"],track[i]["y"]] if i in track else None for i in inds]
            if not positions_ok([times[a],times[b]], [points[len(prefix)-1],points[len(prefix)+b-a-1]]):
                rejected["implausible_endpoint_motion"]+=1; continue
            predictions=predict_window([times[i] for i in inds],points,len(prefix)-1,len(prefix)+b-a-1)
            methods={}
            for m,pred in predictions.items():
                safe=positions_ok([times[i] for i in range(a,b+1)],
                                  [[track[a]["x"],track[a]["y"]],*pred,[track[b]["x"],track[b]["y"]]])
                methods[m]={"status":"candidate" if safe else "rejected_plausibility",
                            "points":[{"frame_index":i,"t_ms":times[i],"x":float(x),"y":float(y),
                                       "observation_status":"imputed_hypothesis"}
                                      for i,(x,y) in zip(range(a+1,b),pred)] if safe else []}
            candidates.append({"player_id":pid,"team_id":team,"left_frame":a,"right_frame":b,
                               "endpoint_span_ms":span,"missing_frames":b-a-1,"methods":methods})
    return {"internal_gaps":gaps,"tested_gaps":len(candidates),"rejected_gap_counts":dict(rejected),
            "candidate_gap_count_by_horizon":{str(h):sum(g["endpoint_span_ms"]<=h for g in candidates) for h in HORIZONS},
            "accepted_candidate_points_by_horizon":{
                str(h):{m:sum(len(g["methods"][m]["points"]) for g in candidates if g["endpoint_span_ms"]<=h)
                        for m in METHODS[1:]} for h in HORIZONS},
            "gaps":candidates}


def _load_inputs(root):
    """Reproduce the screened and upstream source before making any hypotheses."""
    root=Path(root).resolve(strict=True)
    receipt,entry=verify_result(root)
    i3=Path(receipt["i3_run"]).resolve(strict=True)
    outer,inner,raw,baseline=_read_valid_i3(i3)
    require(outer["video_sha256"]==receipt["video_sha256"] and outer["source"]==receipt["source"],
            "I3 provenance mismatch")
    tracking=json.loads(verified_bytes(root,receipt["outputs"]["tracking"],"screened/candidate_tracking.json"))
    q=json.loads(verified_bytes(root,receipt["outputs"]["quality_report"],"screened/quality_report.json"))
    times=[f["t_ms"] for f in tracking["frames"]]
    rows=q["per_frame"]; cuts=set(q["candidate_cut_indices"])
    require(tracking["coordinate_system"]==baseline["coordinate_system"] and
            tracking["coordinate_system"]["unit"]=="ft" and
            tracking["coordinate_system"]["court_length"]==94 and tracking["coordinate_system"]["court_width"]==50,
            "unsupported coordinate system")
    require(q["baseline_tracking_sha256"]==outer["tracking_sha256"] and
            q["scene_scan_sha256"]==receipt["outputs"]["scene_scan"]["sha256"],"screen provenance mismatch")
    reproduced,_=screen_tracking(baseline,rows,cuts)
    require(reproduced==tracking,"screen reproduction mismatch")
    rebuilt,mapping=tracking_from_raw(raw,times,clip_id=baseline["clip_id"],
                                      source_video=baseline["source_video"],team0_id=inner["team0_id"])
    require(rebuilt["frames"]==baseline["frames"],"raw observation reproduction mismatch")
    tracks=defaultdict(dict); segments=defaultdict(dict); raw_xy=defaultdict(dict); raw_rows=defaultdict(dict)
    for f in tracking["frames"]:
        for p in f["players"]:
            tracks[p["player_id"]][f["frame_index"]]=p
    source_ids={r["source_track_id"]:r["player_id"] for r in mapping["player_id_mapping"]}
    for tr in load_json(raw/"analysis.json")["tracks"]:
        pid=source_ids.get(tr["track_id"])
        if pid not in tracks: continue
        for i,x,y,status,seg in tr["court_trajectory_smoothed_cm"]:
            require(i not in raw_rows[pid],"duplicate raw smoothed frame")
            raw_rows[pid][i]=(status,seg)
            if i in tracks[pid] and type(status) is int and status==0 and type(seg) is int:
                require(convert_coordinates(x,y)==(tracks[pid][i]["x"],tracks[pid][i]["y"]),
                        "screened xy differs from raw smoothed coordinates")
                segments[pid][i]=seg
        for i,x,y in tr["court_trajectory_cm"]:
            xy=convert_coordinates(x,y)
            if xy is None and i not in tracks[pid]:
                raw_rows[pid][i]=(None,None)  # explicit invalid upstream projection
            if i in segments[pid] and xy is not None:
                require(i not in raw_xy[pid],"duplicate raw projected frame")
                raw_xy[pid][i]=list(xy)
    # Some anonymous tracks may have no eligible raw context; retain in diagnostics.
    accepted=[r["accepted"] is True and r["homography_present_valid"] is True for r in rows]
    return receipt,entry,inner,tracking,times,tracks,accepted,cuts,segments,raw_rows,raw_xy


def _policy():
    return {"endpoint_span_ms":list(HORIZONS),"measurement_sigma_ft":SIGMA_MEASUREMENT_FT,
            "acceleration_sigma_ft_s2":SIGMA_ACCELERATION_FT_S2,"max_speed_ft_s":MAX_SPEED_FT_S,
            "max_context_observations_per_side":CONTEXT,"minimum_left":MIN_HISTORY,"minimum_right":MIN_FUTURE,
            "mask_min_fraction_of_horizon":0.6,"no_extrapolation":True,"ball_policy":"unchanged_null"}


def _input_summary(times,tracks,raw_xy,cuts):
    return {"frames":len(times),"observed_points":sum(map(len,tracks.values())),
            "observed_points_with_raw_projected_xy":sum(map(len,raw_xy.values())),
            "ids":len(tracks),"candidate_cut_count":len(cuts)}


def build_repair_document(root):
    """Read-only I9B sidecar. No benchmark, no merge, no new files, no LLM calls."""
    receipt,entry,inner,tracking,times,tracks,accepted,cuts,segments,raw_rows,raw_xy=_load_inputs(root)
    proposals=propose(tracks,times,accepted,cuts,segments,raw_rows)
    methods=("linear","kalman_rts")
    for gap in proposals["gaps"]:
        gap["methods"]={m:gap["methods"][m] for m in methods}
    for counts in proposals["accepted_candidate_points_by_horizon"].values():
        counts.pop("kalman")
    return {
        "phase":"I9B","classification":"experimental_imputed_hypotheses_not_observations",
        "clip_id":entry["clip_id"],"tracking_clip_id":tracking["clip_id"],
        "source":receipt["source"],"video_sha256":receipt["video_sha256"],
        "viewer_clip_sha256":receipt["outputs"]["viewer_clip"]["sha256"],
        "tracking_sha256":receipt["outputs"]["tracking"]["sha256"],
        "quality_sha256":receipt["outputs"]["quality_report"]["sha256"],
        "raw_analysis_sha256":inner["raw_file_sha256"]["analysis.json"],
        "coordinate_system":tracking["coordinate_system"],"video_start_ms":tracking["video_start_ms"],
        "methods":list(methods),"default_preview":{"method":"linear","endpoint_span_ms":120},
        "policy":_policy(),"input_summary":_input_summary(times,tracks,raw_xy,cuts),
        "real_gap_hypotheses":proposals,
        "warnings":["All candidate coordinates are imputed hypotheses, not observations or ground truth.",
                    "The default is conservative linear interpolation (120 ms inclusive endpoint span); other settings are exploratory.",
                    "The I9A pseudo-mask sample selection depends on upstream smoothing; no measured gain in actual positional accuracy.",
                    "Never merge into observed tracking, tactical evidence or LLM inputs. No ball inference or identity merging."]}


def evaluate(root,out):
    root=Path(root).resolve(strict=True); out=Path(out).resolve()
    receipt,_=verify_result(root)
    i3=Path(receipt["i3_run"]).resolve(strict=True)
    require(not out.exists() and not out.is_relative_to(root) and not out.is_relative_to(i3),
            "new output file outside import/I3 required")
    receipt,entry,inner,tracking,times,tracks,accepted,cuts,segments,raw_rows,raw_xy=_load_inputs(root)
    b=benchmark(tracks,times,accepted,cuts,segments,raw_xy)
    proposals=propose(tracks,times,accepted,cuts,segments,raw_rows)
    report={"phase":"I9A","status":"evaluated","classification":"offline_pseudo_mask_and_imputed_hypotheses_not_validated_accuracy",
            "clip_id":tracking["clip_id"],"source":receipt["source"],"video_sha256":receipt["video_sha256"],
            "tracking_sha256":receipt["outputs"]["tracking"]["sha256"],
            "quality_sha256":receipt["outputs"]["quality_report"]["sha256"],
            "raw_analysis_sha256":inner["raw_file_sha256"]["analysis.json"],
            "policy":_policy(),
            "input_summary":_input_summary(times,tracks,raw_xy,cuts),
            "pseudo_mask":b,"real_gap_hypotheses":proposals,
            "warnings":[
                "Pseudo-targets are tracker projections, not independently annotated ground truth.",
                "Upstream smoothing and status-0 selection used full-track information; screened comparison is optimistic and raw selection may still be biased.",
                "No model selected, no changes to original tracking, replay, evidence, or LLM analysis.",
                "Same anonymous ID and upstream segment do not prove the same athlete; no merging or ball inference.",
                "Candidate gates and noise settings are provisional and not fitted to held-out truth."]}
    write_json(out,report)
    print(json.dumps({"clip_id":report["clip_id"],"input_summary":report["input_summary"],
                      "mask_counts":{h:v["target_count"] for h,v in b.items()},
                      "gaps":{k:v for k,v in proposals.items() if k!="gaps"}},ensure_ascii=False,indent=2))
    return report


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--i5b-root",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args(argv)
    try: evaluate(args.i5b_root,args.out)
    except (OSError,ValueError,KeyError,TypeError,RuntimeError,np.linalg.LinAlgError) as e:
        p.exit(1,f"I9A failed: {e}\n")
    return 0


if __name__=="__main__":
    raise SystemExit(main())
