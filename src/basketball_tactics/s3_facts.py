"""Project source-verified named-play evidence into facts for S3."""
from collections import Counter
import math
import re


ASSESSMENTS = {
    "supports": "identified_pattern",
    "partially_supports": "insufficient_evidence",
    "does_not_support": "no_clear_pattern",
}
ROLE_NAMES = {
    "initiator": "發起者", "receiver": "接應者", "screener": "掩護者",
    "post_a": "高位 A", "post_b": "高位 B", "corner_a": "底角 A", "corner_b": "底角 B",
    "screen_1": "掩護配置 A", "screen_2": "掩護配置 B", "screen_3": "掩護配置 C",
    "gate_a": "門柱 A", "gate_b": "門柱 B", "spacer": "其他隊友", "high_post": "高位策應",
    "low_post": "低位接應", "corner": "底角接應", "roller": "順下者", "back_screener": "第二掩護",
    "low_screener": "低位掩護", "down_screener": "掩護者", "filler": "補位接應",
    "spacer_a": "拉開空間", "spacer_b": "拉開空間", "spacer_c": "拉開空間",
}
CHICAGO_STEPS = ("低位接應", "下掩護繞出", "手遞手")
BALL_PROXIMITY_FT = 3
TIME_TOLERANCE = 0.05


def candidate_facts(packet):
    """Coordinates stay here. The only reported ball relation is nearest within 3 ft."""
    surnames = Counter(p.get("last_name") for p in packet["players"])
    names = {
        p["player_id"]: p["last_name"] if p.get("last_name") and surnames[p["last_name"]] == 1 else
        " ".join(filter(None, (p.get("first_name"), p.get("last_name"))))
        for p in packet["players"]
    }
    snapshots = {f["frame_index"]: f for f in packet["snapshots"]}

    def at(index):
        return {"clip_s": round(snapshots[index]["t_ms"] / 1000, 2), "frame": index + 1}

    def ball_player(index):
        f = snapshots[index]
        if not f["ball"] or not f["players"]:
            return None
        ranked = sorted(
            (math.hypot(p["x"] - f["ball"]["x"], p["y"] - f["ball"]["y"]), p["player_id"])
            for p in f["players"]
        )
        distance, nearest = ranked[0]
        if distance < BALL_PROXIMITY_FT and (len(ranked) == 1 or not math.isclose(distance, ranked[1][0], abs_tol=1e-9)):
            return names[nearest] or None
        return None

    stages = packet["stages"]
    steps = [{
        "step": i + 1, "label": CHICAGO_STEPS[i] if packet["pattern"] == "chicago" else s["label"],
        "evidence_id": f'f{s["frame_index"]:05d}', **at(s["frame_index"]),
        "inferred_ball_handler": ball_player(s["frame_index"]), "measurements": [],
    } for i, s in enumerate(stages)]
    for i, measurement in enumerate(packet["measurements"].values(), 1):
        start, end = measurement["start_frame_index"], measurement["end_frame_index"]
        stage = max((j for j, s in enumerate(stages) if s["frame_index"] <= end), default=0)
        if measurement["key"] == "handoff_gap":
            stage = len(steps) - 1
        distance = measurement["kind"] == "distance"
        row = {
            "evidence_id": f"m{i:02d}", "label": measurement["label"],
            "relation": "兩名球員之間的距離" if distance else "同一球員的淨位移",
            "players": [names[measurement["player_id"]]],
            **at(end), "inferred_ball_handler": ball_player(end), "value_ft": round(measurement["value"], 2),
        }
        if distance:
            row["players"].append(names[measurement["other_player_id"]])
        else:
            row["from_clip_s"] = at(start)["clip_s"]
        steps[stage]["measurements"].append(row)
    for step in steps:
        rows = step["measurements"]
        if rows:
            primary = next((row for row in rows if len(row["players"]) == 2), rows[0])
            index = primary["frame"] - 1
            step.update(evidence_id=f"f{index:05d}", **at(index),
                        inferred_ball_handler=primary["inferred_ball_handler"])
    return {
        "candidate": {"name": packet["name"], "status": "待確認", "definition": packet["definition"]["definition"]},
        "roles": [{"role": f"P{i}", "player": names[r["player_id"]], "description": ROLE_NAMES.get(key, "隊友")}
                  for i, (key, r) in enumerate(packet["roles"].items(), 1)],
        "ball_handler_rule": "影格中離球最近且平面球距 < 3 ft 的球員。null 表示無法推定。這只是軌跡推定。",
        "steps": steps,
        "limitations": ["規則選取的局部片段。步驟和角色屬於候選線索。",
                        "追蹤位置無法確認是否實際掩護接觸、手遞手傳球、攻守責任或出手結果。"],
    }


def fact_refs(facts):
    return {entry["evidence_id"]: entry for step in facts["steps"] for entry in (step, *step["measurements"])}


_TIME_UNIT = r"(?:seconds?|sec|s)(?![A-Za-z0-9])|秒"
_DISTANCE_UNIT = r"(?:ft|feet|foot)(?![A-Za-z0-9])|英[尺呎]"
_TIME = re.compile(rf"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:{_TIME_UNIT})", re.I)
_CLOCK = re.compile(r"(?<!\d)\d{1,3}[:：]\d{2}(?:\.\d+)?(?!\d)")
_UNIT = re.compile(rf"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:{_DISTANCE_UNIT})", re.I)
_BARE_DECIMAL = re.compile(rf"(?<![\d.])\d+\.\d+(?![\d.]|\s*(?:{_TIME_UNIT}|{_DISTANCE_UNIT}))", re.I)
_NUMBER = r"[+-]?(?:\d+\.\d+|\d+|\.\d+)"
_COORDINATE = re.compile(
    rf"[(（\[［]\s*{_NUMBER}\s*[,，/]\s*{_NUMBER}(?:\s*[,，/]\s*{_NUMBER})?\s*[)）\]］]"
    rf"|(?:\b[xyz]\b\s*[:：=]\s*{_NUMBER})(?:\s*[,，;； ]\s*\b[xyz]\b\s*[:：=]\s*{_NUMBER})*"
    rf"|(?:座標|坐標)\s*[:：為是]?\s*{_NUMBER}\s*[,，/]\s*{_NUMBER}", re.I,
)
_PLAYER_ID = re.compile(r"(?:球員\s*ID|player[_ ]?id)\s*[:：=#]?\s*\d+|(?<!\d)\d{6,}(?!\d)", re.I)
_HOLDER = re.compile(
    r"持球|控球|(?:獲得|拿到|取得|掌握)球權|球權(?:由|在|屬於|轉移(?:給|到|至))"
    r"|帶球|拿球|球在[^。；，]+?手上|ball\s*handler", re.I,
)
_BALL_DISTANCE = re.compile(r"(?:與|離|距|到|和|及|跟)球|球(?:距|與|和|離)|持球距離|ball", re.I)
_SENTENCES = re.compile(r"[^。！？；\n]+[。！？；\n]*|[。！？；\n]+")
_NUMBERED_REFERENCE = re.compile(r"(?:步驟\s*(?P<step>\d+)|影格\s*(?P<frame>\d+)|第\s*(?P<ordinal>\d+)\s*(?P<unit>步|格|幀)|(?<![A-Za-z0-9])P[1-5](?!\d))", re.I)


def distance_sentence(fact):
    first, second = fact["players"]
    return f'{fact["clip_s"]:.2f}s，{first} 與 {second} 相距 {fact["value_ft"]:.2f} ft。'


def complete_cited_distances(text, measurements):
    """Complete incomplete restatements only when the cited source is unambiguous."""
    parts = []
    for sentence in _SENTENCES.findall(text):
        amounts = list(_UNIT.finditer(sentence))
        if len(amounts) != 1 or _COORDINATE.search(sentence) or _PLAYER_ID.search(sentence) or _CLOCK.search(sentence):
            parts.append(sentence)
            continue
        amount, = amounts
        matches = [m for m in measurements if abs(float(amount[1]) - m["value_ft"]) < 0.005]
        if len(matches) != 1:
            parts.append(sentence)
            continue
        fact = matches[0]
        if any(abs(float(t[1]) - fact["clip_s"]) > TIME_TOLERANCE + 1e-9 for t in _TIME.finditer(sentence)):
            parts.append(sentence)
            continue
        suffix = sentence[amount.end():]
        stop = re.search(r"[,，。！？；\n]", suffix)
        clause = sentence if stop is None else sentence[:amount.end() + stop.start()]
        if (_BALL_DISTANCE.search(clause) or _HOLDER.search(clause)
                or not re.search(r"距離|間距|相距|相隔", clause)
                or re.search(r"假設|如果|若|超過|小於|大於|不到|至少|門檻|上限|下限|不等於|[<>≤≥]|[-−+]\s*\d", clause)):
            parts.append(sentence)
            continue
        unbound = _UNIT.sub("", _TIME.sub("", clause))
        for player in fact["players"]:
            unbound = re.sub(rf"(?<![A-Za-z]){re.escape(player)}(?![A-Za-z])", "", unbound, flags=re.I)
        if re.search(r"[A-Za-z]", unbound):
            parts.append(sentence)
            continue
        # Use the exact source time and people. Independent comments after the amount
        # remain model-authored and pass through the regular validator.
        commentary = suffix[stop.end():].lstrip() if stop else ""
        parts.append(distance_sentence(fact) + commentary)
    return "".join(parts)


def check_narrative(text, facts, ids=()):
    """Return display fragments with mismatches. Coordinates and IDs never reach the viewer."""
    refs = fact_refs(facts)
    cited = [refs[key] for key in ids if key in refs]
    steps = facts["steps"]
    times = {row[key] for row in refs.values() for key in ("clip_s", "from_clip_s") if key in row}
    ball_frames = [row for row in refs.values() if "inferred_ball_handler" in row]
    names = {role["player"] for role in facts["roles"]} | {s["inferred_ball_handler"] for s in steps}
    names.update(name for row in refs.values() for name in row.get("players", []))
    name_patterns = [re.compile(rf"(?<![A-Za-z]){re.escape(n)}(?![A-Za-z])", re.I) for n in sorted(filter(None, names), key=len, reverse=True)]

    def actors(message):
        found = set()
        for pattern in name_patterns:
            matches = list(pattern.finditer(message))
            found.update(m.group().casefold() for m in matches)
            for match in reversed(matches):
                message = message[:match.start()] + " " * len(match.group()) + message[match.end():]
        return found, message

    def close(a, b):
        return abs(a - b) <= TIME_TOLERANCE + 1e-9

    def verified_reference(match):
        step = match["step"] or (match["ordinal"] if match["unit"] == "步" else None)
        frame = match["frame"] or (match["ordinal"] if match["unit"] in {"格", "幀"} else None)
        if step:
            return "" if any(int(step) == s["step"] for s in steps) else match[0]
        if frame:
            return "" if any(int(frame) == r["frame"] for r in refs.values()) else match[0]
        return ""

    fragments = []
    for raw in _SENTENCES.findall(text):
        sentence, coordinates = _COORDINATE.subn("〔座標已移除〕", raw)
        sentence, identifiers = _PLAYER_ID.subn("〔球員 ID 已移除〕", sentence)
        sentence, clocks = _CLOCK.subn("〔時間引用不符〕", sentence)
        mismatch = bool(coordinates or identifiers or clocks)
        explicit_times = [float(m[1]) for m in _TIME.finditer(sentence)]
        if any(not any(close(t, allowed) for allowed in times) for t in explicit_times):
            mismatch = True
            sentence = _TIME.sub(lambda m: m[0] if any(close(float(m[1]), t) for t in times) else "〔時間引用不符〕", sentence)
        active_times = []
        for phrase in re.split(r"(?<!\d)[,，、]|[,，、](?!\d)", sentence):
            stated, remainder = actors(phrase)
            # Players are supplied in Latin script. Any other Latin name or metric is unverified.
            words = re.sub(r"〔[^〕]*〕|(?<![A-Za-z])P[1-5](?!\d)|(?<![A-Za-z])(?:ft|s|sec|seconds?|feet|foot|ID)(?![A-Za-z])", "", remainder, flags=re.I)
            words = re.sub(rf"(?<![A-Za-z]){re.escape(facts['candidate']['name'])}(?![A-Za-z])", "", words, flags=re.I)
            if re.search(r"[A-Za-z]{2,}", words):
                mismatch = True
            active_times = [float(m[1]) for m in _TIME.finditer(phrase)] or active_times
            for measurement in _UNIT.finditer(phrase):
                # Requiring the actual pair and a measurement reference also rejects a ball distance
                # that happens to have the same numeric value as a player-to-player distance.
                possible = [row for row in (cited or refs.values()) if "value_ft" in row
                            and abs(float(measurement[1]) - row["value_ft"]) < 0.005
                            and stated == {name.casefold() for name in row["players"]}
                            and all(any(close(t, row[k]) for k in ("clip_s", "from_clip_s") if k in row) for t in active_times)]
                if not active_times or not possible or _BALL_DISTANCE.search(phrase):
                    mismatch = True
            if _HOLDER.search(phrase):
                if not stated and re.search(r"無法(?:確認|推定|判定)|未確認|未知|不明", phrase):
                    continue
                applicable = [s for s in ball_frames if not ids or s["evidence_id"] in ids]
                anchors = active_times or explicit_times
                if anchors:
                    applicable = [s for s in applicable if any(close(t, s["clip_s"]) for t in anchors)]
                holders = {s["inferred_ball_handler"].casefold() for s in applicable if s["inferred_ball_handler"]}
                if (len(stated) != 1 or not stated <= holders
                        or re.search(r"並非持球|不是持球|未持球|確認持球|確定持球|獲得球權|拿到球權|取得球權", phrase)):
                    mismatch = True
        sentence = _UNIT.sub(lambda m: f"{m[1]} ft", sentence)
        other_numbers = _UNIT.sub("", _TIME.sub("", sentence))
        other_numbers = _NUMBERED_REFERENCE.sub(verified_reference, other_numbers)
        if re.search(r"\d", other_numbers):
            mismatch = True
            # A bare decimal (often a game clock) has no approved unit or meaning.
            sentence = _BARE_DECIMAL.sub("〔數值引用不符〕", sentence)
        fragments.append({"text": sentence, "mismatch": mismatch})
    return fragments
