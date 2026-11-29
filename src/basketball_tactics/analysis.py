"""S2 descriptive measurements for externally annotated action windows.

This module computes geometry, not tactic predictions, possession, defensive
assignments or coaching recommendations. Input clips remain byte-for-byte intact.
"""

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import tempfile

VERSION = "1.0.0"


def _point(frame, player_id):
    points = [p for p in frame["players"] if p["player_id"] == player_id]
    if len(points) > 1:
        raise ValueError("Duplicate player ID in a source frame")
    point = points[0] if points else None
    return point if point and all(isinstance(point[k], (int, float)) and math.isfinite(point[k])
                                 for k in ("x", "y")) else None


def _distance(a, b):
    return math.hypot(b["x"] - a["x"], b["y"] - a["y"])


def _stats(observations, key):
    present = [o for o in observations if o[key] is not None]
    if not present:
        return {"count": 0, "mean_ft": None, "min_ft": None, "max_ft": None, "min_frame_index": None}
    minimum = min(present, key=lambda o: o[key])
    return {"count": len(present), "mean_ft": sum(o[key] for o in present) / len(present),
            "min_ft": minimum[key], "max_ft": max(o[key] for o in present),
            "min_frame_index": minimum["frame_index"]}


def _runs(clip):
    runs, latest = [], {}
    previous = -1
    for sample in clip["research_annotations"]["samples"]:
        index = sample["frame_index"]
        if not isinstance(index, int) or index <= previous or not 0 <= index < len(clip["frames"]):
            raise ValueError("Unordered or invalid annotation frame")
        previous = index
        if sample["source_timestamp_ms"] != clip["frames"][index]["source_timestamp_ms"]:
            raise ValueError("Annotation source time does not match its frame")
        seen = set()
        for action in sample["player_actions"]:
            pid, label = action["player_id"], action["label"]
            if pid in seen or not isinstance(pid, str) or not isinstance(label, str) or not label:
                raise ValueError("Invalid or duplicate research action")
            seen.add(pid)
            key = pid, label
            run = latest.get(key)
            if run and run["end_frame_index"] == index - 1:
                run["end_frame_index"] = index
            else:
                run = {"player_id": pid, "label": label, "start_frame_index": index, "end_frame_index": index}
                runs.append(run)
                latest[key] = run
    return sorted(runs, key=lambda r: (r["start_frame_index"], r["player_id"], r["label"]))


def _measure(clip, run):
    frames = clip["frames"]
    pid, start, end = run["player_id"], run["start_frame_index"], run["end_frame_index"]
    observations, intervals, excluded = [], [], Counter()
    teams = {t["team_id"] for t in clip["teams"]}
    for index in range(start, end + 1):
        frame = frames[index]
        actor = _point(frame, pid)
        ball, teammate, opponent = frame["ball"], None, None
        teammates, opponents = [], []
        if actor:
            if actor["team_id"] not in teams:
                raise ValueError("Action player team is absent from team metadata")
            for point in frame["players"]:
                if point["player_id"] == pid or point["team_id"] not in teams:
                    continue
                if not all(isinstance(point[k], (int, float)) and math.isfinite(point[k]) for k in ("x", "y")):
                    continue
                (teammates if point["team_id"] == actor["team_id"] else opponents).append(point)
            teammate = min(teammates, key=lambda p: _distance(actor, p)) if teammates else None
            opponent = min(opponents, key=lambda p: _distance(actor, p)) if opponents else None
        valid_ball = ball and all(isinstance(ball.get(k), (int, float)) and math.isfinite(ball[k]) for k in ("x", "y"))
        observations.append({
            "frame_index": index, "t_ms": frame["t_ms"], "source_moment_index": frame["source_moment_index"],
            "source_timestamp_ms": frame["source_timestamp_ms"], "actor_observed": actor is not None,
            "ball_distance_ft": _distance(actor, ball) if actor and valid_ball else None,
            "nearest_teammate_id": teammate["player_id"] if teammate else None,
            "nearest_teammate_distance_ft": _distance(actor, teammate) if teammate else None,
            "nearest_opponent_id": opponent["player_id"] if opponent else None,
            "nearest_opponent_distance_ft": _distance(actor, opponent) if opponent else None,
            "observed_teammates": len(teammates), "observed_opponents": len(opponents),
        })
        if index == start:
            continue
        a, b = _point(frames[index - 1], pid), actor
        dt_ms = frame["source_timestamp_ms"] - frames[index - 1]["source_timestamp_ms"]
        reason = None
        if not a or not b:
            reason = "missing_actor"
        elif dt_ms <= 0 or frame["period"] != frames[index - 1]["period"] or dt_ms > clip["timeline"]["gap_threshold_ms"]:
            reason = "time_discontinuity"
        elif a["team_id"] != b["team_id"]:
            reason = "team_change"
        elif b.get("break_before") is not False:
            reason = "trajectory_break"
        if reason:
            excluded[reason] += 1
            continue
        distance = _distance(a, b)
        intervals.append({"start_frame_index": index - 1, "end_frame_index": index,
                          "dt_ms": dt_ms, "distance_ft": distance, "speed_ft_s": distance * 1000 / dt_ms,
                          "heading_deg": math.degrees(math.atan2(b["y"] - a["y"], b["x"] - a["x"])) if distance > 0 else None})
    path = sum(i["distance_ft"] for i in intervals)
    valid_time = sum(i["dt_ms"] for i in intervals)
    elapsed = frames[end]["source_timestamp_ms"] - frames[start]["source_timestamp_ms"]
    turning = []
    for a, b in zip(intervals, intervals[1:]):
        if a["end_frame_index"] == b["start_frame_index"] and a["heading_deg"] is not None and b["heading_deg"] is not None:
            turning.append({"frame_index": b["start_frame_index"],
                            "signed_change_deg": (b["heading_deg"] - a["heading_deg"] + 180) % 360 - 180})
    peak = max(intervals, key=lambda i: i["speed_ft_s"]) if intervals else None
    metadata = next((p for p in clip["players"] if p["player_id"] == pid), None)
    if metadata is None:
        raise ValueError("Action player has no roster metadata")
    first, last = _point(frames[start], pid), _point(frames[end], pid)
    continuous = len(intervals) == end - start and first is not None and last is not None
    net = _distance(first, last) if continuous else None
    warnings = Counter(w["code"] for w in clip.get("quality", {}).get("warnings", [])
                       if isinstance(w.get("frame_index"), int) and start <= w["frame_index"] <= end)
    return {
        "evidence_id": f"{clip['clip_id']}-p{pid}-{start}-{end}",
        "player_id": pid, "player_name": " ".join(filter(None, [metadata.get("first_name"), metadata.get("last_name")])) or pid,
        "annotation": {"label": run["label"], "origin": "external_research", "is_model_prediction": False},
        "range": {"start_frame_index": start, "end_frame_index": end,
                  "start_t_ms": frames[start]["t_ms"], "end_t_ms": frames[end]["t_ms"],
                  "start_source_moment_index": frames[start]["source_moment_index"],
                  "end_source_moment_index": frames[end]["source_moment_index"]},
        "motion": {"duration_ms": elapsed, "observed_motion_time_ms": valid_time,
                   "observed_path_length_ft": path if intervals else None,
                   "mean_speed_ft_s": path * 1000 / valid_time if valid_time else None,
                   "peak_speed_ft_s": peak["speed_ft_s"] if peak else None,
                   "peak_speed_end_frame_index": peak["end_frame_index"] if peak else None,
                   "net_displacement_ft": net,
                   "net_heading_deg": math.degrees(math.atan2(last["y"] - first["y"], last["x"] - first["x"])) if net else None,
                   "total_abs_heading_change_deg": sum(abs(t["signed_change_deg"]) for t in turning) if turning else None,
                   "turn_pairs": len(turning)},
        "spatial": {"ball": _stats(observations, "ball_distance_ft"),
                    "nearest_teammate": _stats(observations, "nearest_teammate_distance_ft"),
                    "nearest_opponent": _stats(observations, "nearest_opponent_distance_ft")},
        "quality": {"frame_count": end - start + 1, "valid_intervals": len(intervals),
                    "excluded_intervals": dict(excluded), "motion_coverage_ratio": valid_time / elapsed if elapsed else None,
                    "missing_actor_frames": sum(not o["actor_observed"] for o in observations),
                    "missing_ball_distance_frames": sum(o["ball_distance_ft"] is None for o in observations),
                    "incomplete_opponent_frames": sum(o["observed_opponents"] != 5 for o in observations),
                    "incomplete_teammate_frames": sum(o["observed_teammates"] != 4 for o in observations),
                    "local_frame_warning_counts": dict(warnings)},
        "observations": observations, "motion_intervals": intervals, "turn_changes": turning,
    }


def analyze_clip(clip, input_clip_sha256):
    if clip.get("schema_version") != "0.2.0" or clip.get("coordinate_system", {}).get("unit") != "ft":
        raise ValueError("Analysis requires JSON 0.2.0 in source feet")
    research = clip.get("research_annotations")
    if not research or research.get("schema_version") != "1.0.0" or research["source"]["kind"] != "external_research_action_event":
        raise ValueError("Analysis requires aligned external research action labels")
    frames = clip["frames"]
    origin = frames[0]["source_timestamp_ms"]
    if any(f["frame_index"] != i or f["t_ms"] != f["source_timestamp_ms"] - origin for i, f in enumerate(frames)):
        raise ValueError("Frame index or timestamp basis mismatch")
    return {
        "schema_version": VERSION, "kind": "s2_descriptive_evidence", "clip_id": clip["clip_id"],
        "source": {"input_clip_sha256": input_clip_sha256,
                   "tracking_source_sha256": clip["provenance"]["source_file_sha256"],
                   "game_id": clip["game"]["game_id"], "source_event_id": clip["source_event"]["event_id"],
                   "research": research["source"], "annotation_alignment": research["alignment"]},
        "coordinate_system": clip["coordinate_system"],
        "methods": {
            "version": VERSION, "distance_unit": "ft", "speed_unit": "ft/s", "angle_unit": "degree",
            "motion": "Euclidean XY step length / actual source timestamp delta; no smoothing or interpolation",
            "mean_speed": "Sum of valid step lengths / sum of valid interval durations (time weighted)",
            "heading": "atan2(delta_y, delta_x) in source axes; zero-length steps have no heading",
            "turning": "Sum of absolute wrapped heading differences between adjacent valid nonzero steps",
            "spatial_means": "Unweighted mean over frames with an observed distance; counts are provided",
            "nearest_opponent": "Nearest observed player with a different known team ID; not a defensive assignment",
            "continuity": "Exclude missing/invalid actor, trajectory breaks, team changes, cross-period and oversized/nonpositive time gaps",
        },
        "limitations": [
            "Research labels select action windows; no tactic classifier has been run.",
            "Attack basket, offensive intent and defensive assignments are not inferred.",
            "Raw unsmoothed coordinates can contain tracking noise; speeds and turning are descriptive measurements.",
            "Nearest observed distances can overestimate true nearest distance when players are missing.",
            "Ball distance is XY only; missing ball observations are excluded, never imputed.",
            "Measurements do not establish action quality, causal benefit or an optimal alternative.",
        ],
        "actions": [_measure(clip, run) for run in _runs(clip)],
    }


def export_analysis_collection(data_dir, output_dir):
    source, target = Path(data_dir).resolve(), Path(output_dir).resolve()
    if target.exists():
        raise FileExistsError(f"Output already exists: {target}")
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    target.parent.mkdir(parents=True, exist_ok=True)
    receipts = []
    with tempfile.TemporaryDirectory(prefix=".s2-evidence-", dir=target.parent) as temporary:
        staging = Path(temporary) / "payload"
        (staging / "clips").mkdir(parents=True)
        (staging / "analysis").mkdir()
        entries, ids = [], set()
        for entry in manifest["clips"]:
            cid = entry["clip_id"]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", cid) or cid in ids or entry["path"] != f"clips/{cid}.json":
                raise ValueError("Unsafe or duplicate clip entry")
            ids.add(cid)
            path = (source / entry["path"]).resolve(strict=True)
            if not path.is_relative_to(source):
                raise ValueError("Input clip resolves outside the collection")
            data = path.read_bytes()
            clip = json.loads(data)
            if clip["clip_id"] != cid:
                raise ValueError("Clip ID differs from manifest")
            new_entry = {k: v for k, v in entry.items() if k != "analysis_path"}
            if clip.get("research_annotations"):
                analysis = analyze_clip(clip, hashlib.sha256(data).hexdigest())
                relative = f"analysis/{cid}.json"
                with (staging / relative).open("x", encoding="utf-8", newline="\n") as stream:
                    json.dump(analysis, stream, ensure_ascii=False, allow_nan=False, indent=2)
                    stream.write("\n")
                new_entry["analysis_path"] = relative
                receipts.append({"clip_id": cid, "actions": len(analysis["actions"]), "analysis_path": relative})
            with path.open("rb") as src, (staging / entry["path"]).open("xb") as dst:
                shutil.copyfileobj(src, dst)
            entries.append(new_entry)
        manifest["clips"] = entries
        receipt = {"kind": "s2_descriptive_evidence_collection", "schema_version": VERSION,
                   "clip_count": len(entries), "analyzed_clip_count": len(receipts),
                   "action_count": sum(r["actions"] for r in receipts), "analyses": receipts}
        for name, value in (("manifest.json", manifest), ("collection-info.json", receipt)):
            with (staging / name).open("x", encoding="utf-8", newline="\n") as stream:
                json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)
                stream.write("\n")
        if target.exists():
            raise FileExistsError(f"Output appeared during export: {target}")
        staging.rename(target)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(export_analysis_collection(args.data_dir, args.output_dir), indent=2))


if __name__ == "__main__":
    main()
