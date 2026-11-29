"""Untrained geometric ball-screen candidates, with explicit inferred roles and evidence.

This optional prototype never reads research action labels or changes S1 clips.
It does not establish contact, defensive responsibility, possession, or a named play.
"""

from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import asdict, dataclass
from itertools import permutations

import numpy as np

VERSION = "1.0.0"


@dataclass(frozen=True)
class ScreenRules:
    scan_step_frames: int = 5
    pre_context_ms: int = 1200
    post_context_ms: int = 1800
    holder_vote_ms: int = 800
    holder_max_ball_distance_ft: float = 3.0
    holder_nearest_margin_ft: float = 0.6
    holder_min_vote_share: float = 0.65
    handler_screener_max_ft: float = 7.0
    screener_defender_max_ft: float = 3.5
    screener_local_speed_max_ft_s: float = 6.0
    minimum_handler_displacement_ft: float = 3.0
    minimum_approach_departure_ft: float = 1.0
    pairing_window_ms: int = 600
    minimum_pairing_margin_ft: float = 1.0
    pairing_close_max_ft: float = 8.0
    two_defender_radius_ft: float = 6.0
    sustained_close_min_ms: int = 400
    dedup_interval_ms: int = 1800


def _pairing(xy, offense, defense, indices):
    cost = np.linalg.norm(xy[indices][:, offense, None, :] - xy[indices][:, None, defense, :], axis=-1).mean(axis=0)
    options = sorted((float(sum(cost[i, p[i]] for i in range(5))), p) for p in permutations(range(5)))
    best, perm = options[0]
    return {offense[i]: defense[perm[i]] for i in range(5)}, best, options[1][0] - best


def _longest_duration(times, mask):
    longest, start = 0, None
    for i, active in enumerate(mask):
        if active:
            if start is None:
                start = i
            longest = max(longest, int(times[i] - times[start]))
        else:
            start = None
    return longest


def detect_screens(clip, rules=None):
    rules = rules or ScreenRules()
    if clip.get("schema_version") != "0.2.0" or clip.get("coordinate_system", {}).get("unit") != "ft":
        raise ValueError("Screen candidates require existing S1 source-foot clips")
    frames = clip["frames"]
    times = np.array([f["t_ms"] for f in frames], dtype=np.int64)
    if not len(times) or times[0] != 0 or np.any(np.diff(times) <= 0):
        raise ValueError("Unordered S1 time axis")
    ids = sorted(p["player_id"] for p in clip["players"])
    lookup = {pid: i for i, pid in enumerate(ids)}
    teams = {t["team_id"] for t in clip["teams"]}
    membership, changing = {}, set()
    xy = np.full((len(frames), len(ids), 2), np.nan)
    ball = np.full((len(frames), 2), np.nan)
    breaks = np.zeros((len(frames), len(ids)), dtype=bool)
    ball_breaks = np.zeros(len(frames), dtype=bool)
    for i, frame in enumerate(frames):
        if frame["ball"]:
            ball[i] = frame["ball"]["x"], frame["ball"]["y"]
            ball_breaks[i] = frame["ball"]["break_before"]
        observed = set()
        for p in frame["players"]:
            pid = p["player_id"]
            if pid in observed or pid not in lookup or p["team_id"] not in teams:
                raise ValueError("Duplicate/unknown source player or team")
            observed.add(pid)
            if pid in membership and membership[pid] != p["team_id"]:
                changing.add(pid)
            membership[pid] = p["team_id"]
            j = lookup[pid]
            xy[i, j] = p["x"], p["y"]
            breaks[i, j] = p["break_before"]
    inside = np.isfinite(xy).all(axis=2) & (xy[:, :, 0] >= 0) & (xy[:, :, 0] <= 94) & (xy[:, :, 1] >= 0) & (xy[:, :, 1] <= 50)
    ball_inside = np.isfinite(ball).all(axis=1) & (ball[:, 0] >= 0) & (ball[:, 0] <= 94) & (ball[:, 1] >= 0) & (ball[:, 1] <= 50)
    complete = (inside.sum(axis=1) == 10) & ball_inside
    distances = np.linalg.norm(xy - ball[:, None, :], axis=2)
    distances[~inside] = np.inf
    distances[~ball_inside] = np.inf
    order = np.argsort(distances, axis=1)
    near, second = distances[np.arange(len(frames)), order[:, 0]], distances[np.arange(len(frames)), order[:, 1]]
    votes = order[:, 0].copy()
    # Never subtract inf - inf on missing-ball frames.
    margin = np.zeros(len(frames))
    finite = np.isfinite(near) & np.isfinite(second)
    margin[finite] = second[finite] - near[finite]
    votes[~complete | (near > rules.holder_max_ball_distance_ft) | (margin < rules.holder_nearest_margin_ft)] = -1
    names = {p["player_id"]: " ".join(filter(None, (p.get("first_name"), p.get("last_name")))) or p["player_id"] for p in clip["players"]}
    candidates = []
    for peak in range(0, len(frames), rules.scan_step_frames):
        t = int(times[peak])
        start, end = bisect_left(times, t - rules.pre_context_ms), bisect_right(times, t + rules.post_context_ms) - 1
        if t < rules.pre_context_ms or int(times[-1]) - t < rules.post_context_ms:
            continue
        vote_start = bisect_left(times, t - rules.holder_vote_ms)
        choice = Counter(int(v) for v in votes[vote_start:peak] if v >= 0)
        if not choice:
            continue
        handler, n = choice.most_common(1)[0]
        share = n / (peak - vote_start)
        if share < rules.holder_min_vote_share or ids[handler] in changing:
            continue
        team = membership[ids[handler]]
        offense = [j for j, pid in enumerate(ids) if membership.get(pid) == team and pid not in changing and inside[start:end + 1, j].all()]
        defense = [j for j, pid in enumerate(ids) if membership.get(pid) != team and pid not in changing and inside[start:end + 1, j].all()]
        if len(offense) != 5 or len(defense) != 5 or not complete[start:end + 1].all():
            continue
        actors = offense + defense
        if (np.any(np.diff(times[start:end + 1]) > 120) or np.any(breaks[start + 1:end + 1][:, actors])
                or np.any(ball_breaks[start + 1:end + 1])
                or len({frames[k]["period"] for k in range(start, end + 1)}) != 1):
            continue
        motion = float(np.linalg.norm(xy[end, handler] - xy[start, handler]))
        if motion < rules.minimum_handler_displacement_ft:
            continue
        a, b = bisect_left(times, t - 160), min(len(times) - 1, bisect_left(times, t + 160))
        possible = []
        for screener in offense:
            if screener == handler:
                continue
            hs = np.linalg.norm(xy[start:end + 1, handler] - xy[start:end + 1, screener], axis=1)
            minimum = int(np.argmin(hs)) + start
            speed = float(np.linalg.norm(xy[b, screener] - xy[a, screener]) / ((times[b] - times[a]) / 1000))
            if (abs(int(times[minimum]) - t) > 160 or hs[peak - start] > rules.handler_screener_max_ft
                    or speed > rules.screener_local_speed_max_ft_s
                    or hs[0] - hs.min() < rules.minimum_approach_departure_ft
                    or hs[-1] - hs.min() < rules.minimum_approach_departure_ft
                    or min(np.linalg.norm(xy[peak, screener] - xy[peak, d]) for d in defense) > rules.screener_defender_max_ft):
                continue
            possible.append((screener, hs, speed))
        if not possible:
            continue
        pre = list(range(bisect_left(times, t - rules.pairing_window_ms), peak))
        post = list(range(bisect_left(times, int(times[end]) - rules.pairing_window_ms), end + 1))
        before, pre_cost, pre_margin = _pairing(xy, offense, defense, pre)
        after, post_cost, post_margin = _pairing(xy, offense, defense, post)
        for screener, hs, speed in possible:
            hd, sd = before[handler], before[screener]
            sd_distance = float(np.linalg.norm(xy[peak, screener] - xy[peak, hd]))
            if sd_distance > rules.screener_defender_max_ft:
                continue
            if any(c["roles"]["handler"]["player_id"] == ids[handler] and c["roles"]["screener"]["player_id"] == ids[screener]
                   and abs(c["anchor"]["t_ms"] - t) < rules.dedup_interval_ms for c in candidates):
                continue
            role_indices = {"handler": handler, "screener": screener, "handler_defender": hd, "screener_defender": sd}
            evidence = []
            for k in range(start, end + 1):
                role_points = {role: {"player_id": ids[j], "x": float(xy[k, j, 0]), "y": float(xy[k, j, 1])} for role, j in role_indices.items()}
                evidence.append({"frame_index": k, "t_ms": int(times[k]), "source_timestamp_ms": frames[k]["source_timestamp_ms"],
                    "points": role_points, "handler_ball_ft": float(distances[k, handler]),
                    "handler_screener_ft": float(np.linalg.norm(xy[k, handler] - xy[k, screener])),
                    "screener_handler_defender_ft": float(np.linalg.norm(xy[k, screener] - xy[k, hd])),
                    "handler_handler_defender_ft": float(np.linalg.norm(xy[k, handler] - xy[k, hd])),
                    "handler_screener_defender_ft": float(np.linalg.norm(xy[k, handler] - xy[k, sd]))})
            close_indices = list(range(bisect_left(times, t + 200), end + 1))
            close = np.array([np.linalg.norm(xy[k, handler] - xy[k, hd]) <= rules.two_defender_radius_ft
                              and np.linalg.norm(xy[k, handler] - xy[k, sd]) <= rules.two_defender_radius_ft
                              and distances[k, handler] <= rules.holder_max_ball_distance_ft for k in close_indices])
            close_ms = _longest_duration(times[close_indices], close)
            swapped = (after[handler] == sd and after[screener] == hd
                       and min(pre_margin, post_margin) >= rules.minimum_pairing_margin_ft
                       and all(float(np.linalg.norm(xy[post, a] - xy[post, after[a]], axis=1).mean()) <= rules.pairing_close_max_ft for a in (handler, screener)))
            minimum_sd = min(evidence, key=lambda e: e["screener_handler_defender_ft"])
            candidate = {"candidate_id": f"{clip['clip_id']}-screen-{len(candidates) + 1:03d}",
                "label": "possible_on_ball_screen", "status": "unvalidated_candidate",
                "roles": {role: {"player_id": ids[j], "player_name": names[ids[j]], "inferred": True} for role, j in role_indices.items()},
                "range": {"start_frame_index": start, "end_frame_index": end, "start_t_ms": int(times[start]), "end_t_ms": int(times[end])},
                "anchor": {"frame_index": peak, "t_ms": t, "source_timestamp_ms": frames[peak]["source_timestamp_ms"]},
                "phases": [{"label": "preparation", "start_frame_index": start, "end_frame_index": peak - 1},
                           {"label": "interaction", "start_frame_index": peak, "end_frame_index": min(end, bisect_right(times, t + 400) - 1)},
                           {"label": "aftermath", "start_frame_index": min(end, bisect_right(times, t + 400)), "end_frame_index": end}],
                "metrics": {"holder_vote_share": share, "handler_displacement_ft": motion, "handler_screener_min_ft": float(hs.min()),
                    "screener_local_speed_ft_s": speed, "screener_handler_defender_min_ft": minimum_sd["screener_handler_defender_ft"],
                    "screener_handler_defender_min_frame": minimum_sd["frame_index"], "two_defenders_close_duration_ms": close_ms,
                    "screener_after_displacement_ft": float(np.linalg.norm(xy[end, screener] - xy[peak, screener]))},
                "defense": {"pairing_before": {ids[a]: ids[d] for a, d in before.items()}, "pairing_after": {ids[a]: ids[d] for a, d in after.items()},
                    "pairing_before_cost_ft": pre_cost, "pairing_after_cost_ft": post_cost,
                    "pairing_before_margin_ft": pre_margin, "pairing_after_margin_ft": post_margin,
                    "spatial_pairing_exchange": bool(swapped), "sustained_two_defender_proximity": close_ms >= rules.sustained_close_min_ms,
                    "coverage_class": "unresolved", "attack_basket": None},
                "evidence_frames": evidence}
            candidates.append(candidate)
    return candidates


def analyze_tactics(clip, clip_sha256, rules=None):
    rules = rules or ScreenRules()
    return {"schema_version": VERSION, "kind": "screen_candidate_analysis", "clip_id": clip["clip_id"],
        "source": {"input_clip_sha256": clip_sha256, "tracking_source_sha256": clip["provenance"]["source_file_sha256"]},
        "method": {"kind": "prototype_geometric_rules", "version": VERSION, "config": asdict(rules),
            "role_basis": "Handler: preceding ball-distance votes. Defense: minimum total mean-distance one-to-one assignment of all five players before/after interaction.",
            "threshold_basis": "Explicit engineering prototype choices, not trained or validated tactical thresholds.",
            "reference": "https://websites.umich.edu/wiensj/papers/SSAC2016.pdf"},
        "validation": {"trained_model": False, "independent_tactic_accuracy_verified": False},
        "limitations": ["All roles and screen events are inferred candidates, not source labels or verified defensive assignments.",
            "Proximity and approach/departure do not establish a physical screen, contact, legality or intent.",
            "Spatial assignment exchange is not a confirmed defensive switch; two nearby defenders are not a confirmed trap.",
            "Attack basket is unknown; roll/pop, drop defense and over/under are not classified.",
            "No predicted scoring value, optimal decision, trained classifier, or LLM/API call is used."],
        "candidates": detect_screens(clip, rules)}
