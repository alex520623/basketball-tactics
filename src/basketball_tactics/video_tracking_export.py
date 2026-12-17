"""Adapt the project's verified nbacv export_tracking_json_v2.py (Phase I0).

Input is the legacy tracker output, not SportVU. Preserve the earlier strict
policy: only status-0 projected player points with calibration, no imputed
points, no ball localization from unprojected pixel positions.
"""
from __future__ import annotations

from collections import Counter
import json
import math
from pathlib import Path


RAW_FILENAMES = ("analysis.json", "detections.json", "calib.json", "ball.json")
COURT_LENGTH_CM = 2865
COURT_WIDTH_CM = 1524


def read_json(path):
    return Path(path).read_text(encoding="utf-8-sig")


def load_json(path):
    return json.loads(read_json(path))


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation: never replace a prior result.
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _int(value):
    return type(value) is int


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _frame(value):
    # The previous exporter accepted JSON numeric strings in detection records.
    if isinstance(value, str) and value.isascii() and value.isdigit():
        value = int(value)
    _require(_int(value), "invalid source frame index")
    return value


def parse_probe_frames(document):
    """Decode FFprobe's presentation timestamps and normalize to first frame."""
    records = document.get("frames") if isinstance(document, dict) else None
    _require(isinstance(records, list) and bool(records), "FFprobe decoded no frames")
    times = []
    for i, row in enumerate(records):
        try:
            time = float(row["best_effort_timestamp_time"])
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"FFprobe missing/invalid timestamp at frame {i}") from exc
        _require(math.isfinite(time), f"nonfinite FFprobe timestamp at frame {i}")
        times.append(time)
    start = times[0]
    timestamps = [round((t - start) * 1000) for t in times]
    _require(all(b > a for a, b in zip(timestamps, timestamps[1:])),
             "non-increasing millisecond timestamps")
    return timestamps, start


def find_raw_dir(root):
    """Accept one complete legacy output directory, possibly nested under --out."""
    root = Path(root)
    _require(root.is_dir() and not root.is_symlink(), "nbacv output directory not found")
    candidates = []
    resolved = root.resolve()
    for analysis in root.rglob("analysis.json"):
        folder = analysis.parent
        if all((folder / name).is_file() for name in RAW_FILENAMES):
            files = [folder / name for name in RAW_FILENAMES]
            _require(all(not f.is_symlink() and f.resolve().is_relative_to(resolved) for f in files),
                     "raw tracker file outside the designated output root")
            candidates.append(folder)
    _require(len(candidates) == 1, f"expected exactly one complete nbacv output, found {len(candidates)}")
    return candidates[0]


def convert_coordinates(x_cm, y_cm):
    if not (_number(x_cm) and _number(y_cm)):
        return None
    if not (0 <= x_cm <= COURT_LENGTH_CM and 0 <= y_cm <= COURT_WIDTH_CM):
        return None
    return round(x_cm / COURT_LENGTH_CM * 94, 3), round(y_cm / COURT_WIDTH_CM * 50, 3)


def tracking_from_raw(raw_dir, timestamps, *, clip_id, source_video, team0_id):
    """Return the original tracking JSON shape plus upstream quality report."""
    _require(team0_id in ("A", "B"), "explicit team_0 mapping must be A or B")
    role_map = {"team_0": team0_id, "team_1": "B" if team0_id == "A" else "A"}
    raw_dir = Path(raw_dir)
    analysis, detections, calibration, ball_data = [
        load_json(raw_dir / filename) for filename in RAW_FILENAMES
    ]
    _require(isinstance(analysis, dict) and isinstance(analysis.get("tracks"), list),
             "analysis.json does not contain tracks")
    _require(isinstance(detections, list) and isinstance(calibration, dict) and isinstance(ball_data, list),
             "unexpected detections/calibration/ball JSON format")
    _require(isinstance(timestamps, list) and bool(timestamps) and timestamps[0] == 0
             and all(_int(t) for t in timestamps)
             and all(b > a for a, b in zip(timestamps, timestamps[1:])),
             "invalid normalized frame timestamps")
    count = len(timestamps)
    _require(all(isinstance(d, dict) and "frame" in d for d in detections),
             "invalid detection frame records")
    _require([_frame(d["frame"]) for d in detections] == list(range(count)),
             "detection indices do not match FFprobe decoded frames")
    for key in calibration:
        _require(isinstance(calibration[key], dict), "invalid calibration frame record")

    frames = [{"frame_index": i, "t_ms": timestamp, "players": [], "ball": None}
              for i, timestamp in enumerate(timestamps)]
    teams, qa, mapping = Counter(), Counter(), []
    track_ids = set()
    for track in analysis["tracks"]:
        _require(isinstance(track, dict) and _int(track.get("track_id")) and
                 _int(track.get("first_frame")), "invalid track identity or first_frame")
        _require(track["track_id"] not in track_ids, "duplicate source track_id")
        track_ids.add(track["track_id"])
    tracks = sorted(analysis["tracks"], key=lambda t: (t["first_frame"], t["track_id"]))

    for track in tracks:
        role = track.get("role")
        if role not in role_map:
            qa["excluded_non_player_tracks"] += 1
            continue
        tid = role_map[role]
        rows = track.get("court_trajectory_smoothed_cm")
        _require(isinstance(rows, list), "missing court_trajectory_smoothed_cm")
        _require(all(isinstance(r, list) and len(r) == 5 and _int(r[0]) for r in rows),
                 "invalid court trajectory row")
        valid = []
        for frame, x_cm, y_cm, status, segment in sorted(rows, key=lambda r: r[0]):
            qa["input_player_positions"] += 1
            if status != 0 or isinstance(status, bool):
                qa["excluded_imputed"] += 1
                continue
            if not 0 <= frame < count:
                qa["excluded_invalid_frame"] += 1
                continue
            if not calibration.get(str(frame), {}).get("H"):
                qa["excluded_no_calibration"] += 1
                continue
            xy = convert_coordinates(x_cm, y_cm)
            if xy is None:
                qa["excluded_invalid_coordinates"] += 1
                continue
            valid.append((frame, xy, segment))
        if not valid:
            continue
        teams[tid] += 1
        pid = f"{tid}{teams[tid]:02d}"
        confidence = track.get("role_confidence")
        mapping.append({"source_track_id": track["track_id"], "player_id": pid, "team_id": tid,
                        "role_confidence": confidence if _number(confidence) else None})
        prev_frame, prev_segment = None, None
        for frame, xy, segment in valid:
            _require(prev_frame != frame, f"duplicate exported frame for {pid}")
            broken = prev_frame is None or frame != prev_frame + 1 or segment != prev_segment
            frames[frame]["players"].append({"player_id": pid, "team_id": tid,
                                              "x": xy[0], "y": xy[1], "break_before": broken})
            qa["exported_player_positions"] += 1
            qa["player_breaks"] += int(broken)
            prev_frame, prev_segment = frame, segment

    for frame in frames:
        frame["players"].sort(key=lambda p: p["player_id"])
    _require(qa["exported_player_positions"] > 0,
             "no calibrated player observations; do not create a successful empty replay")

    ball_status = Counter()
    for row in ball_data:
        _require(isinstance(row, dict) and "frame" in row and isinstance(row.get("status"), str),
                 "invalid ball status record")
        if 0 <= _frame(row["frame"]) < count:
            ball_status[row["status"]] += 1
    roles_by_team = {team: role for role, team in role_map.items()}
    output = {
        "clip_id": clip_id, "source_video": source_video, "video_start_ms": 0,
        "coordinate_system": {"unit": "ft", "court_length": 94, "court_width": 50,
                              "origin": "top_left", "x_direction": "right", "y_direction": "down"},
        # Tracker labels are anonymous clusters, not reliably white/black or home/away.
        "teams": [{"team_id": tid, "name": f"隊伍 {tid} ({roles_by_team[tid]})"} for tid in ("A", "B")],
        "frames": frames,
    }
    reported = analysis.get("frames_processed")
    _require(_int(reported) and reported > 0, "analysis.frames_processed missing or invalid")
    warnings = [
        "Track IDs may not represent unique people.",
        "Team roles are anonymous clusters; mapping is configured, not an athlete/team identity claim.",
        "Imputed player positions are excluded.",
        "Ball image coordinates are not court coordinates; ball remains null.",
        "Frame alignment checks indices; they do not prove calibrated positions are accurate.",
    ]
    if reported != count:
        warnings.append("Tracker reported frame count differs from decoded count; detection indices match decoded frames.")
    if len(teams) < 2:
        warnings.append("Only one team has calibrated player observations.")
    report = {
        "clip_id": clip_id, "decoded_frames": count, "reported_frames": reported,
        "calibration_frames": len(calibration), "first_timestamp_ms": timestamps[0],
        "last_timestamp_ms": timestamps[-1],
        "team_track_counts": {tid: teams[tid] for tid in ("A", "B")},
        "role_mapping": role_map,
        "player_count_distribution": dict(Counter(len(f["players"]) for f in frames)),
        "player_id_mapping": mapping, "player_statistics": dict(qa),
        "source_ball_status": dict(ball_status), "exported_ball_frames": 0,
        "null_ball_frames": count, "ball_policy": "strict_null_unreliable_court_xy",
        "warnings": warnings,
    }
    return output, report
