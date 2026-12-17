"""I10R8A: offline candidate court-ball repair from existing image/box data.

Never a ground-truth ball or a possession decision. Keeps R5 support intact,
recovers guarded candidates only in unsupported spans, and preserves players.
"""
from __future__ import annotations
import argparse
from bisect import bisect_left
from collections import Counter
from copy import deepcopy
import html
import json
import math
from pathlib import Path

from basketball_tactics.video_ball_image_track import build_image_track
from basketball_tactics.video_ball_projection import build_verified_proxy, project_ball
from basketball_tactics.video_full_roster import json_bytes, sha
from basketball_tactics.video_quality import _read_valid_i3, require, finite
from basketball_tactics.video_tracking_export import load_json
from basketball_tactics.shorts_source import is_segment

VERSION = "video-ball-court-candidate-1.0.0"
R5_SUPPORTED = {"ball_plane_projection", "ball_linear_interpolation"}
NEW_SUPPORTED = {"rts_plane_candidate", "player_nearby_candidate"}
SUPPORTED = R5_SUPPORTED | NEW_SUPPORTED
MAX_SPEED_FT_S = 120.
MAX_LINK_MS = 450
BOX_MIN_CONF = .45
BOX_MIN_HEIGHT = 15.
BOX_MARGIN = .15
SLOT_MAX_FT = 4.
SLOT_MARGIN_FT = 1.25
MIN_RUN = {"rts_plane_candidate": 2, "player_nearby_candidate": 3}
MIN_MEASURED = {"rts_plane_candidate": 1, "player_nearby_candidate": 2}


def point(v):
    return (v["x"], v["y"])


def valid_xy(xy):
    return xy is not None and len(xy) == 2 and all(finite(v) for v in xy) and 0 <= xy[0] <= 94 and 0 <= xy[1] <= 50


def player_candidate(ball_xy, boxes, players, h, width, height):
    """Associate a visible ball to a uniquely nearby person box and observed slot.

    The box bottom center is a ground-plane proxy; the slot coordinate is used
    as a *player vicinity* estimate, not a measured ball position. Unassigned
    persons are not skipped in the ball ranking, to avoid snapping to a distant
    player when the actual nearby person is unmatched. Ambiguities are rejected.
    """
    x, y = ball_xy
    ranked = []
    for j, box in enumerate(boxes):
        if not isinstance(box, list) or len(box) < 5 or not all(finite(v) for v in box[:5]):
            continue
        x1,y1,x2,y2,c = box[:5]
        w,hb = x2-x1,y2-y1
        if not (0<=x1<x2<=width and 0<=y1<y2<=height and w>=5 and hb>=BOX_MIN_HEIGHT and BOX_MIN_CONF<=c<=1):
            continue
        cx=(x1+x2)/2
        # Include hands beside the torso and near-foot dribbling, but not arbitrary distant balls.
        if abs(x-cx) > .75*w or not y1-.12*hb <= y <= y2+.12*hb:
            continue
        score=math.hypot((x-cx)/w,(y-(y1+.55*hb))/hb)
        ranked.append((score,j,[x1,y1,x2,y2,c]))
    ranked.sort()
    if not ranked:
        return None,"no_nearby_person_box"
    score,j,box=ranked[0]
    if len(ranked)>1 and ranked[1][0]-score < BOX_MARGIN:
        return None,"ambiguous_person_boxes"
    foot,reason=project_ball((box[0]+box[2])/2,box[3],h)
    if foot is None:
        return None,"person_foot_"+str(reason)
    # Only the current frame's observed slots, never backward/forward placeholders.
    near=sorted((math.dist(foot,point(p)),p["player_id"],p) for p in players
                if p["position_source"]=="observed")
    if not near or near[0][0]>SLOT_MAX_FT:
        return None,"no_observed_slot_matches_person"
    if len(near)>1 and near[1][0]-near[0][0]<SLOT_MARGIN_FT:
        return None,"ambiguous_observed_slots"
    dist,pid,p=near[0]
    return {"xy_ft":list(point(p)),"slot_id":pid,"box_index":j,"box_xyxy_conf":box,
            "box_foot_projection_ft":list(foot),"box_match_distance_ft":dist,
            "ball_box_score":score},None


def _compatible(a,b,times):
    dt=abs(times[b["frame_index"]]-times[a["frame_index"]])
    return dt>0 and dt<=MAX_LINK_MS and math.dist(a["xy_ft"],b["xy_ft"])*1000/dt<=MAX_SPEED_FT_S


def _runs(rows,times):
    run=[]
    for r in rows:
        if r is None:
            if run:yield run
            run=[]
            continue
        if run and (r["frame_index"]!=run[-1]["frame_index"]+1 or
                    r["source"]!=run[-1]["source"] or r["chain_id"]!=run[-1]["chain_id"] or
                    r.get("slot_id")!=run[-1].get("slot_id") or
                    not _compatible(run[-1],r,times)):
            yield run
            run=[]
        run.append(r)
    if run:yield run


def build_candidate(proxy,image_track,calibration,screen,detections):
    """Create separate candidate; do not mutate R5, R7, quality, calibration or detections."""
    require(proxy["kind"]=="video-ball-plane-proxy-1.0.0" and proxy["policy"]["accuracy_validated"] is False,
            "invalid R5")
    require(image_track["kind"]=="ball-image-rts-1.0.0" and image_track["r5_sha256"]==sha(json_bytes(proxy)),
            "R7 does not match R5")
    frames=proxy["frames"]; n=len(frames); times=[f["t_ms"] for f in frames]
    require(n>0 and len(image_track["frames"])==len(screen)==len(detections)==n,
            "candidate timeline mismatch")
    width,height=image_track["image_width"],image_track["image_height"]
    require(all(b>a for a,b in zip(times,times[1:])), "invalid timestamps")
    for i,(f,g,s,d) in enumerate(zip(frames,image_track["frames"],screen,detections,strict=True)):
        require(f["frame_index"]==g["frame_index"]==s["frame_index"]==d["frame"]==i and
                f["t_ms"]==g["t_ms"]==s["t_ms"] and f["shot_id"]==g["shot_id"] and
                len(f["players"])==10 and isinstance(d.get("persons"),list),"frame mismatch")
    output=[]; audits=[]; counts=Counter(); raw_outside=0; recovered_outside=0
    for shot in proxy["shots"]:
        a,b=shot["start_frame_index"],shot["end_frame_index"]
        require(a==len(output) and a<=b<n and all(f["shot_id"]==shot["shot_id"] for f in frames[a:b+1]),
                "shot coverage mismatch")
        old={i:{"frame_index":i,"xy_ft":list(point(frames[i]["ball"])),"source":frames[i]["ball"]["position_source"]}
             for i in range(a,b+1) if frames[i]["ball"]["position_source"] in R5_SUPPORTED}
        # Keep existing supported R5 coordinates exactly. Only repair unsupported frames.
        proposals=[]; shot_audit={}
        for i in range(a,b+1):
            f,g,s,d=frames[i],image_track["frames"][i],screen[i],detections[i]
            xy=g["filtered_image_xy_px"]
            row={"frame_index":i,"t_ms":times[i],"shot_id":f["shot_id"],
                 "image_xy_px":xy,"raw_image_xy_px":g["raw_image_xy_px"],
                 "image_source":g["position_source"],"r5_rejection_reason":g["r5_rejection_reason"],
                 "proposed":None,"decision":"no_image_track","plane_rejection":None}
            shot_audit[i]=row; candidate=None
            if i in old:
                row["decision"]="preserved_r5_support"
            elif not s["accepted"] or not s["homography_present_valid"]:
                row["decision"]="calibration_screen_rejected"
            elif xy is not None:
                require(len(xy)==2 and all(finite(v) for v in xy) and 0<=xy[0]<width and 0<=xy[1]<height,
                        "invalid image coordinate")
                h=calibration.get(str(i),{}).get("H")
                plane,reason=project_ball(*xy,h)
                row["plane_rejection"]=reason
                if plane is not None:
                    candidate={"xy_ft":list(plane),"source":"rts_plane_candidate"}
                elif reason=="projection_outside_court":
                    near,why=player_candidate(xy,d["persons"],f["players"],h,width,height)
                    if near is not None:
                        candidate={**near,"source":"player_nearby_candidate"}
                    else:row["decision"]=why
                else:
                    row["decision"]=reason or "invalid_projection"
                if candidate is not None:
                    require(valid_xy(candidate["xy_ft"]) and g["chain_id"] is not None,"invalid proposal")
                    candidate.update(frame_index=i,chain_id=g["chain_id"],measured=g["selected_image_anchor"])
                    row["proposed"]=candidate
                    row["decision"]="pending_temporal_gate"
            proposals.append(candidate)
        accepted=dict(old)
        old_indices=sorted(old)
        # Require contiguous coherent runs, plus compatibility with adjacent already-supported R5.
        for run in _runs(proposals,times):
            source=run[0]["source"]
            left,right=run[0]["frame_index"],run[-1]["frame_index"]
            reason=None
            if len(run)<MIN_RUN[source] or sum(r["measured"] for r in run)<MIN_MEASURED[source]:
                reason="insufficient_temporal_support"
            else:
                j,k=bisect_left(old_indices,left),bisect_left(old_indices,right)
                for endpoint,neighbor_index in ((run[0],old_indices[j-1] if j else None),
                                                 (run[-1],old_indices[k] if k<len(old_indices) else None)):
                    if neighbor_index is not None and abs(times[endpoint["frame_index"]]-times[neighbor_index])<=MAX_LINK_MS and not _compatible(endpoint,old[neighbor_index],times):
                        reason="conflict_with_nearby_r5"
                        break
            if reason:
                for r in run:shot_audit[r["frame_index"]]["decision"]=reason
            else:
                for r in run:
                    accepted[r["frame_index"]]=r
                    shot_audit[r["frame_index"]]["decision"]="accepted_"+source
        # Reject any new support pair in conflict across source/runs; never remove R5.
        inds=sorted(accepted)
        conflicting=set()
        for i,j in zip(inds,inds[1:]):
            u,v=accepted[i],accepted[j]
            if times[j]-times[i]<=MAX_LINK_MS and not _compatible(u,v,times):
                conflicting.update(k for k in (i,j) if k not in old)
        # Reject whole run containing conflicting point, avoiding partially-supported track fragments.
        for run in _runs(proposals,times):
            if any(r["frame_index"] in conflicting for r in run):
                for r in run:
                    i=r["frame_index"]
                    if i in accepted and i not in old:
                        accepted.pop(i)
                        shot_audit[i]["decision"]="conflict_between_candidate_runs"
        inds=sorted(accepted)
        prev=None
        for i in range(a,b+1):
            f=frames[i]; row=shot_audit[i]
            if i in accepted:
                r=accepted[i]
                src=r["source"]; xy=r["xy_ft"]; anchor=i
            elif inds:
                pos=bisect_left(inds,i)
                options=inds[max(0,pos-1):min(len(inds),pos+1)]
                anchor=min(options,key=lambda j:(abs(times[i]-times[j]),j))
                xy=accepted[anchor]["xy_ft"];src="r8_nearest_support_hold"
            else:
                xy=[47.,25.];src="r8_center_placeholder";anchor=None
            require(valid_xy(xy),"invalid numeric candidate")
            broken=not (prev is not None and prev["position_source"] in SUPPORTED and src in SUPPORTED and
                         prev["position_source"]==src and
                         not (src in R5_SUPPORTED and f["ball"]["break_before"]) and
                         _compatible({"frame_index":i-1,"xy_ft":list(point(prev))},{"frame_index":i,"xy_ft":xy},times))
            new={"x":xy[0],"y":xy[1],"z":None,"position_source":src,"break_before":broken,
                 "support_frame_index":anchor,"accuracy_validated":False}
            if src=="player_nearby_candidate":
                new["nearby_slot_id"]=accepted[i]["slot_id"]
            counts[src]+=1
            if row["r5_rejection_reason"]=="projection_outside_court":
                raw_outside+=1
                if src in NEW_SUPPORTED:recovered_outside+=1
            output.append({"frame_index":i,"t_ms":times[i],"shot_id":f["shot_id"],
                           "players":deepcopy(f["players"]),"ball":new,"r5_ball":deepcopy(f["ball"])})
            audits.append(row);prev=new
    require(len(output)==n and len(audits)==n,"incomplete candidate")
    r5_supported=sum(f["ball"]["position_source"] in R5_SUPPORTED for f in frames)
    new_supported=sum(counts[s] for s in NEW_SUPPORTED)
    return {"kind":VERSION,"scope":"offline_candidate_not_verified_ball_or_tactical_evidence",
            "clip_id":proxy["clip_id"],"coordinate_system":proxy["coordinate_system"],
            "source_hashes":deepcopy(proxy["source_hashes"]),"r5_sha256":sha(json_bytes(proxy)),
            "r7_sha256":sha(json_bytes(image_track)),"image_width":width,"image_height":height,
            "policy":{"accuracy_validated":False,"use_for_tactical_evidence":False,"preserve_r5_support":True,
                      "max_speed_ft_s":MAX_SPEED_FT_S,"max_link_ms":MAX_LINK_MS,
                      "box_min_conf":BOX_MIN_CONF,"box_min_height_px":BOX_MIN_HEIGHT,
                      "box_margin":BOX_MARGIN,"slot_match_max_ft":SLOT_MAX_FT,
                      "slot_margin_ft":SLOT_MARGIN_FT,"min_run_frames":MIN_RUN,"min_measured_frames":MIN_MEASURED},
            "summary":{"frames":n,"numeric_10plus1_frames":n,"r5_supported_frames":r5_supported,
                       "r8_candidate_frames":new_supported,"r8_supported_or_candidate_frames":r5_supported+new_supported,
                       "r5_outside_court_raw_observations":raw_outside,"r8_recovered_outside_court_candidates":recovered_outside,
                       "position_sources":dict(counts),"decisions":dict(Counter(r["decision"] for r in audits)),
                       "ball_observed_frames":0,"accuracy_validated":False},
            "frames":output,"audit":audits}


def build_verified_candidate(root):
    from basketball_tactics.web_import import verify_result, verified_bytes
    root=Path(root).resolve(strict=True)
    receipt,_=verify_result(root)
    require(is_segment(receipt["source"]),"full-video segment required")
    i3=Path(receipt["i3_run"]).resolve(strict=True)
    outer,inner,raw,_=_read_valid_i3(i3)
    proxy=build_verified_proxy(root)
    quality=json.loads(verified_bytes(root,receipt["outputs"]["quality_report"],"screened/quality_report.json"))
    pixels=json.loads(verified_bytes(root,receipt["outputs"]["ball_image_observations"],"screened/ball_image_observations.json"))
    image=build_image_track(proxy,pixels["width"],pixels["height"])
    result=build_candidate(proxy,image,load_json(raw/"calib.json"),quality["per_frame"],load_json(raw/"detections.json"))
    result["source_hashes"]["raw_detections_sha256"]=inner["raw_file_sha256"]["detections.json"]
    # Video file is only needed for optional manual comparison, never decoded or uploaded here.
    video=(i3/outer["video_filename"]).resolve()
    require(video.is_relative_to(i3),"invalid segment media path")
    require(outer["video_sha256"]==receipt["video_sha256"],"video hash mismatch")
    return result,video


def write_comparison(path, doc, video):
    # Escape embedded JSON to prevent substrings in data from becoming HTML markup.
    data=json.dumps(doc,ensure_ascii=False,allow_nan=False,separators=(",",":")).replace("<","\\u003c")
    template=Path(__file__).with_name("video_ball_candidate_review.html").read_text(encoding="utf-8")
    with Path(path).open("x",encoding="utf-8") as stream:
        stream.write(template.replace("__VIDEO_PATH__",html.escape(str(video))).replace("__CANDIDATE_JSON__",data))


def main(argv=None):
    p=argparse.ArgumentParser()
    p.add_argument("--i5b-root",required=True)
    p.add_argument("--out",required=True)
    p.add_argument("--summary-out",required=True)
    p.add_argument("--review-out",required=True)
    args=p.parse_args(argv)
    root=Path(args.i5b_root).resolve(strict=True)
    files=[Path(v).resolve() for v in (args.out,args.summary_out,args.review_out)]
    require(len(set(files))==3 and all(not f.exists() and not f.is_relative_to(root) for f in files),
            "fresh output paths outside input required")
    doc,video=build_verified_candidate(root)
    raw=json_bytes(doc)
    with files[0].open("xb") as f:f.write(raw)
    summary={"kind":VERSION,"clip_id":doc["clip_id"],"sha256":sha(raw),
             "r5_sha256":doc["r5_sha256"],"r7_sha256":doc["r7_sha256"],
             "source_hashes":doc["source_hashes"],"summary":doc["summary"],
             "segment_video_path":str(video),"segment_video_exists":video.is_file()}
    with files[1].open("x",encoding="utf-8") as f:json.dump(summary,f,ensure_ascii=False,allow_nan=False,indent=2)
    write_comparison(files[2],doc,video)
    print(json.dumps(summary,ensure_ascii=False,allow_nan=False,indent=2))

if __name__=="__main__":
    main()
