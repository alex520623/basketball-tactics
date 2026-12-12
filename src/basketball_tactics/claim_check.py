"""Check qualitative claims in AI explanations against the candidate's tracking.

check_narrative (s3_facts) already verifies numbers, times, IDs and ball-holder
claims. This module covers the qualitative relations the prompt leaves to the
model: two players being close or separating, one player moving, and assertions
about things tracking cannot observe (contact, passes, defensive duty).

Each sentence is matched by keyword rules. A claim is "contradicted" only when
the trajectory clearly disagrees at every frame it can refer to, so the count of
contradictions is a conservative lower bound on wrong claims. Parsing is
keyword-based: every contradiction is listed with its sentence for inspection.
Direction words (outside, baseline, toward the basket) are not checked because
the attack direction is unconfirmed.
"""
from collections import Counter
import math
import re

NEAR_FT = 6.0          # at most this far at some referenced frame: closeness supported
FAR_FT = 10.0          # farther than this at every referenced frame: closeness contradicted
SEPARATION_FT = 3.0    # distance growth that supports a separation claim
MOVE_FT = 3.0          # largest displacement within the span that supports a movement claim
STILL_FT = 1.5         # below this the movement claim is contradicted
WINDOW_S = 0.5         # tolerance around a referenced frame (trajectory is sampled every 9 frames)
MOVE_WINDOW_S = 1.0    # span used when a movement claim refers to one frame only
TIME_TOLERANCE_S = 0.1

PROXIMITY = re.compile(r"接近|靠近|貼近|附近|近距離|緊鄰|相鄰|鄰近")
NEGATED_PROXIMITY = re.compile(r"(?:不|未|沒有?|並未|並不)\s*(?:再)?\s*(?:接近|靠近|貼近)")
SEPARATION = re.compile(r"遠離|拉開|分開|甩開|脫離")
MOVEMENT = re.compile(r"繞出|切入|移向|移動|跑向|跑到|跑動|衝向|往外|向外|走向|下沉|上提|回防|移至|撤出|空切|溜底|離開")
UNOBSERVABLE = re.compile(r"完成(?:傳球|手遞手|交接|掩護)|傳球給|傳給|接(?:收)?到[^，。；]{0,4}球|發生接觸|身體接觸|掩護成立|成功|盯防|負責防守|防守責任|出手|得分|犯規")
BALL_RELATION = re.compile(r"球[^，,。；]{0,4}(?:接近|靠近|附近)|(?:接近|靠近)[^，,。；]{0,3}球")
GENERIC_ACTOR = re.compile(r"接應者|發起者|掩護者|持球者|隊友|對手|防守者|球員|其他人")
CONDITIONAL = re.compile(r"^\s*(?:若|如果|假如|假設|倘若|一旦)")
NO_ASSERTION_SECTIONS = ("conditional_suggestions", "limitations")
HEDGE = re.compile(r"未|無(?!球)|不能|尚未|需|須|確認|若|如果|假如|可能|線索|候選|不等於|缺|不足|推測|推定|疑似|相容|是否|待|或|不確定|看不出|沒有")
INSERTED = re.compile(r"^\d+\.\d{2}s，.+? 與 .+? 相距 \d+\.\d{2} ft。$")
SENTENCES = re.compile(r"[^。！？；\n]+[。！？；\n]*")
CLAUSES = re.compile(r"[，,；;:：]")
TIME = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:s|sec|秒)(?![A-Za-z])", re.I)


class Track:
    """Positions by frame from the packet's trajectory (actual source frames only)."""

    def __init__(self, packet):
        order = packet["player_order"]
        self.frames = sorted(packet["trajectory"], key=lambda row: row["frame_index"])
        self.pos = {row["frame_index"]: {pid: tuple(xy) for pid, xy in zip(order, row["xy"]) if xy is not None}
                    for row in self.frames}
        self.t = {row["frame_index"]: row["t_ms"] / 1000 for row in self.frames}
        for snap in packet["snapshots"]:
            self.pos.setdefault(snap["frame_index"], {p["player_id"]: (p["x"], p["y"]) for p in snap["players"]})
            self.t.setdefault(snap["frame_index"], snap["t_ms"] / 1000)
        self.order = sorted(self.t)

    def near_time(self, seconds, window):
        return [f for f in self.order if abs(self.t[f] - seconds) <= window + 1e-9]

    def frame_at(self, seconds):
        best = min(self.order, key=lambda f: abs(self.t[f] - seconds))
        return best if abs(self.t[best] - seconds) <= TIME_TOLERANCE_S else None

    def distance(self, frame, a, b):
        pa, pb = self.pos[frame].get(a), self.pos[frame].get(b)
        return None if pa is None or pb is None else math.hypot(pa[0] - pb[0], pa[1] - pb[1])


def player_names(packet):
    """Name variants as the prompt and saved reviews spell them, plus P-labels by role order."""
    surnames = Counter(p.get("last_name") for p in packet["players"])
    variants = []
    for p in packet["players"]:
        full = " ".join(filter(None, (p.get("first_name"), p.get("last_name"))))
        variants.append((full, p["player_id"]))
        if p.get("last_name") and surnames[p["last_name"]] == 1:
            variants.append((p["last_name"], p["player_id"]))
    labels = {f"P{i}": role["player_id"] for i, role in enumerate(packet["roles"].values(), 1)}
    return sorted(variants, key=lambda v: len(v[0]), reverse=True), labels


def mentions(text, packet):
    """Ordered (position, player_id); a P-label right before the same player's name counts once."""
    variants, labels = player_names(packet)
    found, masked = [], text
    for name, pid in variants:
        for m in re.finditer(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", masked, re.I):
            found.append((m.start(), pid))
        masked = re.sub(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", lambda m: " " * len(m[0]), masked, flags=re.I)
    for m in re.finditer(r"(?<![A-Za-z0-9])P([1-5])(?!\d)", masked):
        pid = labels.get(f"P{m[1]}")
        if pid and not any(pos > m.start() and pos - m.end() <= 3 and other == pid for pos, other in found):
            found.append((m.start(), pid))
    return sorted(found)


def resolve_ids(ids, packet):
    """Frames referenced by evidence IDs in either the local (f00420, m01) or saved (…-f00420, …-m-key) form."""
    measurements = list(packet["measurements"].values())
    by_key = {m["key"]: m for m in measurements}
    frames = []
    for ref in ids:
        if m := re.search(r"(?:^|-)f(\d{5})$", ref):
            frames.append(int(m[1]))
        elif m := re.fullmatch(r"m(\d{2})", ref):
            i = int(m[1]) - 1
            if 0 <= i < len(measurements):
                frames.append(measurements[i]["end_frame_index"])
        elif m := re.search(r"-m-(\w+)$", ref):
            if m[1] in by_key:
                frames.append(by_key[m[1]]["end_frame_index"])
    return frames


def _pair(sentence, keyword_at, packet):
    """Two players for a relational keyword: the clause's names, else the nearest earlier name."""
    starts = [0] + [m.end() for m in CLAUSES.finditer(sentence)]
    begin = max(s for s in starts if s <= keyword_at)
    end = next((m.start() for m in CLAUSES.finditer(sentence) if m.start() > keyword_at), len(sentence))
    all_mentions = mentions(sentence, packet)
    clause = list(dict.fromkeys(pid for pos, pid in all_mentions if begin <= pos < end))
    if len(clause) == 2:
        return clause
    if len(clause) == 1:
        earlier = [pid for pos, pid in all_mentions if pos < begin and pid != clause[0]]
        return [earlier[-1], clause[0]] if earlier else None
    if not clause:
        people = list(dict.fromkeys(pid for _, pid in all_mentions))
        return people if len(people) == 2 else None
    return None


def _clause_at(sentence, at):
    starts = [0] + [m.end() for m in CLAUSES.finditer(sentence)]
    begin = max(s for s in starts if s <= at)
    end = next((m.start() for m in CLAUSES.finditer(sentence) if m.start() > at), len(sentence))
    return begin, end


def _single(sentence, keyword_at, packet):
    """The mover: the clause's first-named player (its subject), else the last one named before it."""
    begin, end = _clause_at(sentence, keyword_at)
    found = mentions(sentence, packet)
    clause = [(pos, pid) for pos, pid in found if begin <= pos < end]
    earlier = [(pos, pid) for pos, pid in found if pos < begin]
    subject = clause[0] if clause else earlier[-1] if earlier else None
    # A role noun between the named player and the verb may be the real mover.
    if subject is None or GENERIC_ACTOR.search(sentence[max(begin, subject[0]):keyword_at]):
        return None
    return subject[1]


def anchors(sentence, ids, packet, track):
    frames = [f for f in resolve_ids(ids, packet) if f in track.t]
    for m in TIME.finditer(sentence):
        f = track.frame_at(float(m[1]))
        if f is not None:
            frames.append(f)
    if frames:
        return sorted(set(frames)), "cited"
    return sorted({s["frame_index"] for s in packet["stages"] if s["frame_index"] in track.t}), "stage_frames"


def _closest(track, frames, pair):
    window = sorted({f for a in frames for f in track.near_time(track.t[a], WINDOW_S)})
    gaps = [d for f in window if (d := track.distance(f, *pair)) is not None]
    return min(gaps) if gaps else None


def _growth(track, frames, pair):
    first, last = track.distance(frames[0], *pair), track.distance(frames[-1], *pair)
    return None if first is None or last is None else last - first


def _reach(track, frames, player):
    if len(frames) >= 2:
        lo, hi = track.t[frames[0]], track.t[frames[-1]]
    else:
        lo, hi = track.t[frames[0]] - MOVE_WINDOW_S, track.t[frames[0]] + MOVE_WINDOW_S
    span = [f for f in track.order if lo - 1e-9 <= track.t[f] <= hi + 1e-9 and player in track.pos[f]]
    if len(span) < 2:
        return None
    start = track.pos[span[0]][player]
    return max(math.hypot(track.pos[f][player][0] - start[0], track.pos[f][player][1] - start[1]) for f in span)


def baseline_rate(kind, frames, packet, track):
    """Share of all players (move) or player pairs (near, separate) meeting the support rule at the same frames.

    A claim type is informative only when the model's support rate clearly exceeds this.
    """
    people = packet["player_order"]
    if kind == "move":
        values = [_reach(track, frames, p) for p in people]
        hits = [v >= MOVE_FT for v in values if v is not None]
    else:
        pairs = [(a, b) for i, a in enumerate(people) for b in people[i + 1:]]
        if kind == "near":
            values = [_closest(track, frames, pair) for pair in pairs]
            hits = [v <= NEAR_FT for v in values if v is not None]
        elif kind == "far":
            values = [_closest(track, frames, pair) for pair in pairs]
            hits = [v > NEAR_FT for v in values if v is not None]
        else:
            if len(frames) < 2:
                return None
            values = [_growth(track, frames, pair) for pair in pairs]
            hits = [v >= SEPARATION_FT for v in values if v is not None]
    return round(sum(hits) / len(hits), 3) if hits else None


def check_sentence(sentence, ids, packet, track, section=""):
    """Return claim records for one sentence (possibly several claim types).

    A sentence that names no player, or opens with a condition (若/如果), makes no
    checkable claim. Closeness to
    the ball is left to check_narrative. Suggestions and limitations are conditional
    by design, so they are not scanned for unobservable assertions.
    """
    claims = []
    if not mentions(sentence, packet) or CONDITIONAL.match(sentence):
        return claims
    frames, scope = anchors(sentence, ids, packet, track)
    base = {"frames": frames, "frame_scope": scope}

    relation = BALL_RELATION.sub(lambda b: " " * len(b[0]), sentence)
    if (m := NEGATED_PROXIMITY.search(relation)) or (m := PROXIMITY.search(relation)):
        negated = bool(NEGATED_PROXIMITY.search(relation))
        pair = _pair(sentence, m.start(), packet)
        row = {"type": "far" if negated else "near", **base, "players": pair}
        if not pair:
            row["verdict"] = "unparsed"
        else:
            low = _closest(track, frames, pair)
            if low is None:
                row["verdict"] = "unparsed"
            else:
                row["min_distance_ft"] = round(low, 2)
                if negated:
                    row["verdict"] = "supported" if low > NEAR_FT else "contradicted" if low <= NEAR_FT / 2 else "borderline"
                else:
                    row["verdict"] = "supported" if low <= NEAR_FT else "contradicted" if low > FAR_FT else "borderline"
        claims.append(row)

    if m := SEPARATION.search(sentence):
        pair = _pair(sentence, m.start(), packet)
        row = {"type": "separate", **base, "players": pair}
        if not pair or len(frames) < 2:
            row["verdict"] = "unparsed"
        else:
            growth = _growth(track, frames, pair)
            if growth is None:
                row["verdict"] = "unparsed"
            else:
                row["distance_change_ft"] = round(growth, 2)
                row["verdict"] = "supported" if growth >= SEPARATION_FT else "contradicted" if growth <= 0 else "borderline"
        claims.append(row)

    if (m := MOVEMENT.search(sentence)) and not claims:
        player = _single(sentence, m.start(), packet)
        row = {"type": "move", **base, "players": [player] if player else None}
        if not player:
            row["verdict"] = "unparsed"
        else:
            reach = _reach(track, frames, player)
            if reach is None:
                row["verdict"] = "unparsed"
            else:
                row["max_displacement_ft"] = round(reach, 2)
                row["verdict"] = "supported" if reach >= MOVE_FT else "contradicted" if reach < STILL_FT else "borderline"
        claims.append(row)

    for row in claims:
        if row["verdict"] != "unparsed":
            row["baseline_rate"] = baseline_rate(row["type"], frames, packet, track)

    if not section.startswith(NO_ASSERTION_SECTIONS) and UNOBSERVABLE.search(sentence) and not HEDGE.search(sentence):
        claims.append({"type": "unobservable_assertion", **base, "players": None, "verdict": "overclaim"})
    return claims


def review_items(review):
    """(section, text, evidence_ids) for every model-written field of a review."""
    yield "summary", review.get("summary", ""), []
    for section in ("observations", "interpretations", "defensive_response", "conditional_suggestions"):
        for item in review.get(section, []):
            yield section, item["text"], item.get("evidence_ids", [])
            if item.get("condition"):
                yield f"{section}.condition", item["condition"], item.get("evidence_ids", [])
    for text in review.get("limitations", []):
        yield "limitations", text, []


def check_review(review, packet):
    """Per-sentence rows. Program-inserted distance sentences are tagged and not evaluated."""
    track = Track(packet)
    rows = []
    for section, text, ids in review_items(review):
        for raw in SENTENCES.findall(text):
            sentence = raw.strip()
            if not sentence:
                continue
            if INSERTED.match(sentence):
                rows.append({"section": section, "sentence": sentence, "type": "program_inserted", "verdict": "skipped"})
                continue
            claims = check_sentence(sentence, ids, packet, track, section)
            if not claims:
                rows.append({"section": section, "sentence": sentence, "type": "unchecked", "verdict": "unchecked"})
            for claim in claims:
                rows.append({"section": section, "sentence": sentence, **claim})
    return rows
