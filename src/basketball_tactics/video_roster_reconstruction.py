"""I10R1–R2: fixed anonymous roster slots and offline trajectory hypotheses.

No detector, network, LLM, catalogue or observation changes. Slot identity and
all imputed coordinates are unvalidated hypotheses. This sidecar is deliberately
NOT a COURTSIDE replay clip or a tactical evidence packet.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path

VERSION = "video-roster-reconstruction-1.0.0"
TEAMS = ("A", "B")
SLOTS = tuple(f"{team}{n:02d}" for team in TEAMS for n in range(1, 6))
MAX_SPEED_FT_S = 35.0  # engineering gate inherited from I9A, not calibrated
CROSS_ID_MAX_GAP_MS = 1500
CROSS_ID_MAX_DISTANCE_FT = 12.0
AMBIGUITY_MARGIN = 0.15  # normalized link-cost difference; heuristic
LONG_GAP_MS = 400  # beyond I9A evaluation horizon
SOURCES = ("observed", "linear_interpolation", "backward_fill",
           "forward_fill", "blocked_gap_hold", "unanchored")


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def validated_grid(clip, quality):
    c = clip["coordinate_system"]
    target = {"unit": "ft", "court_length": 94, "court_width": 50,
              "origin": "top_left", "x_direction": "right", "y_direction": "down"}
    require(all(c.get(k) == v for k,v in target.items()), "unsupported court coordinates")
    require(sorted(t["team_id"] for t in clip["teams"]) == list(TEAMS), "expected A/B teams")
    frames = clip["frames"]
    require(isinstance(frames, list) and 0 < len(frames) <= 20000, "invalid frame count")
    gap = clip["timeline"]["gap_threshold_ms"]
    require(number(gap) and gap > 0, "invalid timeline gap")
    rows = quality["per_frame"]
    cuts = quality["candidate_cut_indices"]
    require(isinstance(cuts, list) and all(type(i) is int and 0 <= i < len(frames)
                                               for i in cuts), "invalid cut indices")
    require(len(set(cuts)) == len(cuts), "duplicate cut index")
    cuts = set(cuts)
    require(len(rows) == len(frames), "quality/frame mismatch")
    times, accepted = [], []
    for i, (f, q) in enumerate(zip(frames, rows)):
        t = f["t_ms"]
        require(type(f["frame_index"]) is int and f["frame_index"] == i and number(t)
                and (t == 0 if i == 0 else t > times[-1]), "invalid frame timeline")
        require(q["frame_index"] == i and q["t_ms"] == t and
                type(q["accepted"]) is bool and type(q["candidate_cut"]) is bool
                and q["candidate_cut"] == (i in cuts), "invalid quality frame")
        require(isinstance(f["players"], list) and q["candidate_player_count"] == len(f["players"])
                and (q["accepted"] or not f["players"]), "quality/players mismatch")
        # Current screened I5B contract has no court-ball coordinates.
        require(f["ball"] is None, "R1/R2 expects screened observation-only ball=null")
        seen = set()
        for p in f["players"]:
            pid, team, x, y = p["player_id"], p["team_id"], p["x"], p["y"]
            require(isinstance(pid, str) and bool(pid) and pid not in seen and team in TEAMS
                    and number(x) and number(y) and 0 <= x <= 94 and 0 <= y <= 50
                    and type(p["break_before"]) is bool, "invalid observation")
            seen.add(pid)
        times.append(t)
        accepted.append(q["accepted"])
        # A large timestamp jump is also a hard identity/reset boundary.
        if i and t - times[i-1] > gap:
            cuts.add(i)
    starts = sorted({0, *cuts})
    ranges = [(a, b-1) for a,b in zip(starts, starts[1:]+[len(frames)])]
    return times, accepted, ranges


def collect_tracklets(frames, a, b, shot):
    """Split raw track IDs at discontinuity, absence, or team change."""
    sequences = []
    active = {}
    for i in range(a, b+1):
        for p in sorted(frames[i]["players"], key=lambda p: (p["team_id"], p["player_id"])):
            key = p["team_id"], p["player_id"]
            old = active.get(key)
            if old is None or old["end"] != i-1 or p["break_before"]:
                old = {"team_id": key[0], "raw_player_id": key[1],
                       "start": i, "end": i, "points": {}}
                sequences.append(old)
                active[key] = old
            old["end"] = i
            old["points"][i] = p
    for n,tr in enumerate(sequences, 1):
        tr["tracklet_id"] = f"S{shot:03d}-T{n:05d}"
    return sequences


def xy(track, i):
    p = track["points"][i]
    return p["x"], p["y"]


def link(left, right, times):
    """One directional endpoint link, or None if implausible.

    No claim of identity: same tracker ID is only a preference. No appearance
    embeddings are present in the frozen inputs.
    """
    if left["end"] >= right["start"] or left["team_id"] != right["team_id"]:
        return None
    dt = times[right["start"]] - times[left["end"]]
    dist = math.dist(xy(left,left["end"]), xy(right,right["start"]))
    if dt <= 0 or dist * 1000 > MAX_SPEED_FT_S * dt:
        return None
    same = left["raw_player_id"] == right["raw_player_id"]
    if not same and (dt > CROSS_ID_MAX_GAP_MS or dist > CROSS_ID_MAX_DISTANCE_FT):
        return None
    # Same-ID preference dominates; otherwise distance and elapsed gap.
    cost = (0 if same else 1) + (dist / MAX_SPEED_FT_S) / (dt/1000)
    cost += min(dt/CROSS_ID_MAX_GAP_MS, 1) * 0.25
    return {"same_raw_id": same, "endpoint_span_ms": dt,
            "endpoint_displacement_ft": dist, "speed_ft_s": dist*1000/dt,
            "cost": cost}


def fit_slot(chain, tr, times):
    """Check both temporal neighbors, never overwrite an observed slot."""
    at = bisect_left([x["start"] for x in chain], tr["start"])
    candidates = []
    if at:
        item = link(chain[at-1], tr, times)
        if item is None:
            return None
        candidates.append(item)
    if at < len(chain):
        item = link(tr, chain[at], times)
        if item is None:
            return None
        candidates.append(item)
    if not candidates:
        return None
    return {"index": at, "cost": sum(c["cost"] for c in candidates)/len(candidates),
            "links": candidates, "same_id_links": sum(c["same_raw_id"] for c in candidates)}


def assign_shot(tracklets, times):
    """Deterministic longest-first five-slot assignment, independently per team.

    Prefer clear feasible associations; use an unused slot on ambiguity;
    otherwise reject instead of inventing identity or silently overwriting data.
    This is a heuristic, not a globally optimal or verified re-ID solver.
    """
    chains = {sid: [] for sid in SLOTS}
    audit = []
    # Prioritize observed coverage; ties have stable deterministic order.
    order = sorted(tracklets, key=lambda t: (-len(t["points"]), t["start"],
                                            t["team_id"], t["raw_player_id"],
                                            t["tracklet_id"]))
    for tr in order:
        slots = [s for s in SLOTS if s.startswith(tr["team_id"])]
        free = [s for s in slots if not chains[s]]
        options = []
        for sid in slots:
            if chains[sid]:
                fit = fit_slot(chains[sid], tr, times)
                if fit:
                    options.append((sid, fit))
        options.sort(key=lambda item: (item[1]["cost"], -item[1]["same_id_links"], item[0]))
        chosen, reason, links = None, "capacity_or_implausible_link", []
        # An ambiguous best-vs-second match is NOT guessed when both fit.
        clear = bool(options) and (len(options) == 1 or
                options[1][1]["cost"] - options[0][1]["cost"] >= AMBIGUITY_MARGIN)
        if clear:
            sid, fit = options[0]
            # When a new slot exists, prefer new identity over cross-ID links
            # unless the roster is already at capacity; avoids collapsing
            # distinct players just because two non-overlapping traces are near.
            if fit["same_id_links"] or not free:
                chosen, reason, links = sid, "endpoint_link_hypothesis", fit["links"]
                chains[sid].insert(fit["index"], tr)
        if chosen is None and free:
            chosen, reason = free[0], ("new_slot_ambiguous_links" if options and not clear
                                       else "new_slot")
            chains[chosen].append(tr)
        elif chosen is None and options and not clear:
            reason = "ambiguous_links_no_free_slot"
        audit.append({"tracklet_id": tr["tracklet_id"],
                      "raw_player_id": tr["raw_player_id"],
                      "team_id": tr["team_id"], "start_frame_index": tr["start"],
                      "end_frame_index": tr["end"], "observations": len(tr["points"]),
                      "start_xy": list(xy(tr,tr["start"])), "end_xy": list(xy(tr,tr["end"])),
                      "slot_id": chosen, "assignment_reason": reason,
                      "admission_links": links,
                      "candidate_slot_ids": [o[0] for o in options]})
    return chains, audit


def anchor_ref(i, tr):
    return {"frame_index": i, "raw_player_id": tr["raw_player_id"],
            "tracklet_id": tr["tracklet_id"]}


def make_slot_series(sid, chain, times, accepted, a, b):
    anchors = {}
    for tr in chain:
        for i,p in tr["points"].items():
            require(i not in anchors, "slot observation conflict")
            anchors[i] = (p,tr)
    ids = sorted(anchors)
    # Prefix count lets us check rejected frames in O(1).
    bad_prefix = [0]
    for i in range(a,b+1):
        bad_prefix.append(bad_prefix[-1]+int(not accepted[i]))
    rows = []
    prev_anchor = None
    for i in range(a,b+1):
        out = {"player_id": sid, "team_id": sid[0],
               "x": None, "y": None, "position_source": "unanchored",
               "anchor_refs": [], "break_before": i == a,
               "source_break_before": None, "long_gap_hypothesis": False,
               "blocked_reason": None}
        if i in anchors:
            p,tr = anchors[i]
            out.update(x=p["x"], y=p["y"], position_source="observed",
                       anchor_refs=[anchor_ref(i,tr)], source_break_before=p["break_before"],
                       break_before=(i==a or p["break_before"]))
            selected_anchor = i
        elif not ids:
            # R3 will provide a separately labelled display-only position.
            out["break_before"] = True
            selected_anchor = None
        else:
            k = bisect_right(ids,i)
            left = ids[k-1] if k else None
            right = ids[k] if k < len(ids) else None
            if left is None or right is None:
                n = right if left is None else left
                p,tr = anchors[n]
                out.update(x=p["x"],y=p["y"],
                           position_source="backward_fill" if left is None else "forward_fill",
                           anchor_refs=[anchor_ref(n,tr)],
                           long_gap_hypothesis=abs(times[i]-times[n])>LONG_GAP_MS)
                selected_anchor=n
            else:
                lp,lt = anchors[left]; rp,rt = anchors[right]
                dt = times[right]-times[left]
                dist = math.hypot(rp["x"]-lp["x"],rp["y"]-lp["y"])
                rejected = bad_prefix[right-a+1] - bad_prefix[left-a] > 0
                refs = [anchor_ref(left,lt),anchor_ref(right,rt)]
                if rejected or dist*1000 > MAX_SPEED_FT_S*dt:
                    # Do not draw a fake continuous run through a rejected
                    # calibration or impossible speed. Keep nearest endpoint
                    # as a display hypothesis, break on the anchor switch.
                    n = left if times[i]-times[left] <= times[right]-times[i] else right
                    p,_ = anchors[n]
                    out.update(x=p["x"],y=p["y"],position_source="blocked_gap_hold",
                               anchor_refs=[anchor_ref(n,anchors[n][1])],
                               blocked_reason="screen_rejected" if rejected else "speed_gate",
                               long_gap_hypothesis=abs(times[i]-times[n])>LONG_GAP_MS,
                               break_before=(i==a or (prev_anchor is not None and prev_anchor!=n)))
                    selected_anchor=n
                else:
                    alpha=(times[i]-times[left])/dt
                    out.update(x=lp["x"]+(rp["x"]-lp["x"])*alpha,
                               y=lp["y"]+(rp["y"]-lp["y"])*alpha,
                               position_source="linear_interpolation",anchor_refs=refs,
                               long_gap_hypothesis=dt>LONG_GAP_MS)
                    selected_anchor=None
        if rows and rows[-1]["position_source"]=="blocked_gap_hold" and (
                out["position_source"]!="blocked_gap_hold"):
            out["break_before"]=True
        if out["x"] is not None:
            require(0<=out["x"]<=94 and 0<=out["y"]<=50, "out-of-court candidate")
        rows.append(out)
        prev_anchor=selected_anchor
    return rows


def reconstruct(clip, quality, hashes):
    """Pure reconstruction. Coordinates never migrate across cut boundaries."""
    require(clip["schema_version"]=="0.2.0" and
            clip["provenance"]["source_kind"]=="video_tracking", "expected video replay")
    times, accepted, shots = validated_grid(clip, quality)
    source_frames = clip["frames"]
    frames, audits, shot_rows = [], [], []
    total = Counter()
    original_obs = sum(len(f["players"]) for f in source_frames)
    for shot,(a,b) in enumerate(shots,1):
        tracklets=collect_tracklets(source_frames,a,b,shot)
        chains,audit=assign_shot(tracklets,times)
        audits.extend(audit)
        series={sid:make_slot_series(sid,chains[sid],times,accepted,a,b) for sid in SLOTS}
        counts=Counter()
        for i in range(a,b+1):
            points=[series[sid][i-a] for sid in SLOTS]
            counts.update(p["position_source"] for p in points)
            frames.append({"frame_index":i,"t_ms":times[i],"shot_id":shot,
                           "players":points,"ball":None,"ball_status":"unavailable"})
        total.update(counts)
        shot_rows.append({"shot_id":shot,"start_frame_index":a,"end_frame_index":b,
                          "anchored_slots": [s for s in SLOTS if chains[s]],
                          "unanchored_slots":[s for s in SLOTS if not chains[s]],
                          "tracklets":len(tracklets),"position_source_counts":{s:counts[s] for s in SOURCES}})
    assigned=sum(t["observations"] for t in audits if t["slot_id"] is not None)
    rejected=sum(t["observations"] for t in audits if t["slot_id"] is None)
    require(assigned+rejected==original_obs and total["observed"]==assigned and
            sum(total.values())==len(frames)*10, "observation/slot accounting mismatch")
    complete=sum(all(p["x"] is not None for p in f["players"]) for f in frames)
    long_count=sum(p["long_gap_hypothesis"] for f in frames for p in f["players"])
    summary={"frame_count":len(frames),"shot_count":len(shots),
             "raw_player_observations":original_obs,"assigned_observations":assigned,
             "unassigned_observations":rejected,
             "observation_retention_fraction":assigned/original_obs if original_obs else None,
             "total_player_slots":len(frames)*10,
             "position_source_counts":{s:total[s] for s in SOURCES},
             "numeric_player_slots":len(frames)*10-total["unanchored"],
             "numeric_player_slot_fraction":1-total["unanchored"]/(len(frames)*10),
             "fully_positioned_player_frames":complete,
             "long_gap_hypothesis_points":long_count,
             "ball_observed_frames":0,"numeric_ball_frames":0,
             "tracklet_count":len(audits),
             "assigned_tracklets":sum(t["slot_id"] is not None for t in audits),
             "unassigned_tracklets":sum(t["slot_id"] is None for t in audits)}
    return {"kind":VERSION,"scope":"display_reconstruction_hypothesis_only",
            "clip_id":clip["clip_id"],"source_hashes":deepcopy(hashes),
            "coordinate_system":deepcopy(clip["coordinate_system"]),
            "video_start_ms":clip["provenance"]["video_start_ms"],
            "identity_scope":"unverified anonymous slots, reset at each shot",
            "policy":{"max_link_speed_ft_s":MAX_SPEED_FT_S,
                "cross_id_max_gap_ms":CROSS_ID_MAX_GAP_MS,
                "cross_id_max_distance_ft":CROSS_ID_MAX_DISTANCE_FT,
                "ambiguity_margin":AMBIGUITY_MARGIN,"long_gap_ms":LONG_GAP_MS,
                "unanchored_policy":"null_until_R3","ball_policy":"null_until_R3",
                "accuracy_validated":False,"use_for_tactical_evidence":False},
            "teams":deepcopy(clip["teams"]),
            "roster":[{"player_id":sid,"team_id":sid[0]} for sid in SLOTS],
            "shots":shot_rows,"tracklet_audit":audits,"summary":summary,"frames":frames}


def export_verified(root, output):
    # Reuse the established receipt verification; no video or remote service.
    from basketball_tactics.web_import import verify_result, verified_bytes
    from basketball_tactics.video_evidence import build_packet
    root=Path(root).resolve(strict=True)
    output=Path(output).resolve()
    require(not output.is_relative_to(root), "must not write inside original I5B result")
    receipt,entry=verify_result(root)
    clip_raw=verified_bytes(root,receipt["outputs"]["viewer_clip"],"screened/export/"+entry["path"])
    quality_raw=verified_bytes(root,receipt["outputs"]["quality_report"],"screened/quality_report.json")
    clip,quality=json.loads(clip_raw),json.loads(quality_raw)
    hashes={"video_sha256":receipt["video_sha256"],"viewer_clip_sha256":sha(clip_raw),
            "quality_report_sha256":sha(quality_raw),
            "tracking_sha256":receipt["outputs"]["tracking"]["sha256"]}
    if "segment" in receipt:
        hashes["original_video_sha256"]=receipt["segment"]["original_video_sha256"]
    build_packet(clip,quality,hashes)  # same observation/quality consistency gate
    result=reconstruct(clip,quality,hashes)
    with output.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,allow_nan=False,separators=(",",":"))
    return result


def main(argv=None):
    p=argparse.ArgumentParser(description="I10R1/R2 offline anonymous roster and endpoint interpolation")
    p.add_argument("--i5b-root",required=True)
    p.add_argument("--out",required=True)
    p.add_argument("--summary-out", help="optional new concise QA receipt")
    args=p.parse_args(argv)
    try:
        if args.summary_out:
            target=Path(args.summary_out).resolve()
            require(not target.is_relative_to(Path(args.i5b_root).resolve(strict=True))
                    and target!=Path(args.out).resolve() and not target.exists(),
                    "summary must be a new path outside original I5B result")
        result=export_verified(args.i5b_root,args.out)
        if args.summary_out:
            summary={"kind":result["kind"],"clip_id":result["clip_id"],
                     "roster_count":len(result["roster"]),
                     "frame_count":len(result["frames"]),
                     "source_hashes":result["source_hashes"],
                     "sha256":sha(Path(args.out).read_bytes()),
                     "use_for_tactical_evidence":result["policy"]["use_for_tactical_evidence"],
                     "summary":result["summary"],"shots":result["shots"]}
            with target.open("x",encoding="utf-8") as f:
                json.dump(summary,f,ensure_ascii=False,allow_nan=False,indent=2)
        print(json.dumps({"clip_id":result["clip_id"],**result["summary"]},
                         ensure_ascii=False,allow_nan=False,indent=2))
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:
        p.exit(1,f"Roster reconstruction failed: {exc}\n")


if __name__=="__main__":
    main()
