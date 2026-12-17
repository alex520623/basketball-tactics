"""I10R3: numeric 10+1 display-only reconstruction for full-video segments.

No observation/identity/ball trajectory is established by placeholder values.
The original replay and tactical evidence remain unchanged.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
from statistics import median

from basketball_tactics.video_roster_reconstruction import (
    VERSION as BASE_VERSION, SLOTS, SOURCES, reconstruct, require, number,
)
from basketball_tactics.shorts_source import is_segment

VERSION = "video-full-roster-display-1.0.0"
PLAYER_PLACEHOLDER = "hypothetical_unanchored"
BALL_PLACEHOLDER = "hypothetical_ball"
BALL_XY = (47.0, 25.0)
# Neutral candidate locations; not team formations, offense/defense or possession.
GRID = tuple((float(x),float(y)) for x in (8,21,34,47,60,73,86)
             for y in (6,15,25,35,44) if (x,y)!=BALL_XY)


def json_bytes(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode("utf-8")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def choose_positions(frames):
    """One static placeholder per unanchored slot per shot.

    Use a deterministic maximin grid against medians of anchored positions and
    previously selected placeholders; no invented tactical geometry or motion.
    Reserve center for the unobserved-ball icon. No claim of a correct position.
    """
    require(bool(frames) and all(len(f["players"])==10 for f in frames), "empty or invalid shot")
    anchored, missing = [], []
    for j,sid in enumerate(SLOTS):
        points=[f["players"][j] for f in frames]
        require(all(p["player_id"]==sid and p["team_id"]==sid[0] for p in points),
                "invalid slot order")
        observed=[p for p in points if p["position_source"]=="observed"]
        if all(p["position_source"]=="unanchored" for p in points):
            require(all(p["x"] is None and p["y"] is None for p in points), "invalid unanchored point")
            missing.append(sid)
        else:
            require(observed and all(number(p["x"]) and number(p["y"]) and
                    0<=p["x"]<=94 and 0<=p["y"]<=50 and
                    p["position_source"] in SOURCES[:-1] for p in points),
                    "partially unanchored or invalid anchored slot")
            anchored.append((median(p["x"] for p in observed),
                             median(p["y"] for p in observed)))
    occupied=[BALL_XY,*anchored]
    free=list(GRID)
    out={}
    for sid in missing:
        best=max(free,key=lambda q:(min(math.dist(q,a) for a in occupied),-q[0],-q[1]))
        out[sid]=best
        free.remove(best)
        occupied.append(best)
    return out


def complete_reconstruction(base):
    """Return new sidecar, keep every existing numerical point unchanged."""
    require(base["kind"]==BASE_VERSION and base["scope"]=="display_reconstruction_hypothesis_only"
            and base["policy"]["accuracy_validated"] is False
            and base["policy"]["use_for_tactical_evidence"] is False, "invalid base scope")
    result=deepcopy(base)
    digest=sha(json_bytes(base))
    result.update(kind=VERSION,scope="display_only_not_tactical_evidence",
                  base_reconstruction_sha256=digest)
    result["policy"].update(unanchored_policy="static_neutral_maximin_grid_per_shot",
                            ball_policy="static_center_icon_no_ball_observation",
                            use_for_tactical_evidence=False, accuracy_validated=False)
    frames=result["frames"]
    require(isinstance(frames,list) and frames and len(frames)==base["summary"]["frame_count"]
            and [p["player_id"] for p in result["roster"]]==list(SLOTS), "invalid roster")
    end=-1
    counts=Counter()
    for shot in result["shots"]:
        a,b=shot["start_frame_index"],shot["end_frame_index"]
        require(type(a) is int and type(b) is int and a==end+1 and a<=b<len(frames),
                "invalid shot boundaries")
        end=b
        section=frames[a:b+1]
        fixed=choose_positions(section)
        require(sorted(fixed)==sorted(shot["unanchored_slots"]), "unanchored slot mismatch")
        shot_counts=Counter()
        for i,f in enumerate(section,a):
            require(f["frame_index"]==i and f["shot_id"]==shot["shot_id"] and f["ball"] is None
                    and f["ball_status"]=="unavailable" and len(f["players"])==10, "invalid base frame")
            for p in f["players"]:
                if p["player_id"] in fixed:
                    x,y=fixed[p["player_id"]]
                    p.update(x=x,y=y,position_source=PLAYER_PLACEHOLDER,anchor_refs=[],
                             break_before=True,source_break_before=None,
                             long_gap_hypothesis=False,blocked_reason=None)
                shot_counts[p["position_source"]]+=1
            f["ball"]={"x":BALL_XY[0],"y":BALL_XY[1],"z":None,"break_before":True,
                       "position_source":BALL_PLACEHOLDER,"anchor_refs":[]}
            f["ball_status"]="unobserved_display_placeholder"
        old=shot["position_source_counts"]
        require(shot_counts[PLAYER_PLACEHOLDER]==old["unanchored"] and
                all(shot_counts[s]==old[s] for s in SOURCES if s!="unanchored"),
                "shot provenance count mismatch")
        shot["display_position_source_counts"]={s:shot_counts[s] for s in (*SOURCES[:-1],PLAYER_PLACEHOLDER)}
        shot["static_placeholder_slots"]={sid:{"x":x,"y":y} for sid,(x,y) in fixed.items()}
        counts.update(shot_counts)
    require(end==len(frames)-1 and sum(counts.values())==10*len(frames), "incomplete shot coverage")
    old=base["summary"]
    require(counts[PLAYER_PLACEHOLDER]==old["position_source_counts"]["unanchored"] and
            all(counts[s]==old["position_source_counts"][s] for s in SOURCES if s!="unanchored"),
            "display provenance count mismatch")
    # Preserve the R1/R2 summary as explicitly named base metrics.
    result["base_summary"]=deepcopy(old)
    result["summary"]={
        "frame_count":len(frames),"shot_count":len(result["shots"]),
        "raw_player_observations":old["raw_player_observations"],
        "assigned_observations":old["assigned_observations"],
        "unassigned_observations":old["unassigned_observations"],
        "observation_retention_fraction":old["observation_retention_fraction"],
        "total_player_slots":10*len(frames),
        "position_source_counts":{s:counts[s] for s in (*SOURCES[:-1],PLAYER_PLACEHOLDER)},
        "observed_player_slot_fraction":counts["observed"]/(10*len(frames)),
        "numeric_player_slots":10*len(frames),"numeric_player_slot_fraction":1.0,
        "fully_positioned_player_frames":len(frames),
        "ball_observed_frames":0,"numeric_ball_frames":len(frames),
        "placeholder_ball_frames":len(frames),"fully_positioned_10plus1_frames":len(frames),
        "accuracy_validated":False,
    }
    return result


def build_verified_document(root):
    """Recompute from the published I5B receipt, not an arbitrary sidecar path."""
    from basketball_tactics.web_import import verify_result, verified_bytes
    from basketball_tactics.video_evidence import build_packet
    root=Path(root).resolve(strict=True)
    receipt,entry=verify_result(root)
    require(is_segment(receipt["source"]), "only full-video segments (YouTube/local MP4) are in scope")
    clip_raw=verified_bytes(root,receipt["outputs"]["viewer_clip"],"screened/export/"+entry["path"])
    quality_raw=verified_bytes(root,receipt["outputs"]["quality_report"],"screened/quality_report.json")
    clip,quality=json.loads(clip_raw),json.loads(quality_raw)
    hashes={"video_sha256":receipt["video_sha256"],"viewer_clip_sha256":sha(clip_raw),
            "quality_report_sha256":sha(quality_raw),"tracking_sha256":receipt["outputs"]["tracking"]["sha256"],
            "original_video_sha256":receipt["segment"]["original_video_sha256"]}
    build_packet(clip,quality,hashes)
    base=reconstruct(clip,quality,hashes)
    return complete_reconstruction(base)


def main(argv=None):
    p=argparse.ArgumentParser(description="I10R3 complete numeric 10+1 display sidecar")
    p.add_argument("--i5b-root",required=True)
    p.add_argument("--out",required=True)
    p.add_argument("--summary-out",required=True)
    a=p.parse_args(argv)
    try:
        root=Path(a.i5b_root).resolve(strict=True)
        out,summary=Path(a.out).resolve(),Path(a.summary_out).resolve()
        require(out!=summary and all(not t.is_relative_to(root) and not t.exists() for t in (out,summary)),
                "outputs must be separate new paths outside original I5B result")
        d=build_verified_document(root)
        raw=json_bytes(d)
        with out.open("xb") as f:
            f.write(raw)
        receipt={"kind":d["kind"],"clip_id":d["clip_id"],"sha256":sha(raw),
                 "source_hashes":d["source_hashes"],"base_reconstruction_sha256":d["base_reconstruction_sha256"],
                 "summary":d["summary"],"base_summary":d["base_summary"],"shots":d["shots"]}
        with summary.open("x",encoding="utf-8") as f:
            json.dump(receipt,f,ensure_ascii=False,allow_nan=False,indent=2)
        print(json.dumps(receipt,ensure_ascii=False,indent=2,allow_nan=False))
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as e:
        p.exit(1,f"Full roster reconstruction failed: {e}\n")


if __name__=="__main__":
    main()
