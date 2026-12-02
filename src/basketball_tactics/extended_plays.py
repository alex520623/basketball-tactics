"""Versioned, untrained action-chain candidates. Never infer a whole offence system.

Geometry thresholds are fixed engineering hypotheses, not calibrated accuracy.
Legacy detection remains available; Elevator is excluded from this version.
"""
from copy import deepcopy
from dataclasses import asdict, dataclass
from itertools import combinations

import numpy as np

from basketball_tactics.named_plays import (
    NamedPlayRules, PATTERNS as LEGACY_PATTERNS, REFERENCES as LEGACY_REFERENCES,
    _Window, _segments, recognize_named_plays,
)

VERSION = "2.0.0"
PATTERNS = {key: deepcopy(LEGACY_PATTERNS[key]) for key in ("horns", "floppy")}
PATTERNS.update({
    "flex": {"name": "Flex", "definition": "底線接應者使用低位橫向掩護後，原掩護者再使用另一名隊友的下掩護向外接應。", "scope": "只辨識橫切接續 screen-the-screener 的片段；不能據此確認整場採用 Flex 體系。"},
    "chicago": {"name": "Chicago", "definition": "無球接應者先使用下掩護向外繞出，隨後在近距離球權轉移線索中接續手遞手。", "scope": "下掩護與手遞手均為幾何候選，未確認身體接觸或傳球方式。"},
    "spain_pnr": {"name": "Spain Pick-and-Roll", "definition": "持球掩護後，第三名進攻者靠近順下者原防守參考並提供第二掩護線索，原掩護者向籃框移動。", "scope": "只辨識擋拆、第二掩護與順下的相容動作鏈；防守責任與背掩護意圖未確認。"},
    "princeton": {"name": "Princeton", "definition": "高位接球策應之後，外圍隊友越過原防守參考向籃框背切，接續近籃接球線索。", "scope": "高位策應背切也見於其他體系；此候選不等同確認普林斯頓進攻。"},
    "triangle": {"name": "Triangle", "definition": "同側側翼、底角、低位形成三角並保留弱側雙人配置，球依序由側翼轉底角再進入低位。", "scope": "只辨識強側三角傳導片段，不能確認整套三角進攻及教練意圖。"},
    "motion": {"name": "Motion", "definition": "外圍傳球後傳球者向籃框切入，另一名隊友補上空位接球，第二名傳球者再切入。", "scope": "只辨識連續傳切補位；無法從座標確認球員是否閱讀防守或整隊採用 Motion 體系。"},
})
REFERENCES = LEGACY_REFERENCES[:1] + [
    {"title": "FIBA WABC Level 3 — offensive sets and movement", "url": "https://assets.fiba.basketball/image/upload/documents-corporate-wabc-coaching-manual-level-3-eng.pdf"},
    {"title": "FIBA — Flex cross-screen followed by screen-the-screener", "url": "https://www.fiba.basketball/en/news/bcl-22-23-news-tactics-board-aek-s-royal-execution"},
    {"title": "FIBA Europe Terminology — Spain ball screen", "url": "https://assets.fiba.basketball/image/upload/v1727441380/documents-corporate-regional-offices-europe-programs-fiba-europe-coaching-certificate-fiba-europe-basketball-terminology.pdf"},
    {"title": "Denver Nuggets — Chicago pindown into handoff", "url": "https://www.nba.com/nuggets/news/julian-strawther-is-a-name-to-watch-there-are-a-lot-more-layers-to-my-game-2"},
]


@dataclass(frozen=True)
class ExtendedPlayRules:
    hold_dwell_ms: int = 200
    same_holder_gap_ms: int = 400
    sequence_ms: int = 8000
    screen_near_ft: float = 5.5
    screen_speed_ft_s: float = 7.0
    defender_near_ft: float = 7.0
    max_per_pattern: int = 4


def _holds(w, rules):
    """Stable proximity cues; consolidate repeated cues, keep ownership inferred."""
    result, start = [], 0
    for end in range(1, len(w.votes)+1):
        if end < len(w.votes) and w.votes[end] == w.votes[start]:
            continue
        player = int(w.votes[start])
        if player >= 0 and w.times[end-1]-w.times[start] >= rules.hold_dwell_ms:
            if result and result[-1]["player"] == player and w.times[start]-w.times[result[-1]["end"]] <= rules.same_holder_gap_ms:
                result[-1]["end"] = end-1
            else:
                result.append({"player": player, "start": start, "end": end-1})
        start = end
    return result


def _distance(w, i, a, b):
    return float(np.linalg.norm(w.xy[i, a]-w.xy[i, b]))


def _screen_cross(w, mover, screener, start, end, rules):
    """Approach, close low-speed screen and departure; not merely co-location."""
    if end <= start or w.times[end]-w.times[start] < 400:
        return None
    distances = np.linalg.norm(w.xy[start:end+1, mover]-w.xy[start:end+1, screener], axis=1)
    k = start+int(np.argmin(distances))
    if (not start < k < end or distances[k-start] > rules.screen_near_ft
            or distances[0]-distances[k-start] < 2 or distances[-1]-distances[k-start] < 2
            or w.speed(k, screener) > rules.screen_speed_ft_s
            or np.linalg.norm(w.xy[end, mover]-w.xy[start, mover]) < 6):
        return None
    before = w.xy[start, mover]-w.xy[k, screener]
    after = w.xy[end, mover]-w.xy[k, screener]
    if float(before @ after) > 0:
        return None
    opponents = [j for j, pid in enumerate(w.ids) if w.teams[pid] != w.teams[w.ids[mover]]]
    if min(_distance(w, k, screener, j) for j in opponents) > rules.defender_near_ft:
        return None
    return k


def recognize_extended_plays(clip, clip_sha256, rules=None):
    rules = rules or ExtendedPlayRules()
    base_rules = NamedPlayRules()
    data = recognize_named_plays(clip, clip_sha256, base_rules, enabled_patterns=("horns", "floppy"))
    data.update(schema_version=VERSION, definitions=deepcopy(PATTERNS), references=deepcopy(REFERENCES))
    data["method"] = {"kind": "untrained_temporal_pattern_rules", "version": VERSION,
                      "config": {"legacy": asdict(base_rules), "extended": asdict(rules), "enabled_patterns": list(PATTERNS), "disabled_patterns": ["elevator"]}}
    names = {p["player_id"]: " ".join(filter(None, (p.get("first_name"), p.get("last_name")))) or p["player_id"] for p in clip["players"]}
    candidates = data["candidates"]

    def emit(w, pattern, side, active, offense, stages, measures, variant):
        if len(candidates) >= base_rules.max_candidates or sum(c["pattern"] == pattern for c in candidates) >= rules.max_per_pattern:
            return
        indices = [i for _, i in stages]
        if indices != sorted(indices) or indices[-1] <= indices[0]:
            return
        start, anchor, end = indices[0], indices[1], indices[-1]
        if any(first < start or last > end or first > last for _, _, _, _, _, first, last in measures):
            raise ValueError("Measurement references must remain inside the observed candidate window")
        if any(c["pattern"] == pattern and c["offense_team_id"] == w.teams[w.ids[offense[0]]]
               and abs(c["anchor"]["t_ms"]-int(w.times[anchor])) < base_rules.dedup_ms for c in candidates):
            return
        roles = dict(active)
        for j, player in enumerate(sorted(set(offense)-set(roles.values()))):
            roles[f"spacer_{chr(97+j)}"] = player
        if len(roles) != 5 or len(set(roles.values())) != 5:
            raise ValueError("Extended pattern must retain five distinct offensive roles")
        sampled = sorted(set(indices) | {w.at(t) for t in range(int(w.times[start]), int(w.times[end])+1, 200)})
        metrics = []
        for key, label, kind, a, b, first, last in measures:
            metrics.append({"key": key, "label": label, "kind": kind, "unit": "ft",
                            "value": _distance(w, first, a, b) if kind == "distance" else float(np.linalg.norm(w.xy[last, a]-w.xy[first, a])),
                            "player_id": w.ids[a], "other_player_id": w.ids[b] if b is not None else None,
                            "start_frame_index": w.frames[first]["frame_index"], "end_frame_index": w.frames[last]["frame_index"]})
        candidates.append({"candidate_id": "pending", "pattern": pattern, "name": PATTERNS[pattern]["name"], "variant": variant,
            "status": "unvalidated_pattern_candidate", "offense_team_id": w.teams[w.ids[offense[0]]],
            "direction": {"basket_side": side, "confirmed": False, "basis": "Both basket hypotheses checked; observed action chain fits this side"},
            "range": {"start_frame_index": w.frames[start]["frame_index"], "end_frame_index": w.frames[end]["frame_index"]},
            "anchor": {"frame_index": w.frames[anchor]["frame_index"], "t_ms": int(w.times[anchor]), "source_timestamp_ms": w.frames[anchor]["source_timestamp_ms"]},
            "roles": {key: {"player_id": w.ids[j], "player_name": names[w.ids[j]], "inferred": True} for key, j in roles.items()},
            "stages": [{"label": label, "frame_index": w.frames[j]["frame_index"], "t_ms": int(w.times[j])} for label, j in stages],
            "measurements": metrics,
            "evidence_frames": [{"frame_index": w.frames[j]["frame_index"], "t_ms": int(w.times[j]), "source_timestamp_ms": w.frames[j]["source_timestamp_ms"],
                                 "players": [{k: p[k] for k in ("player_id", "team_id", "x", "y")} for p in w.frames[j]["players"]],
                                 "ball": {k: w.frames[j]["ball"][k] for k in ("x", "y")}} for j in sampled],
            "limitations": ["規則吻合是待驗證候選；沒有人工戰術真值或已驗證準確率。", "球權、掩護接觸、攻擊方向與防守責任均由幾何線索推估。", PATTERNS[pattern]["scope"]]})

    for block in _segments(clip, base_rules):
        if block[-1]["t_ms"]-block[0]["t_ms"] < 1800:
            continue
        w = _Window(block, base_rules)
        holds = _holds(w, rules)
        for side in ("left", "right"):
            p = w.xy.copy()
            if side == "right":
                p[:, :, 0] = 94-p[:, :, 0]
            for n, possession in enumerate(holds):
                h, begin = possession["player"], possession["start"]
                offense = [j for j, pid in enumerate(w.ids) if w.teams[pid] == w.teams[w.ids[h]]]
                if max(p[begin, offense, 0]) > 47:
                    continue
                future = [r for r in holds[n+1:] if w.times[r["start"]]-w.times[begin] <= rules.sequence_ms]
                if not future:
                    continue
                first = future[0]
                r, catch = first["player"], first["start"]
                if r not in offense or r == h:
                    continue

                # Chicago: off-ball pindown must precede a close ownership exchange.
                hand_start = w.at(max(w.times[begin], w.times[catch]-400))
                hand_end = w.at(min(w.times[-1], w.times[catch]+120))
                hand = min(range(hand_start, hand_end+1), key=lambda j: _distance(w, j, h, r))
                if (w.times[catch]-w.times[begin] >= 700 and _distance(w, hand, h, r) <= rules.screen_near_ft
                        and p[begin, r, 0] <= 20 and p[hand, r, 0]-p[begin, r, 0] >= 6
                        and p[hand, r, 0] >= 18 and _distance(w, begin, h, r) >= 8):
                    for s in set(offense)-{h, r}:
                        k = _screen_cross(w, r, s, begin, hand, rules)
                        if k is not None and 200 <= w.times[hand]-w.times[k] <= 3500:
                            confirmed = w.at(w.times[catch]+rules.hold_dwell_ms)
                            emit(w, "chicago", side, {"initiator": h, "receiver": r, "screener": s}, offense,
                                 [("低位無球接應配置", begin), ("下掩護繞出線索", k), ("近距離交接與持續接球線索", confirmed)],
                                 [("screen_gap", "繞出時與掩護候選距離", "distance", r, s, k, k),
                                  ("handoff_gap", "交接時兩人距離", "distance", h, r, hand, hand)], "Chicago 下掩護接續手遞手")

                # High-post pass then a guarded perimeter player's backdoor reception.
                if 15 <= p[catch, r, 0] <= 26 and 14 <= p[catch, r, 1] <= 36 and p[begin, h, 0] >= 25:
                    later = next((a for a in future[1:] if a["player"] in offense and a["player"] != r), None)
                    if later:
                        c, finish = later["player"], later["start"]
                        opponents = [j for j in range(10) if j not in offense]
                        defender = min(opponents, key=lambda j: _distance(w, catch, c, j))
                        if (p[catch, c, 0] >= 23 and (p[catch, c, 1] <= 18 or p[catch, c, 1] >= 32)
                                and p[finish, c, 0] <= 13 and abs(p[finish, c, 1]-25) <= 13
                                and p[catch, c, 0]-p[finish, c, 0] >= 10
                                and _distance(w, catch, c, defender) <= rules.defender_near_ft
                                and p[finish, c, 0] < p[catch, defender, 0]-4
                                and w.times[finish]-w.times[catch] >= 600):
                            cut = w.at((w.times[catch]+w.times[finish])/2)
                            emit(w, "princeton", side, {"high_post": r, "receiver": c}, offense,
                                 [("外圍發起與高位配置", begin), ("高位接球策應線索", catch), ("外圍隊友向籃框背切", cut), ("近籃接應線索", finish)],
                                 [("backdoor_motion", "高位策應後接應者淨位移", "displacement", c, None, catch, finish),
                                  ("guard_gap", "背切前最近防守參考距離", "distance", c, defender, catch, catch)], "Princeton 高位策應背切片段")

                # Strong-side triangle: sustained spacing and wing -> corner -> low post.
                for sign in (-1, 1):
                    y = lambda j, k: (p[j, k, 1]-25)*sign
                    if not (15 <= p[begin, h, 0] <= 34 and y(begin, h) >= 7
                            and p[begin, r, 0] <= 13 and y(begin, r) >= 15):
                        continue
                    later = next((a for a in future[1:] if a["player"] in offense and a["player"] not in (h, r)), None)
                    if not later:
                        continue
                    post, end = later["player"], later["start"]
                    rest = set(offense)-{h, r, post}
                    if not (4 <= p[begin, post, 0] <= 15 and 2 <= y(begin, post) <= 13
                            and all(y(begin, j) < 0 and p[begin, j, 0] >= 15 for j in rest)
                            and w.times[catch]-w.times[begin] >= 400 and w.times[end]-w.times[catch] >= 300
                            and p[end, post, 0] <= 18 and y(end, post) >= 0):
                        continue
                    dwell = w.at(w.times[begin]+400)
                    if any(np.linalg.norm(p[dwell, j]-p[begin, j]) > 5 for j in offense):
                        continue
                    emit(w, "triangle", side, {"initiator": h, "corner": r, "low_post": post}, offense,
                         [("強側三角與弱側雙人成形", begin), ("側翼轉底角接應", catch), ("底角傳入低位線索", end)],
                         [("wing_corner", "起手側翼與底角間距", "distance", h, r, begin, begin),
                          ("corner_post", "底角接球時與低位間距", "distance", r, post, catch, catch)], "Triangle 強側三角傳導片段")

                # Motion cue needs two passes, a cutter, a distinct filler, then a second cut.
                later = next((a for a in future[1:] if a["player"] in offense and a["player"] not in (h, r)), None)
                if later:
                    filler, third = later["player"], later["start"]
                    end = w.at(w.times[third]+800)
                    if (w.times[end]-w.times[third] >= 600 and p[begin, h, 0] >= 25
                            and p[begin, r, 0] >= 22 and p[catch, r, 0] >= 20
                            and p[begin, h, 0]-p[third, h, 0] >= 8 and p[third, h, 0] <= 20
                            and np.linalg.norm(p[third, filler]-p[begin, h]) <= 6
                            and np.linalg.norm(p[begin, filler]-p[begin, h]) >= 9
                            and p[third, r, 0]-p[end, r, 0] >= 6
                            and w.times[third]-w.times[catch] >= 600):
                        emit(w, "motion", side, {"initiator": h, "receiver": r, "filler": filler}, offense,
                             [("外圍傳切起始配置", begin), ("第一傳與傳球者切入", catch), ("隊友補位接第二傳", third), ("第二名傳球者切入", end)],
                             [("first_cut", "第一名傳球者切入淨位移", "displacement", h, None, catch, third),
                              ("second_cut", "第二名傳球者切入淨位移", "displacement", r, None, third, end)], "Motion 連續傳切補位片段")

            # Screen-based chains need the original ball handler to retain proximity.
            for t in range(int(w.times[0])+800, int(w.times[-1])-1000, base_rules.scan_ms):
                i = w.at(t)
                h = w.holder(t-400, t+200)
                if h is None:
                    continue
                offense = [j for j, pid in enumerate(w.ids) if w.teams[pid] == w.teams[w.ids[h]]]
                if max(p[i, offense, 0]) > 47:
                    continue
                before, after = w.at(t-600), w.at(t+1000)
                defense = [j for j in range(10) if j not in offense]
                hd = min(defense, key=lambda j: _distance(w, before, h, j))
                for s in set(offense)-{h}:
                    near = _distance(w, i, h, s)
                    if not (near <= rules.screen_near_ft and _distance(w, before, h, s)-near >= 2
                            and _distance(w, i, s, hd) <= rules.defender_near_ft and w.speed(i, s) <= rules.screen_speed_ft_s
                            and p[i, s, 0]-p[after, s, 0] >= 6 and abs(p[after, s, 1]-25) <= 13
                            and np.linalg.norm(w.xy[after, h]-w.xy[before, h]) >= 6
                            and _distance(w, after, h, s)-near >= 2):
                        continue
                    sd = min((j for j in defense if j != hd), key=lambda j: _distance(w, before, s, j))
                    if _distance(w, before, s, sd) > rules.defender_near_ft:
                        continue
                    for back in set(offense)-{h, s}:
                        j = min(range(i, after+1), key=lambda j: _distance(w, j, back, sd))
                        if (w.times[j]-t < 120 or _distance(w, j, back, sd) > rules.screen_near_ft
                                or _distance(w, before, back, sd)-_distance(w, j, back, sd) < 1.5
                                or p[j, back, 0] > p[j, sd, 0]+2.5 or w.speed(j, back) > rules.screen_speed_ft_s
                                or np.linalg.norm(w.xy[before, back]-w.ball[before]) <= 4):
                            continue
                        emit(w, "spain_pnr", side, {"initiator": h, "roller": s, "back_screener": back}, offense,
                             [("持球掩護接近線索", before), ("持球掩護交會線索", i), ("第三人與順下防守參考交會", j), ("原掩護者順下", after)],
                             [("ball_screen", "持球掩護交會距離", "distance", h, s, i, i),
                              ("back_screen", "第三人與順下防守參考距離", "distance", back, sd, j, j),
                              ("roll", "原掩護者順下淨位移", "displacement", s, None, i, after)], "Spain 擋拆與第三人背掩護線索")

            # Flex: baseline cross-screen then the original screener receives a down screen.
            for t in range(int(w.times[0])+600, int(w.times[-1])-1800, 400):
                begin = w.at(t)
                h = w.holder(t-400, t)
                if h is None:
                    continue
                offense = [j for j, pid in enumerate(w.ids) if w.teams[pid] == w.teams[w.ids[h]]]
                if max(p[begin, offense, 0]) > 47:
                    continue
                for cutter in set(offense)-{h}:
                    if not (p[begin, cutter, 0] <= 15 and abs(p[begin, cutter, 1]-25) >= 10):
                        continue
                    cross_end = next((w.at(t+dt) for dt in range(600, 3001, 200)
                                      if t+dt <= w.times[-1] and p[w.at(t+dt), cutter, 0] <= 16
                                      and (p[begin, cutter, 1]-25)*(p[w.at(t+dt), cutter, 1]-25) < -70), None)
                    if cross_end is None:
                        continue
                    for low in set(offense)-{h, cutter}:
                        if not (p[begin, low, 0] <= 18 and abs(p[begin, low, 1]-25) <= 12):
                            continue
                        cross = _screen_cross(w, cutter, low, begin, cross_end, rules)
                        if cross is None:
                            continue
                        for receive in holds:
                            end = receive["start"]
                            if receive["player"] != low or not 400 <= w.times[end]-w.times[cross_end] <= 4000 or p[end, low, 0]-p[cross, low, 0] < 7:
                                continue
                            for down in set(offense)-{cutter, low}:
                                k = _screen_cross(w, low, down, cross_end, end, rules)
                                if k is not None and k > cross:
                                    emit(w, "flex", side, {"receiver": cutter, "low_screener": low, "down_screener": down}, offense,
                                         [("底線橫切起始", begin), ("使用低位橫向掩護", cross), ("原掩護者使用下掩護", k), ("原掩護者向外接應", end)],
                                         [("cross_gap", "底線橫切與低位掩護候選距離", "distance", cutter, low, cross, cross),
                                          ("down_gap", "原掩護者與下掩護候選距離", "distance", low, down, k, k)], "Flex 橫切接續下掩護接應")

    candidates.sort(key=lambda c: (c["anchor"]["t_ms"], c["pattern"]))
    for n, candidate in enumerate(candidates):
        candidate["candidate_id"] = f'{clip["clip_id"]}-play-{n+1:03d}'
    return data
