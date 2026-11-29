"""Compact tactical evidence and validated saved conversation reviews; no model transport."""

from bisect import bisect_left
import hashlib
import json
from pathlib import Path
import re

SECTIONS = ("observations", "interpretations", "defensive_response", "conditional_suggestions")


def encode(data):
    return (json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode("utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _distance(a, b):
    return ((a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2) ** 0.5


def build_packet(clip, candidate):
    frames, c = clip["frames"], candidate
    cid, anchor, span = c["candidate_id"], c["anchor"], c["range"]
    start, end = span["start_frame_index"], span["end_frame_index"]
    times = [f["t_ms"] for f in frames]
    key_indices = sorted({start, end, anchor["frame_index"], c["metrics"]["screener_handler_defender_min_frame"],
                          *[min(end, max(start, bisect_left(times, anchor["t_ms"] + delta))) for delta in (-600, -200, 200, 600, 1200)]})
    fid = lambda index: f"{cid}-f{index:05d}"
    roles = c["roles"]
    snapshots = [{"evidence_id": fid(i), "frame_index": i, "t_ms": frames[i]["t_ms"],
                  "source_timestamp_ms": frames[i]["source_timestamp_ms"], "period": frames[i]["period"],
                  "game_clock_s": frames[i]["game_clock_s"],
                  "players": [{k: p[k] for k in ("player_id", "team_id", "x", "y")} for p in frames[i]["players"]],
                  "ball": {k: frames[i]["ball"][k] for k in ("x", "y")}} for i in key_indices]
    path_indices = sorted(set(range(start, end + 1, 2)) | set(key_indices))
    paths = []
    for i in path_indices:
        f = frames[i]
        points = {p["player_id"]: p for p in f["players"]}
        paths.append({"evidence_id": fid(i), "frame_index": i, "t_ms": f["t_ms"],
                      "role_xy": {key: [points[r["player_id"]]["x"], points[r["player_id"]]["y"]] for key, r in roles.items()},
                      "ball_xy": [f["ball"]["x"], f["ball"]["y"]]})
    measurements = {}
    metric_specs = {
        "handler_screener_min_ft": ("發起者與掩護候選最近距離", "ft", min(c["evidence_frames"], key=lambda e: e["handler_screener_ft"])["frame_index"]),
        "screener_handler_defender_min_ft": ("掩護候選與原持球防守配對最近距離", "ft", c["metrics"]["screener_handler_defender_min_frame"]),
        "handler_displacement_ft": ("發起者視窗淨位移", "ft", end),
        "screener_after_displacement_ft": ("掩護候選交會後淨位移", "ft", end),
        "two_defenders_close_duration_ms": ("雙防守配對連續靠近的最長時間", "ms", anchor["frame_index"]),
        "holder_vote_share": ("前時窗持球距離投票占比（非信心）", "ratio", anchor["frame_index"]),
    }
    for key, (label, unit, index) in metric_specs.items():
        measurements[key] = {"evidence_id": f"{cid}-m-{key}", "label": label, "value": c["metrics"][key],
                             "unit": unit, "frame_index": index, "basis": "candidate_metric", "source_key": key}
    actor_ids = {v["player_id"] for v in roles.values()}
    other_players = []
    points_by_frame = {i: {p["player_id"]: p for p in frames[i]["players"]} for i in (start, anchor["frame_index"], end)}
    handler_team = points_by_frame[start][roles["handler"]["player_id"]]["team_id"]
    names = {p["player_id"]: " ".join(filter(None, (p.get("first_name"), p.get("last_name")))) or p["player_id"] for p in clip["players"]}
    for pid, point in points_by_frame[start].items():
        if pid in actor_ids:
            continue
        row = {"player_id": pid, "player_name": names[pid], "same_team_as_initiator": point["team_id"] == handler_team,
               "start_xy": [point["x"], point["y"]],
               "anchor_xy": [points_by_frame[anchor["frame_index"]][pid]["x"], points_by_frame[anchor["frame_index"]][pid]["y"]],
               "end_xy": [points_by_frame[end][pid]["x"], points_by_frame[end][pid]["y"]]}
        endpoint = points_by_frame[end][pid]
        opponents = [p for p in frames[end]["players"] if p["team_id"] != endpoint["team_id"]]
        nearest = min(opponents, key=lambda p: _distance(endpoint, p))
        key = f"other_{pid}_nearest_opponent_end_ft"
        measurements[key] = {"evidence_id": f"{cid}-m-{key}", "label": f"{names[pid]} 視窗末距最近異隊球員",
            "value": _distance(endpoint, nearest), "unit": "ft", "frame_index": end,
            "player_id": pid, "nearest_opponent_id": nearest["player_id"], "basis": "nearest_opponent_at_frame"}
        row["endpoint_measurement_key"] = key
        other_players.append(row)
    packet = {"candidate_id": cid, "clip_id": clip["clip_id"], "game": clip["game"], "source_event": clip["source_event"],
              "unit": "ft", "roles": roles, "range": span, "anchor": anchor, "phases": c["phases"],
              "measurements": measurements, "defense": c["defense"], "snapshots": snapshots,
              "four_role_trajectory": paths, "other_players": other_players,
              "scope": "Keyframes include all ten players; the four-role path samples every second source frame and includes all keyframes, without interpolation. Short candidate window, not a possession.",
              "unknowns": ["Attack basket and exact possession/catch moments are not confirmed.",
                           "All four tactical roles and defensive pairings are inferred.",
                           "Contact, legality, intent, scoring value and optimal decisions are not observed."]}
    packet["fingerprint"] = digest(encode(packet))
    return packet


def packet_container(clip, tactics, clip_sha, tactics_sha, knowledge, knowledge_sha):
    if (tactics["clip_id"] != clip["clip_id"] or tactics["source"]["input_clip_sha256"] != clip_sha
            or tactics["source"]["tracking_source_sha256"] != clip["provenance"]["source_file_sha256"]):
        raise ValueError("Tactics and tracking source are inconsistent")
    return {"schema_version": "1.0.0", "kind": "tactical_evidence_packets", "clip_id": clip["clip_id"],
            "source": {"input_clip_sha256": clip_sha, "input_tactics_sha256": tactics_sha, "knowledge_sha256": knowledge_sha},
            "knowledge": knowledge, "packets": [build_packet(clip, c) for c in tactics["candidates"]]}


def validate_review(review, packet):
    expected = {"candidate_id", "assessment", "summary", *SECTIONS, "limitations"}
    if not isinstance(review, dict) or set(review) != expected or review["candidate_id"] != packet["candidate_id"]:
        raise ValueError("Review identity or schema differs from the packet")
    if review["assessment"] not in {"supported_candidate", "insufficient_evidence", "unsupported_candidate"}:
        raise ValueError("Unsupported assessment")
    def text(value):
        # Quantitative statements are rendered from source-checked measurement keys.
        return isinstance(value, str) and 0 < len(value.strip()) <= 1800 and re.search(r"[0-9]", value) is None
    if not text(review["summary"]):
        raise ValueError("Summary must be text; numerical claims must use measurement keys")
    refs = {s["evidence_id"] for s in packet["snapshots"]} | {p["evidence_id"] for p in packet["four_role_trajectory"]} | {m["evidence_id"] for m in packet["measurements"].values()}
    for section in SECTIONS:
        values = review[section]
        if not isinstance(values, list) or not 1 <= len(values) <= 6:
            raise ValueError("Each review section must contain one to six items")
        for item in values:
            fields = {"text", "evidence_ids", "measurement_keys"} | ({"condition"} if section == "conditional_suggestions" else set())
            if not isinstance(item, dict) or set(item) != fields or not text(item["text"]):
                raise ValueError("Invalid review item or unbound numerical statement")
            if not isinstance(item["evidence_ids"], list) or not item["evidence_ids"] or any(r not in refs for r in item["evidence_ids"]):
                raise ValueError("Unknown or empty evidence reference")
            keys = item["measurement_keys"]
            if not isinstance(keys, list) or any(k not in packet["measurements"] for k in keys):
                raise ValueError("Unknown measurement key")
            if any(packet["measurements"][k]["evidence_id"] not in item["evidence_ids"] for k in keys):
                raise ValueError("Measurement and citation differ")
            if "condition" in fields and not text(item["condition"]):
                raise ValueError("Suggestion requires an explicit textual condition")
    if not isinstance(review["limitations"], list) or not review["limitations"] or not all(text(t) for t in review["limitations"]):
        raise ValueError("Review must preserve limitations")
    return review


def read_bound(base, relative, folder, clip_id):
    if relative != f"{folder}/{clip_id}.json":
        raise ValueError("Unsafe collection resource path")
    path = (base / relative).resolve(strict=True)
    if not path.is_relative_to(base) or path.stat().st_size > 10 * 1024 * 1024:
        raise ValueError("Resource is outside the collection or exceeds the size limit")
    return path.read_bytes()
