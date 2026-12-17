"""I10R7A/B: isolated image-plane temporal reconstruction, no true court ball."""
from collections import Counter
import argparse
import json
import math
from pathlib import Path

import numpy as np

from basketball_tactics.video_ball_projection import build_verified_proxy
from basketball_tactics.video_full_roster import json_bytes, sha
from basketball_tactics.video_quality import require

VERSION = "ball-image-rts-1.0.0"
MAX_GAP_MS = 350
MIN_CONFIDENCE = .30
MAX_DIAG_SPEED_S = 3.0
MEASUREMENT_SIGMA_DIAG = .006
ACCEL_SIGMA_DIAG_S2 = 4.0


def choose_chains(candidates, times, diagonal):
    """Maximum-count compatible chain per short temporal block; no cut crossing."""
    blocks = []
    for row in candidates:
        if not blocks or times[row["frame_index"]] - times[blocks[-1][-1]["frame_index"]] > MAX_GAP_MS:
            blocks.append([])
        blocks[-1].append(row)
    for block in blocks:
        scores = [(1, x["detector_confidence"]) for x in block]
        prev = [None] * len(block)
        for j, b in enumerate(block):
            for i in range(j-1, -1, -1):
                a = block[i]
                dt = (times[b["frame_index"]] - times[a["frame_index"]]) / 1000
                if dt > MAX_GAP_MS / 1000:
                    break
                if dt <= 0 or math.dist(a["image_xy_px"], b["image_xy_px"]) > MAX_DIAG_SPEED_S * diagonal * dt:
                    continue
                score = (scores[i][0]+1, scores[i][1]+b["detector_confidence"])
                if score > scores[j]:
                    scores[j], prev[j] = score, i
        k = max(range(len(block)), key=lambda j: (scores[j], -j))
        if scores[k][0] < 2:
            continue
        chain = []
        while k is not None:
            chain.append(block[k])
            k = prev[k]
        yield list(reversed(chain))


def smooth_chain(times, anchors, diagonal):
    """Variable-dt CV Kalman filter + RTS smoother; preserve raw measurements separately."""
    first, last = min(anchors), max(anchors)
    H = np.array([[1., 0., 0., 0.], [0., 1., 0., 0.]])
    I = np.eye(4)
    sigma = diagonal * MEASUREMENT_SIGMA_DIAG
    accel = diagonal * ACCEL_SIGMA_DIAG_S2
    first_xy = anchors[first]["image_xy_px"]
    x = np.array([*first_xy, 0., 0.])
    P = np.diag([sigma**2, sigma**2, diagonal**2, diagonal**2])
    filtered, covs, predicted, predcovs, transitions = [], [], [], [], []
    for i in range(first, last+1):
        dt = (times[i] - times[i-1])/1000 if i > first else 0.
        F = np.eye(4)
        F[0, 2] = F[1, 3] = dt
        G = np.array([[dt**2/2, 0.], [0., dt**2/2], [dt, 0.], [0., dt]])
        x = F @ x
        P = F @ P @ F.T + accel**2 * (G @ G.T)
        predicted.append(x.copy()); predcovs.append(P.copy()); transitions.append(F)
        if i in anchors:
            a = anchors[i]
            R = np.eye(2) * (sigma / math.sqrt(a["detector_confidence"]))**2
            S = H @ P @ H.T + R
            K = np.linalg.solve(S, H @ P).T
            x = x + K @ (np.array(a["image_xy_px"]) - H @ x)
            # Joseph form keeps numerical covariance stable.
            P = (I-K@H) @ P @ (I-K@H).T + K @ R @ K.T
        filtered.append(x.copy()); covs.append(P.copy())
    smoothed = [v.copy() for v in filtered]
    for k in range(len(smoothed)-2, -1, -1):
        J = np.linalg.solve(predcovs[k+1], transitions[k+1] @ covs[k]).T
        smoothed[k] = filtered[k] + J @ (smoothed[k+1] - predicted[k+1])
    return {i: [float(v) for v in smoothed[i-first][:2]] for i in range(first, last+1)}


def build_image_track(proxy, width, height):
    """Re-use all verified image observations, not just R5 court proxy anchors."""
    require(proxy["kind"] == "video-ball-plane-proxy-1.0.0" and
            proxy["policy"]["accuracy_validated"] is False and width > 0 and height > 0,
            "invalid input")
    times = [f["t_ms"] for f in proxy["frames"]]
    require(times and all(b>a for a,b in zip(times,times[1:])), "invalid times")
    diag = math.hypot(width, height)
    source = {a["frame_index"]: a for a in proxy["ball_image_audit"]}
    require(len(source)==len(proxy["ball_image_audit"]), "duplicate pixel frame")
    rows = [{"frame_index":i, "t_ms":t, "shot_id":f["shot_id"],
             "raw_image_xy_px":source.get(i,{}).get("image_xy_px"),
             "raw_detector_confidence":source.get(i,{}).get("detector_confidence"),
             "r5_projection_status":source.get(i,{}).get("status"),
             "r5_rejection_reason":source.get(i,{}).get("rejection_reason"),
             "selected_image_anchor":False, "filtered_image_xy_px":None,
             "position_source":"missing", "chain_id":None, "break_before":True}
            for i,(t,f) in enumerate(zip(times,proxy["frames"],strict=True))]
    count = 0
    for shot in proxy["shots"]:
        a,b = shot["start_frame_index"],shot["end_frame_index"]
        candidates = []
        for i in range(a,b+1):
            obs = source.get(i)
            if not obs:
                continue
            x,y = obs["image_xy_px"]
            require(0<=x<width and 0<=y<height and obs["t_ms"]==times[i],"invalid audited pixel")
            c = obs["detector_confidence"]
            if type(c) in (int,float) and MIN_CONFIDENCE<=c<=1:
                candidates.append(obs)
        for chain in choose_chains(candidates,times,diag):
            count += 1
            anchors = {x["frame_index"]:x for x in chain}
            points = smooth_chain(times,anchors,diag)
            for i, xy in points.items():
                # Never clamp an extrapolated estimate into the view.
                if not all(math.isfinite(v) for v in xy) or not (0<=xy[0]<width and 0<=xy[1]<height):
                    continue
                row = rows[i]
                row.update(selected_image_anchor=i in anchors,filtered_image_xy_px=xy,
                           position_source="rts_at_measurement" if i in anchors else "rts_between_measurements",
                           chain_id=count,break_before=i==min(anchors) or rows[i-1]["chain_id"]!=count)
    sources = Counter(r["position_source"] for r in rows)
    selected = [r for r in rows if r["selected_image_anchor"]]
    rejected_from_court = [r for r in selected if r["r5_rejection_reason"]=="projection_outside_court"]
    return {"kind":VERSION,"scope":"image_plane_diagnostic_not_court_coordinates",
            "clip_id":proxy["clip_id"],"source_hashes":proxy["source_hashes"],
            "r5_sha256":sha(json_bytes(proxy)),"image_width":width,"image_height":height,
            "policy":{"max_gap_ms":MAX_GAP_MS,"min_confidence":MIN_CONFIDENCE,
                       "max_image_diagonal_speed_per_s":MAX_DIAG_SPEED_S,
                       "measurement_sigma_diagonal":MEASUREMENT_SIGMA_DIAG,
                       "acceleration_sigma_diagonal_per_s2":ACCEL_SIGMA_DIAG_S2,
                       "accuracy_validated":False,"use_for_tactical_evidence":False,
                       "court_projection":"not_performed"},
            "summary":{"frames":len(rows),"raw_pixel_observations":len(source),
                       "selected_image_anchors":len(selected),"chains":count,
                       "r5_outside_court_anchors_retained_in_image":len(rejected_from_court),
                       "r5_outside_court_total":sum(a["rejection_reason"]=="projection_outside_court" for a in source.values()),
                       "position_sources":dict(sources)},
            "frames":rows}


def build_verified_image_track(root):
    from basketball_tactics.web_import import verify_result, verified_bytes
    root = Path(root).resolve(strict=True)
    receipt,_ = verify_result(root)
    pixel = json.loads(verified_bytes(root,receipt["outputs"]["ball_image_observations"],
                                     "screened/ball_image_observations.json"))
    proxy = build_verified_proxy(root)
    require(len(pixel["observations"]) == len(proxy["ball_image_audit"]), "ball observation count mismatch")
    return build_image_track(proxy,pixel["width"],pixel["height"])


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--i5b-root",required=True)
    p.add_argument("--out",required=True)
    a=p.parse_args()
    root=Path(a.i5b_root).resolve(strict=True)
    out=Path(a.out).resolve()
    require(not out.is_relative_to(root) and not out.exists(),"new output outside input required")
    d=build_verified_image_track(root)
    with out.open("xb") as f:
        f.write(json_bytes(d))
    print(json.dumps(d["summary"],ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
