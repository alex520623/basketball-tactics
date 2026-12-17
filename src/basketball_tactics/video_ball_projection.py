"""I10R5: offline ball image-to-court plane proxy and numeric display sidecar.

No 3D ball, true grounded position, possession, passes, tactical evidence,
external requests, or edits to the accepted I5B and R3/R4 files.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left
from collections import Counter
from copy import deepcopy

import json
import math
from pathlib import Path

from basketball_tactics.video_full_roster import (
    VERSION as DISPLAY_VERSION, build_verified_document, json_bytes, sha,
)
from basketball_tactics.video_quality import (
    _read_valid_i3, calibration_screen, pixel_ball_observations, screen_tracking,
    valid_h, require, finite,
)
from basketball_tactics.video_tracking_export import (
    convert_coordinates, load_json,
)
from basketball_tactics.shorts_source import is_segment

VERSION = "video-ball-plane-proxy-1.0.0"
MIN_CONFIDENCE = 0.30
MAX_SPAN_MS = 450
MAX_PROXY_SPEED_FT_S = 120.0
MIN_CHAIN_ANCHORS = 2
SOURCES = ("ball_plane_projection", "ball_linear_interpolation",
           "ball_backward_hold", "ball_forward_hold",
           "ball_blocked_gap_hold", "hypothetical_ball")


def project_ball(x, y, h):
    """Apply verified legacy image -> court cm H, then same cm -> ft as players."""
    if not (finite(x) and finite(y) and valid_h(h)):
        return None, "invalid_h_or_pixel"
    scale=max(abs(v) for row in h for v in row)
    a=[[v/scale for v in row] for row in h]
    p=(x,y,1)
    r=[sum(a[i][j]*p[j] for j in range(3)) for i in range(3)]
    mag=sum(abs(a[2][j]*p[j]) for j in range(3))
    if not all(math.isfinite(v) for v in r) or mag==0 or abs(r[2])<=1e-9*mag:
        return None,"projection_near_horizon"
    cm=(r[0]/r[2],r[1]/r[2])
    xy=convert_coordinates(*cm)
    if xy is None:
        return None,"projection_outside_court"
    return xy,None


def _edge(a,b,times,accepted):
    dt=times[b["frame_index"]]-times[a["frame_index"]]
    if dt<=0 or dt>MAX_SPAN_MS:
        return False
    if not all(accepted[i] for i in range(a["frame_index"],b["frame_index"]+1)):
        return False
    return math.dist(a["projected_xy_ft"],b["projected_xy_ft"])*1000/dt<=MAX_PROXY_SPEED_FT_S


def _candidate_blocks(candidates,times,accepted):
    """Break at long detection gaps and any rejected calibration in between."""
    blocks=[]
    for x in candidates:
        if not blocks:
            blocks.append([x]);continue
        a,b=blocks[-1][-1]["frame_index"],x["frame_index"]
        if times[b]-times[a]>MAX_SPAN_MS or not all(accepted[a:b+1]):
            blocks.append([x])
        else:
            blocks[-1].append(x)
    return blocks


def _best_chain(block,times,accepted):
    """Max number of compatible anchors, then confidence; deterministic ties."""
    if not block:
        return []
    lengths=[1]*len(block)
    scores=[p["detector_confidence"] for p in block]
    prev=[None]*len(block)
    for j,b in enumerate(block):
        for i in range(j-1,-1,-1):
            a=block[i]
            if times[b["frame_index"]]-times[a["frame_index"]]>MAX_SPAN_MS:
                break
            if not _edge(a,b,times,accepted):
                continue
            alt=(lengths[i]+1,scores[i]+b["detector_confidence"])
            if alt>(lengths[j],scores[j]):
                lengths[j],scores[j]=alt
                prev[j]=i
    last=max(range(len(block)),key=lambda k:(lengths[k],scores[k],-k))
    if lengths[last]<MIN_CHAIN_ANCHORS:
        return []
    chain=[]
    while last is not None:
        chain.append(block[last])
        last=prev[last]
    return list(reversed(chain))


def _fill_shot(frames,shot,anchors,times,accepted):
    """Fill numeric display only. No interpolation through bad/long gaps or cuts."""
    ai=sorted(anchors)
    rows=[]
    last_link=None
    a,b=shot["start_frame_index"],shot["end_frame_index"]
    for i in range(a,b+1):
        j=bisect_left(ai,i)
        refs=[]
        link=None
        if not ai:
            xy=(47.,25.); src="hypothetical_ball"
        elif j<len(ai) and ai[j]==i:
            x=anchors[i];xy=x["projected_xy_ft"];src="ball_plane_projection";refs=[i]
            link=x["chain_id"]
        elif j==0:
            refs=[ai[0]];xy=anchors[ai[0]]["projected_xy_ft"];src="ball_backward_hold"
        elif j==len(ai):
            refs=[ai[-1]];xy=anchors[ai[-1]]["projected_xy_ft"];src="ball_forward_hold"
        else:
            left,right=ai[j-1],ai[j]
            l,r=anchors[left],anchors[right]
            if l["chain_id"]==r["chain_id"] and _edge(l,r,times,accepted):
                t=(times[i]-times[left])/(times[right]-times[left])
                xy=tuple(x+(y-x)*t for x,y in zip(l["projected_xy_ft"],r["projected_xy_ft"]))
                refs=[left,right];src="ball_linear_interpolation";link=l["chain_id"]
            else:
                near=min((left,right),key=lambda k:(abs(times[i]-times[k]),k))
                refs=[near];xy=anchors[near]["projected_xy_ft"];src="ball_blocked_gap_hold"
        require(0<=xy[0]<=94 and 0<=xy[1]<=50,"ball display bounds")
        broken=link is None or link!=last_link or i==a
        ball={"x":xy[0],"y":xy[1],"z":None,"break_before":broken,"position_source":src,
              "anchor_refs":[{"frame_index":n,"chain_id":anchors[n]["chain_id"]} for n in refs],
              "chain_id":link,"accuracy_validated":False}
        rows.append(ball)
        last_link=link
    return rows


def build_proxy(display, pixels, calibration, rows):
    """Pure deterministic experiment, retaining the exact R3/R4 player frames."""
    require(display["kind"]==DISPLAY_VERSION and
            display["scope"]=="display_only_not_tactical_evidence" and
            display["policy"]["use_for_tactical_evidence"] is False and
            display["policy"]["accuracy_validated"] is False,"invalid R3/R4 input")
    frames=display["frames"];n=len(frames)
    times=[f["t_ms"] for f in frames]
    require(n>0 and len(rows)==n and times[0]==0 and all(f["frame_index"]==i and
             len(f["players"])==10 and f["ball"]["position_source"]=="hypothetical_ball"
             for i,f in enumerate(frames)) and all(b>a for a,b in zip(times,times[1:])),
             "invalid display timeline")
    require(pixels["coordinate_system"]=="encoded_frame_pixels_top_left" and
            pixels["status"]=="observed_only_image_space_not_court_position" and
            pixels["video_sha256"]==display["source_hashes"]["video_sha256"] and
            type(pixels["width"]) is int and pixels["width"]>0 and
            type(pixels["height"]) is int and pixels["height"]>0,"pixel provenance mismatch")
    require(all(r["frame_index"]==i and r["t_ms"]==times[i] and
                type(r["accepted"]) is bool and type(r["homography_present_valid"]) is bool
                for i,r in enumerate(rows)), "calibration screen timeline mismatch")
    accepted=[r["accepted"] and r["homography_present_valid"] for r in rows]
    obs={}
    for p in pixels["observations"]:
        i=p["frame_index"];x,y=p["x_px"],p["y_px"]
        require(type(i) is int and 0<=i<n and i not in obs and p["t_ms"]==times[i]
                and finite(x) and finite(y) and 0<=x<pixels["width"] and 0<=y<pixels["height"],
                "invalid image observation")
        rec={"frame_index":i,"t_ms":times[i],"image_xy_px":[x,y],
             "detector_confidence":p["detector_confidence"],
             "calibration_source":rows[i]["calibration_source"],
             "projected_xy_ft":None,"status":"candidate","rejection_reason":None,"chain_id":None}
        if not accepted[i]:
            rec["rejection_reason"]="calibration_screen_rejected"
        elif not finite(rec["detector_confidence"]) or not MIN_CONFIDENCE<=rec["detector_confidence"]<=1:
            rec["rejection_reason"]="detector_confidence_below_gate_or_unknown"
        else:
            xy,reason=project_ball(x,y,calibration.get(str(i),{}).get("H"))
            rec["projected_xy_ft"]=list(xy) if xy else None
            rec["rejection_reason"]=reason
        if rec["rejection_reason"]:
            rec["status"]="rejected"
        obs[i]=rec
    result=deepcopy(display)
    result.update(kind=VERSION,scope="display_only_not_tactical_evidence",
                  base_full_roster_sha256=sha(json_bytes(display)))
    result["policy"].update(ball_policy="screened_image_center_to_court_plane_proxy",
                            min_detector_confidence=MIN_CONFIDENCE,max_anchor_span_ms=MAX_SPAN_MS,
                            max_proxy_speed_ft_s=MAX_PROXY_SPEED_FT_S,min_chain_anchors=MIN_CHAIN_ANCHORS,
                            height_assumption="z_unknown_not_ground_truth")
    result["base_display_summary"]=deepcopy(display["summary"])
    counts=Counter(); selected_total=0; nchain=0; shot_summaries=[]
    end=-1
    for shot in result["shots"]:
        a,b=shot["start_frame_index"],shot["end_frame_index"]
        require(type(a) is int and type(b) is int and a==end+1 and a<=b<n and
                all(f["shot_id"]==shot["shot_id"] for f in frames[a:b+1]),"invalid shot coverage")
        end=b
        candidates=[obs[i] for i in sorted(obs) if a<=i<=b and obs[i]["status"]=="candidate"]
        selected={}
        for block in _candidate_blocks(candidates,times,accepted):
            chain=_best_chain(block,times,accepted)
            if chain:
                nchain+=1
                for x in chain:
                    x.update(status="selected_proxy_anchor",chain_id=nchain)
                    selected[x["frame_index"]]=x
            for x in block:
                if x["status"]=="candidate":
                    x.update(status="rejected",rejection_reason="temporal_inconsistent_or_unconfirmed")
        balls=_fill_shot(frames,shot,selected,times,accepted)
        for i,new in enumerate(balls,a):
            result["frames"][i]["ball"]=new
            result["frames"][i]["ball_status"]="unobserved_display_placeholder" if new["position_source"]=="hypothetical_ball" else "estimated_plane_proxy_not_ball_truth"
        c=Counter(p["position_source"] for p in balls)
        counts.update(c);selected_total+=len(selected)
        shot_summaries.append({"shot_id":shot["shot_id"],"start_frame_index":a,"end_frame_index":b,
                               "selected_proxy_anchors":len(selected),"ball_position_sources":{s:c[s] for s in SOURCES}})
    require(end==n-1 and sum(counts.values())==n and counts["ball_plane_projection"]==selected_total,
            "ball count mismatch")
    require(all(x["status"] in ("rejected","selected_proxy_anchor") for x in obs.values()),
            "unprocessed candidate")
    rejects=Counter(x["rejection_reason"] for x in obs.values() if x["status"]=="rejected")
    require(selected_total+sum(rejects.values())==len(obs),"pixel count mismatch")
    result["ball_diagnostics"]={"pixel_observations":len(obs),"selected_proxy_anchors":selected_total,
        "rejected_pixel_observations":sum(rejects.values()),"rejection_reasons":dict(rejects),
        "coherent_chains":nchain,"projection_candidates_in_bounds":sum(x["projected_xy_ft"] is not None for x in obs.values()),
        "ball_position_sources":{s:counts[s] for s in SOURCES},"by_shot":shot_summaries}
    result["ball_image_audit"]=[obs[i] for i in sorted(obs)]
    result["summary"].update(ball_observed_frames=0,numeric_ball_frames=n,
        placeholder_ball_frames=counts["hypothetical_ball"],fully_positioned_10plus1_frames=n,
        ball_plane_proxy_anchor_frames=selected_total,ball_position_source_counts={s:counts[s] for s in SOURCES},
        ball_proxy_or_interpolated_frames=selected_total+counts["ball_linear_interpolation"],
        ball_held_frames=sum(counts[s] for s in SOURCES[2:5]),accuracy_validated=False)
    require(all(f["players"]==g["players"] for f,g in zip(result["frames"],frames,strict=True)),
            "player reconstruction changed")
    return result


def build_verified_proxy(root):
    """Reproduce I5B quality and pixel sidecars from hashed original I3 files."""
    from basketball_tactics.web_import import verify_result, verified_bytes
    root=Path(root).resolve(strict=True)
    receipt,entry=verify_result(root)
    require(is_segment(receipt["source"]), "full-video segment required")
    i3=Path(receipt["i3_run"]).resolve(strict=True)
    outer,inner,raw,baseline=_read_valid_i3(i3)
    require(outer["video_sha256"]==receipt["video_sha256"] and
            outer["source"]==receipt["source"] and outer["segment"]==receipt["segment"],
            "I3/import provenance mismatch")
    q=json.loads(verified_bytes(root,receipt["outputs"]["quality_report"],"screened/quality_report.json"))
    tracking=json.loads(verified_bytes(root,receipt["outputs"]["tracking"],"screened/candidate_tracking.json"))
    pixels=json.loads(verified_bytes(root,receipt["outputs"]["ball_image_observations"],"screened/ball_image_observations.json"))
    calibration=load_json(raw/"calib.json")
    times=[f["t_ms"] for f in baseline["frames"]]
    require(q["video_sha256"]==receipt["video_sha256"] and q["baseline_tracking_sha256"]==outer["tracking_sha256"]
            and q["scene_scan_sha256"]==receipt["outputs"]["scene_scan"]["sha256"], "quality provenance mismatch")
    policy=q["policy"]
    cuts=q["candidate_cut_indices"]
    screen=calibration_screen(calibration,times,cuts,min_inliers=policy["min_inliers"],
                              max_reproj_cm=policy["max_reproj_cm"],max_propagation_ms=policy["max_propagation_ms"])
    reproduced,_=screen_tracking(baseline,screen,set(cuts))
    require(reproduced==tracking and screen==q["per_frame"],"screen reproduction mismatch")
    media=outer["media"]
    repro_pixels=pixel_ball_observations(load_json(raw/"ball.json"),times,media["width"],media["height"],outer["video_sha256"])
    require(repro_pixels==pixels and len(pixels["observations"])==receipt["summary"]["ball_pixel_observations"],
            "ball image observation reproduction mismatch")
    display=build_verified_document(root)
    result=build_proxy(display,pixels,calibration,screen)
    result["source_hashes"].update(ball_image_sha256=receipt["outputs"]["ball_image_observations"]["sha256"],
                                   raw_calibration_sha256=inner["raw_file_sha256"]["calib.json"],
                                   raw_ball_sha256=inner["raw_file_sha256"]["ball.json"])
    return result


def main(argv=None):
    p=argparse.ArgumentParser(description="Offline ball court-plane proxy evaluation (display-only)")
    p.add_argument("--i5b-root",required=True)
    p.add_argument("--out",required=True)
    p.add_argument("--summary-out",required=True)
    a=p.parse_args(argv)
    try:
        root=Path(a.i5b_root).resolve(strict=True)
        out,summary=Path(a.out).resolve(),Path(a.summary_out).resolve()
        require(out!=summary and all(not t.is_relative_to(root) and not t.exists() for t in (out,summary)),
                "new outputs outside original I5B required")
        d=build_verified_proxy(root)
        raw=json_bytes(d)
        with out.open("xb") as f:f.write(raw)
        receipt={"kind":d["kind"],"clip_id":d["clip_id"],"sha256":sha(raw),
                 "base_full_roster_sha256":d["base_full_roster_sha256"],"source_hashes":d["source_hashes"],
                 "summary":d["summary"],"ball_diagnostics":d["ball_diagnostics"]}
        with summary.open("x",encoding="utf-8") as f:json.dump(receipt,f,ensure_ascii=False,allow_nan=False,indent=2)
        print(json.dumps(receipt,ensure_ascii=False,allow_nan=False,indent=2))
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as e:
        p.exit(1,f"Ball proxy experiment failed: {e}\n")


if __name__=="__main__":
    main()
