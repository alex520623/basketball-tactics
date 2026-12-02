"""Optional, untrained named-pattern recognition from S1 coordinates.

Definitions constrain temporal patterns; engineering thresholds are not calibrated
accuracy or coaching ground truth. No external labels, model API, or S1 mutation.
"""
from bisect import bisect_left
from collections import Counter
from dataclasses import asdict, dataclass
from itertools import combinations

import numpy as np

VERSION = "1.0.1"
REFERENCES = [
    {"title": "Coach's Clipboard — Horns entries and Elevator example", "url": "https://www.coachesclipboard.net/BasketballHornsPlays.html"},
    {"title": "FIBA Europe Basketball Terminology — Floppy and Elevator", "url": "https://assets.fiba.basketball/image/upload/v1727441380/documents-corporate-regional-offices-europe-programs-fiba-europe-coaching-certificate-fiba-europe-basketball-terminology.pdf"},
]
PATTERNS = {
    "horns": {"name": "Horns", "definition": "頂部發起者、雙高位及雙底角持續成形，之後出現高位接應或持球掩護的起手配合。", "scope": "辨識 Horns 起手式家族，不命名尚未觀察的完整變化。"},
    "floppy": {"name": "Floppy", "definition": "頂部持球者、籃下接應者及兩側單／雙掩護配置；接應者繞出選定一側的掩護後，球接近該接應者。", "scope": "本版檢查典型單側／雙側選擇配置，不涵蓋所有變體。"},
    "elevator": {"name": "Elevator", "definition": "無球接應者由籃框側穿過同隊雙人門，雙人隨後靠攏，接應者向外移並出現球接近的接應線索。", "scope": "辨識穿門、合門、接應的動作鏈；可與 Horns 共存，不視為互斥戰術。"},
}


@dataclass(frozen=True)
class NamedPlayRules:
    scan_ms: int = 200
    holder_window_ms: int = 600
    holder_distance_ft: float = 3.0
    holder_margin_ft: float = 0.5
    holder_vote_share: float = 0.6
    formation_dwell_ms: int = 400
    followup_ms: int = 6000
    receive_dwell_ms: int = 200
    max_gap_ms: int = 120
    screen_near_ft: float = 5.5
    screen_speed_ft_s: float = 7.0
    dedup_ms: int = 7000
    max_candidates: int = 20


def _segments(clip, rules):
    """Require the same ten on-court players; never bridge a raw-frame fault."""
    blocks, block, previous, signature = [], [], None, None
    for frame in clip["frames"]:
        points, ball = frame["players"], frame["ball"]
        members = tuple(sorted((p["player_id"], p["team_id"]) for p in points))
        counts = Counter(p["team_id"] for p in points)
        valid = (len(points) == 10 and len(set(p["player_id"] for p in points)) == 10
                 and sorted(counts.values()) == [5, 5] and ball is not None
                 and all(np.isfinite([p["x"], p["y"]]).all() and 0 <= p["x"] <= 94 and 0 <= p["y"] <= 50 for p in points + ([ball] if ball else [])))
        boundary = (not valid or previous is None or signature != members or frame["period"] != previous["period"]
                    or frame["t_ms"] - previous["t_ms"] > rules.max_gap_ms
                    or frame["t_ms"] <= previous["t_ms"] or any(p["break_before"] for p in points)
                    or bool(ball and ball["break_before"]))
        if boundary and block:
            blocks.append(block)
            block = []
        if valid:
            block.append(frame)
        previous, signature = (frame, members) if valid else (None, None)
    if block:
        blocks.append(block)
    return blocks


class _Window:
    def __init__(self, frames, rules):
        self.frames, self.rules = frames, rules
        self.times = np.array([f["t_ms"] for f in frames])
        self.ids = sorted(p["player_id"] for p in frames[0]["players"])
        self.teams = {p["player_id"]: p["team_id"] for p in frames[0]["players"]}
        self.xy = np.array([[[p["x"], p["y"]] for p in sorted(f["players"], key=lambda p: p["player_id"])] for f in frames])
        self.ball = np.array([[f["ball"]["x"], f["ball"]["y"]] for f in frames])
        distances = np.linalg.norm(self.xy - self.ball[:, None, :], axis=2)
        order = np.argsort(distances, axis=1)
        nearest, second = distances[np.arange(len(frames)), order[:, 0]], distances[np.arange(len(frames)), order[:, 1]]
        self.votes = np.where((nearest <= rules.holder_distance_ft) & (second-nearest >= rules.holder_margin_ft), order[:, 0], -1)

    def at(self, t):
        return min(len(self.frames)-1, max(0, bisect_left(self.times, t)))

    def holder(self, start, end):
        a, b = self.at(start), self.at(end)
        if end > self.times[-1] or start < self.times[0] or b <= a:
            return None
        counts = Counter(int(v) for v in self.votes[a:b+1] if v >= 0)
        if not counts:
            return None
        player, count = counts.most_common(1)[0]
        return player if count/(b-a+1) >= self.rules.holder_vote_share else None

    def speed(self, index, player):
        t = self.times[index]
        a, b = self.at(t-160), self.at(t+160)
        return float(np.linalg.norm(self.xy[b, player]-self.xy[a, player])/((self.times[b]-self.times[a])/1000)) if b > a else float("inf")

    def receive(self, player, start, end):
        for t in range(int(start), int(min(end, self.times[-1]-self.rules.receive_dwell_ms))+1, 100):
            if self.holder(t, t+self.rules.receive_dwell_ms) == player:
                return self.at(t)
        return None


def _horns_shape(p, handler, offense):
    if not (24 <= p[handler, 0] <= 43 and 15 <= p[handler, 1] <= 35):
        return None
    remaining = [i for i in offense if i != handler]
    groups = [[i for i in remaining if 12 <= p[i, 0] <= 24 and 10 <= p[i, 1] <= 22],
              [i for i in remaining if 12 <= p[i, 0] <= 24 and 28 <= p[i, 1] <= 40],
              [i for i in remaining if p[i, 0] <= 13 and p[i, 1] <= 10],
              [i for i in remaining if p[i, 0] <= 13 and p[i, 1] >= 40]]
    if all(len(g) == 1 for g in groups) and len({g[0] for g in groups}) == 4:
        return {"initiator": handler, "post_a": groups[0][0], "post_b": groups[1][0], "corner_a": groups[2][0], "corner_b": groups[3][0]}
    return None


def _floppy_shape(p, handler, offense):
    if not (25 <= p[handler, 0] <= 43 and 15 <= p[handler, 1] <= 35):
        return None
    for cutter in sorted(set(offense)-{handler}):
        if not (p[cutter, 0] <= 12 and 19 <= p[cutter, 1] <= 31):
            continue
        screeners = sorted(set(offense)-{handler, cutter}, key=lambda i: (p[i, 1], p[i, 0]))
        if not all(3 <= p[i, 0] <= 20 and (7 <= p[i, 1] <= 21 or 29 <= p[i, 1] <= 43) for i in screeners):
            continue
        left = [i for i in screeners if p[i, 1] < 25]
        right = [i for i in screeners if p[i, 1] > 25]
        if sorted([len(left), len(right)]) != [1, 2]:
            continue
        double = left if len(left) == 2 else right
        if not 3 <= np.linalg.norm(p[double[0]]-p[double[1]]) <= 12:
            continue
        return {"initiator": handler, "receiver": cutter, **{f"screen_{j+1}": i for j, i in enumerate(screeners)}}
    return None


def _held(w, coordinates, index, shape, offense, handler, function):
    t = int(w.times[index])
    start = t-w.rules.formation_dwell_ms
    if start < w.times[0]:
        return False
    return all(function(coordinates[w.at(k)], handler, offense) == shape for k in range(start, t+1, 100))


def recognize_named_plays(clip, clip_sha256, rules=None, *, enabled_patterns=None):
    rules = rules or NamedPlayRules()
    enabled = set(PATTERNS) if enabled_patterns is None else set(enabled_patterns)
    if not enabled <= PATTERNS.keys():
        raise ValueError("Unknown legacy named pattern")
    if (clip.get("schema_version") != "0.2.0" or clip.get("coordinate_system", {}).get("unit") != "ft"
            or clip["coordinate_system"]["court_length"] != 94 or clip["coordinate_system"]["court_width"] != 50):
        raise ValueError("Named patterns require existing 94 x 50 ft S1 clips")
    names = {p["player_id"]: " ".join(filter(None, [p.get("first_name"), p.get("last_name")])) or p["player_id"] for p in clip["players"]}
    candidates, blocks = [], _segments(clip, rules)

    def emit(w, pattern, side, roles, stages, measures, variant):
        if len(candidates) >= rules.max_candidates:
            return
        start, anchor, end = stages[0][1], stages[1][1], stages[-1][1]
        t = int(w.times[anchor])
        identity = sorted(w.ids[i] for i in roles.values())
        if any(c["pattern"] == pattern and sorted(r["player_id"] for r in c["roles"].values()) == identity
               and abs(c["anchor"]["t_ms"]-t) < rules.dedup_ms for c in candidates):
            return
        indices = sorted({start, end, anchor, *[i for _, i in stages], *[w.at(k) for k in range(int(w.times[start]), int(w.times[end])+1, 200)]})
        snapshots = [{"frame_index": w.frames[i]["frame_index"], "t_ms": int(w.times[i]),
                      "source_timestamp_ms": w.frames[i]["source_timestamp_ms"],
                      "players": [{k: p[k] for k in ("player_id", "team_id", "x", "y")} for p in w.frames[i]["players"]],
                      "ball": {k: w.frames[i]["ball"][k] for k in ("x", "y")}} for i in indices]
        metric_rows = []
        for key, label, kind, a, b, i, j in measures:
            if kind == "distance":
                value = float(np.linalg.norm(w.xy[i, a]-w.xy[i, b]))
            else:
                value = float(np.linalg.norm(w.xy[j, a]-w.xy[i, a]))
            metric_rows.append({"key": key, "label": label, "kind": kind, "value": value, "unit": "ft",
                                "player_id": w.ids[a], "other_player_id": w.ids[b] if b is not None else None,
                                "start_frame_index": w.frames[i]["frame_index"], "end_frame_index": w.frames[j]["frame_index"]})
        candidates.append({"candidate_id": f'{clip["clip_id"]}-play-{len(candidates)+1:03d}', "pattern": pattern,
            "name": PATTERNS[pattern]["name"], "variant": variant, "status": "unvalidated_pattern_candidate",
            "offense_team_id": w.teams[w.ids[next(iter(roles.values()))]],
            "direction": {"basket_side": side, "confirmed": False, "basis": "Both basket hypotheses checked; formation and sequence fit this side"},
            "range": {"start_frame_index": w.frames[start]["frame_index"], "end_frame_index": w.frames[end]["frame_index"]},
            "anchor": {"frame_index": w.frames[anchor]["frame_index"], "t_ms": t, "source_timestamp_ms": w.frames[anchor]["source_timestamp_ms"]},
            "roles": {key: {"player_id": w.ids[i], "player_name": names[w.ids[i]], "inferred": True} for key, i in roles.items()},
            "stages": [{"label": label, "frame_index": w.frames[i]["frame_index"], "t_ms": int(w.times[i])} for label, i in stages],
            "measurements": metric_rows, "evidence_frames": snapshots,
            "limitations": ["規則吻合只代表命名候選；尚無獨立準確率或人工戰術標註驗證。", "球權、攻擊籃框、接觸與配合意圖均未確認；接應只由持續球距離線索推估。", PATTERNS[pattern]["scope"]]})

    for block in blocks:
        if block[-1]["t_ms"]-block[0]["t_ms"] < 1800:
            continue
        w = _Window(block, rules)
        for side in ("left", "right"):
            coordinates = w.xy.copy()
            if side == "right":
                coordinates[:, :, 0] = 94-coordinates[:, :, 0]
            for t in range(int(w.times[0])+rules.holder_window_ms, int(w.times[-1])-600, rules.scan_ms):
                index = w.at(t)
                handler = w.holder(t-rules.holder_window_ms, t)
                if handler is None:
                    continue
                offense = [j for j, pid in enumerate(w.ids) if w.teams[pid] == w.teams[w.ids[handler]]]
                if max(coordinates[index, offense, 0]) > 47:
                    continue
                shape = _horns_shape(coordinates[index], handler, offense) if "horns" in enabled else None
                if shape and _held(w, coordinates, index, shape, offense, handler, _horns_shape):
                    setup = w.at(t-rules.formation_dwell_ms)
                    for post in (shape["post_a"], shape["post_b"]):
                        received = w.receive(post, t+200, t+rules.followup_ms)
                        if received is not None and coordinates[received, post, 0] <= 28:
                            emit(w, "horns", side, shape, [("雙高位與雙底角成形", setup), ("高位接應線索", received), ("接應後", w.at(w.times[received]+400))],
                                 [("entry_separation", "起手時發起者與接應高位距離", "distance", handler, post, index, index)], "Horns 高位接應起手式")
                            break
                        defense = [j for j in range(10) if j not in offense]
                        hd = min(defense, key=lambda j: np.linalg.norm(w.xy[index, handler]-w.xy[index, j]))
                        for later in range(t+200, int(min(t+3500, w.times[-1]-600)), rules.scan_ms):
                            k = w.at(later)
                            separation = np.linalg.norm(w.xy[k, handler]-w.xy[k, post])
                            if (separation <= rules.screen_near_ft and w.speed(k, post) <= rules.screen_speed_ft_s
                                    and np.linalg.norm(w.xy[k, post]-w.xy[k, hd]) <= 4
                                    and w.holder(later-200, later+200) == handler
                                    and np.linalg.norm(w.xy[index, handler]-w.xy[index, post])-separation >= 3):
                                end = w.at(later+600)
                                if (np.linalg.norm(w.xy[end, handler]-w.xy[end, post])-separation >= 2
                                        and np.linalg.norm(w.xy[end, handler]-w.xy[index, handler]) >= 6):
                                    emit(w, "horns", side, shape, [("雙高位與雙底角成形", setup), ("高位掩護交會線索", k), ("發起者離開交會點", end)],
                                         [("screen_separation", "交會時發起者與高位候選距離", "distance", handler, post, k, k),
                                          ("initiator_motion", "成形後發起者淨位移", "displacement", handler, None, index, end)], "Horns 持球掩護起手式")
                                    break
                shape = _floppy_shape(coordinates[index], handler, offense) if "floppy" in enabled else None
                if shape and _held(w, coordinates, index, shape, offense, handler, _floppy_shape):
                    cutter = shape["receiver"]
                    for later in range(t+600, int(min(t+rules.followup_ms, w.times[-1]-200)), rules.scan_ms):
                        end = w.at(later)
                        y = coordinates[end, cutter, 1]
                        if not (8 <= coordinates[end, cutter, 0] <= 30 and (y <= 15 or y >= 35)):
                            continue
                        used = [shape[k] for k in ("screen_1", "screen_2", "screen_3") if (coordinates[index, shape[k], 1] < 25) == (y < 25)]
                        passes = []
                        for s in used:
                            ks = range(index+1, end+1)
                            k = min(ks, key=lambda k: np.linalg.norm(w.xy[k, cutter]-w.xy[k, s]))
                            if np.linalg.norm(w.xy[k, cutter]-w.xy[k, s]) <= rules.screen_near_ft and w.speed(k, s) <= rules.screen_speed_ft_s:
                                passes.append(k)
                        if len(passes) != len(used) or (len(passes) == 2 and abs(w.times[passes[0]]-w.times[passes[1]]) < 120):
                            continue
                        received = w.receive(cutter, later, later+1200)
                        if received is not None:
                            cross = min(passes)
                            first_screen = used[passes.index(cross)]
                            emit(w, "floppy", side, shape, [("籃下接應與兩側單雙掩護配置", w.at(t-rules.formation_dwell_ms)), ("接應者繞出掩護", cross), ("外側接應線索", received)],
                                 [("receiver_motion", "接應者由籃下至接應位置淨位移", "displacement", cutter, None, index, received),
                                  ("screen_separation", "繞出時與選定掩護者距離", "distance", cutter, first_screen, cross, cross)], "Floppy 雙掩護側繞出接應" if len(used) == 2 else "Floppy 單掩護側繞出接應")
                            break
                # Elevator requires a cutter crossing the gate, closing, then a receiver cue.
                if "elevator" not in enabled or t+600+rules.receive_dwell_ms > w.times[-1]:
                    continue
                for a, b in combinations([j for j in offense if j != handler], 2):
                    gate = coordinates[index, [a, b]]
                    gap = float(np.linalg.norm(gate[0]-gate[1]))
                    if not (12 <= gate[:, 0].mean() <= 26 and abs(gate[0, 0]-gate[1, 0]) <= 3 and 4 <= gap <= 12
                            and max(w.speed(index, a), w.speed(index, b)) <= rules.screen_speed_ft_s):
                        continue
                    for cutter in set(offense)-{handler, a, b}:
                        point = coordinates[index, cutter]
                        if not (abs(point[0]-gate[:, 0].mean()) <= 2.5 and min(gate[:, 1])+.5 < point[1] < max(gate[:, 1])-.5):
                            continue
                        before, after = w.at(t-600), w.at(t+600)
                        pre_gate, post_gate = coordinates[before, [a, b]], coordinates[after, [a, b]]
                        if not (coordinates[before, cutter, 0] <= pre_gate[:, 0].mean()-3
                                and coordinates[after, cutter, 0] >= post_gate[:, 0].mean()+3
                                and np.linalg.norm(post_gate[0]-post_gate[1]) <= gap-.75
                                and np.linalg.norm(w.xy[before, cutter]-w.ball[before]) > 4):
                            continue
                        received = w.receive(cutter, t+600, t+2600)
                        if received is None or coordinates[received, cutter, 0] < 20:
                            continue
                        roles = {"initiator": handler, "receiver": cutter, "gate_a": a, "gate_b": b,
                                 "spacer": next(iter(set(offense)-{handler, cutter, a, b}))}
                        emit(w, "elevator", side, roles, [("接應者位於雙人門籃框側", before), ("接應者穿過雙人門", index), ("雙人門靠攏", after), ("外側接應線索", received)],
                             [("gate_before", "穿門時雙人門間距", "distance", a, b, index, index),
                              ("gate_after", "穿門後雙人門間距", "distance", a, b, after, after),
                              ("receiver_motion", "接應者由門內至接應位置淨位移", "displacement", cutter, None, before, received)], "Elevator 穿門合門接應")
                if len(candidates) >= rules.max_candidates:
                    break
            if len(candidates) >= rules.max_candidates:
                break
    candidates.sort(key=lambda c: (c["anchor"]["t_ms"], c["pattern"]))
    for i, c in enumerate(candidates):
        c["candidate_id"] = f'{clip["clip_id"]}-play-{i+1:03d}'
    return {"schema_version": VERSION, "kind": "named_play_patterns", "clip_id": clip["clip_id"],
            "source": {"input_clip_sha256": clip_sha256, "tracking_source_sha256": clip["provenance"]["source_file_sha256"]},
            "method": {"kind": "untrained_temporal_pattern_rules", "version": VERSION, "config": asdict(rules)},
            "validation": {"trained_model": False, "independent_accuracy_verified": False, "api_called": False},
            "definitions": PATTERNS, "references": REFERENCES, "candidates": candidates,
            "coverage": {"continuous_blocks": len(blocks), "valid_frames": sum(map(len, blocks)), "source_frames": len(clip["frames"])},
            "unmatched_meaning": "目前規則無法判定；不代表沒有戰術。局部視窗、缺球、缺人、方向不明或未支援變體都可能造成未辨識。"}
