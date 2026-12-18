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
# Who a step without a measurement is about, as the viewer's step card says it
# (frontend/workbench.mjs unmeasuredStepDescriptions; a test keeps the two equal).
STEP_WHO = {
    "低位無球接應配置": "{receiver} 在低位站位。",
    "雙高位與雙底角成形": "{post_a} 與 {post_b} 站在高位，{corner_a} 與 {corner_b} 分站底角。",
    "高位接應線索": "{post} 在高位接應。",
    "接應後": "{post} 在高位接應後繼續配合。",
    "發起者離開交會點": "{initiator} 離開高位交會點。",
    "籃下接應與兩側單雙掩護配置": "{receiver} 從籃下準備繞出。",
    "外側接應線索": "{receiver} 移向外側接應。",
    "接應者位於雙人門籃框側": "{receiver} 在 {gate_a} 與 {gate_b} 的靠籃一側。",
    "接應者穿過雙人門": "{receiver} 從 {gate_a} 與 {gate_b} 之間穿過。",
    "底線橫切起始": "{receiver} 在底線附近準備橫切。",
    "原掩護者向外接應": "{low_screener} 移向外側接應。",
    "強側三角與弱側雙人成形": "{initiator}、{corner} 與 {low_post} 在一側形成三角站位。",
    "底角傳入低位線索": "{low_post} 在低位接應 {corner}。",
    "外圍傳切起始配置": "{initiator} 與 {receiver} 在外圍站位，{filler} 準備補位。",
    "第一傳與傳球者切入": "{receiver} 接應，{initiator} 開始切入。",
    "隊友補位接第二傳": "{filler} 補到 {initiator} 先前的位置接應。",
    "第二名傳球者切入": "{receiver} 接著向籃框切入。",
    "外圍發起與高位配置": "{high_post} 在高位站位，{receiver} 留在外圍。",
    "外圍隊友向籃框背切": "{receiver} 從外圍向籃框背切。",
    "近籃接應線索": "{receiver} 到籃框附近接應。",
    "持球掩護接近線索": "{initiator} 與 {roller} 開始靠近。",
    "原掩護者順下": "{roller} 向籃框順下。",
}
BALL_PROXIMITY_FT = 3
TIME_TOLERANCE = 0.05


def candidate_facts(packet, outcome=False):
    """Coordinates stay here. The only reported ball relation is nearest within 3 ft.

    outcome: False when the clip has no outcome file; otherwise the candidate's entry from
    basketball_tactics.outcomes (its "outcome" may be None).
    """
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
    facts = {
        "candidate": {"name": packet["name"], "status": "待確認", "definition": packet["definition"]["definition"]},
        "roles": [{"role": f"P{i}", "player": names[r["player_id"]], "description": ROLE_NAMES.get(key, "隊友")}
                  for i, (key, r) in enumerate(packet["roles"].items(), 1)],
        "ball_handler_rule": "影格中離球最近且平面球距 < 3 ft 的球員。null 表示無法推定。這只是軌跡推定。",
        "steps": steps,
        "limitations": ["規則選取的局部片段。步驟和角色屬於候選線索。",
                        "追蹤位置無法確認是否實際掩護接觸、手遞手傳球、攻守責任或出手結果。"],
    }
    if outcome is not False:
        # The outcome prompt also names who each unmeasured step is about; without it the model
        # took the nearest player to the ball for the step's actor (e89: Cunningham for Douglas).
        add_step_who(packet, steps, names)
        facts["possession_outcome"] = outcome_fact(packet, outcome)
        facts["limitations"][1] = "追蹤位置無法確認是否實際掩護接觸、手遞手傳球或攻守責任。回合結果只來自逐球紀錄。"
    return facts


def add_step_who(packet, steps, names):
    roles = {key: role["player_id"] for key, role in packet["roles"].items()}
    entry = next((m for m in packet["measurements"].values() if m["key"] == "entry_separation"), None)
    if entry:
        roles["post"] = entry["other_player_id"]
    for step, stage in zip(steps, packet["stages"]):
        template = STEP_WHO.get(stage["label"])
        keys = re.findall(r"\{(\w+)\}", template or "")
        if step["measurements"] or not template or not all(roles.get(k) in names for k in keys):
            continue
        step["who"] = re.sub(r"\{(\w+)\}", lambda m: names[roles[m[1]]], template)


def outcome_fact(packet, entry):
    """The play-by-play result as S3 sees it: names, actions and candidate roles, no ids."""
    o = entry["outcome"] if entry else None
    if o is None:
        return {"evidence_id": "o1", "source": "NBA 逐球紀錄", "result": None, "note": "片段結束前沒有這次進攻的結果紀錄。"}
    roles = {key: f"P{i}（{ROLE_NAMES.get(key, '隊友')}）" for i, key in enumerate(packet["roles"], 1)}
    return {
        "evidence_id": "o1", "source": "NBA 逐球紀錄，時間精度約一秒", "summary": o["summary"], "result": o["label"], "shot": o["shot"],
        "clip_s": o["clip_s"], "after_last_step_s": o["after_last_step_s"],
        "people": [{"player": p["name"], "action": p["action"], "team": "進攻方" if p["team"] == "offense" else "防守方",
                     "candidate_role": roles.get(p["role_key"])} for p in o["players"]],
    }


def fact_refs(facts):
    refs = {entry["evidence_id"]: entry for step in facts["steps"] for entry in (step, *step["measurements"])}
    if "possession_outcome" in facts:
        refs["o1"] = facts["possession_outcome"]
    return refs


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
    times = {row[key] for row in refs.values() for key in ("clip_s", "from_clip_s", "after_last_step_s") if row.get(key) is not None}
    ball_frames = [row for row in refs.values() if "inferred_ball_handler" in row]
    names = {role["player"] for role in facts["roles"]} | {s["inferred_ball_handler"] for s in steps}
    names.update(name for row in refs.values() for name in row.get("players", []))
    names.update(person["player"] for row in refs.values() for person in row.get("people", []))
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

    # Agent-noun roles (發起者、接應者…) the candidate assigns to named players.
    role_players = {}
    for role in facts["roles"]:
        if role["description"].endswith("者"):
            role_players.setdefault(role["description"], set()).add(role["player"].casefold())

    def wrong_role(sentence):
        """A sentence that gives one named player a role the candidate assigns to someone else."""
        stated, _ = actors(sentence)
        for noun, owners in role_players.items():
            if noun not in sentence:
                continue
            for name in name_patterns:
                for match in name.finditer(sentence):
                    if match.group().casefold() in owners:
                        continue
                    before = sentence[max(0, match.start() - len(noun) - 2):match.start()]
                    after = sentence[match.end():match.end() + len(noun) + 2]
                    if re.search(rf"{noun}[\s（(「]*$", before) or re.search(rf"^[\s）)」（(]*{noun}", after):
                        return True
            if (len(stated) == 1 and not stated <= owners
                    and re.search(rf"角色|擔任|身為|作為|扮演|定位|是[^，。；]{{0,6}}{noun}", sentence)):
                return True
        return False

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
        if wrong_role(sentence):
            mismatch = True
        fragments.append({"text": sentence, "mismatch": mismatch})
    return fragments
