"""Convert a single continuous video-tracking JSON into a replay-only S1 export.

This adapter does not detect players, infer missing coordinates, identify athletes,
or generate S2/S3 evidence. Video provenance is explicitly distinct from SportVU.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil

from basketball_tactics.shorts_source import validate_source_descriptor, raw_clip_id, is_segment


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _integer(value):
    return type(value) is int and 0 <= value <= 2**53 - 1


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _point(value, context, *, ball=False):
    _require(isinstance(value, dict), f"{context}: expected object")
    for key in ("x", "y"):
        _require(_number(value.get(key)), f"{context}: invalid {key}")
        # Existing S1 uses 1000 ft as an extreme-coordinate guard. Fail rather
        # than silently change the old export's points.
        _require(abs(value[key]) <= 1000, f"{context}: extreme {key}")
    _require(type(value.get("break_before")) is bool, f"{context}: missing/invalid break_before")
    point = {"x": value["x"], "y": value["y"], "break_before": value["break_before"]}
    if ball:
        z = value.get("z")
        _require(z is None or _number(z), f"{context}: invalid z")
        point["z"] = z
    else:
        point["position_z_raw"] = None
    return point


def make_export(data, *, source_name, source_sha256, is_synthetic=False,
                nominal_interval_ms=40, gap_threshold_ms=120, video_sha256=None, video_source=None):
    """Return (manifest, clip) without file I/O. Strictly reject ambiguous inputs."""
    _require(isinstance(data, dict), "tracking JSON must be an object")
    _require(type(is_synthetic) is bool, "is_synthetic must be boolean")
    _require(_integer(nominal_interval_ms) and nominal_interval_ms > 0 and
             _integer(gap_threshold_ms) and gap_threshold_ms >= nominal_interval_ms,
             "invalid nominal interval / gap threshold")
    _require(_text(source_name) and isinstance(source_sha256, str) and
             re.fullmatch(r"[0-9a-f]{64}", source_sha256), "invalid source provenance")
    _require(video_sha256 is None or (isinstance(video_sha256, str) and
             re.fullmatch(r"[0-9a-f]{64}", video_sha256)), "invalid video SHA-256")
    if video_source is not None:
        video_source = validate_source_descriptor(video_source)
        _require(video_sha256 is not None, "Shorts provenance requires the actual video hash")
    raw_id = data.get("clip_id")
    _require(isinstance(raw_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", raw_id),
             "invalid source clip_id")
    if video_source is not None:
        _require(raw_id == raw_clip_id(video_source), "Shorts clip ID/source mismatch")
    clip_id = "video-" + raw_id
    video = data.get("source_video")
    _require(_text(video) and "://" not in video, "source_video must be a local filename")
    video = video.replace("\\", "/").rsplit("/", 1)[-1]
    _require(video not in ("", ".", ".."), "invalid source_video basename")
    start = data.get("video_start_ms")
    _require(_integer(start), "invalid video_start_ms")
    if is_segment(video_source):
        _require(video_source["start_ms"]-1 <= start < video_source["end_ms"], "segment time offset mismatch")
    coordinate = data.get("coordinate_system")
    expected = {"unit": "ft", "court_length": 94, "court_width": 50,
                "origin": "top_left", "x_direction": "right", "y_direction": "down"}
    _require(isinstance(coordinate, dict) and all(
        coordinate.get(key) == value for key, value in expected.items()),
        "expected 94x50 ft court, top_left origin, x right, y down; no implicit transform")

    source_teams = data.get("teams")
    _require(isinstance(source_teams, list) and len(source_teams) == 2,
             "expected two source teams")
    teams = {}
    for item in source_teams:
        _require(isinstance(item, dict) and _text(item.get("team_id")) and
                 _text(item.get("name")), "invalid team metadata")
        tid = item["team_id"]
        _require(tid not in teams, "duplicate team ID")
        teams[tid] = {"team_id": tid, "name": item["name"], "abbreviation": tid, "side": None}

    source_frames = data.get("frames")
    _require(isinstance(source_frames, list) and source_frames, "empty or invalid frames")
    frames, roster, tracks = [], {}, {}
    warnings = [{"code": "VIDEO_ESTIMATE", "message": "電腦視覺估測座標與匿名追蹤 ID，尚非人工驗證的真實球員身分。"}]
    player_rows = missing_ball = incomplete = outside = extra_breaks = 0
    source_break_count = 0
    previous_time = None

    def add_point(kind, eid, point, index):
        nonlocal extra_breaks, source_break_count, outside
        key = (kind, eid)
        segments = tracks.setdefault(key, [])
        source_break = point["break_before"]
        source_break_count += int(source_break)
        should_break = source_break or not segments or segments[-1]["end_frame_index"] != index - 1
        if should_break:
            segments.append({"start_frame_index": index, "end_frame_index": index})
        else:
            segments[-1]["end_frame_index"] = index
        point["break_before"] = should_break
        extra_breaks += int(should_break and not source_break)
        if not (0 <= point["x"] <= 94 and 0 <= point["y"] <= 50):
            outside += 1
            warning = {"code": "OUT_OF_COURT", "frame_index": index,
                       "message": "場外估測座標已保留，未修正。"}
            if kind == "player":
                warning["player_id"] = eid
            warnings.append(warning)

    for i, raw in enumerate(source_frames):
        _require(isinstance(raw, dict) and _integer(raw.get("frame_index")) and
                 raw["frame_index"] == i, f"frame {i}: expected consecutive source frame index")
        t = raw.get("t_ms")
        _require(_integer(t) and _integer(start + t) and
                 (t == 0 if i == 0 else 0 < t - previous_time <= gap_threshold_ms),
                 f"frame {i}: invalid time or gap > threshold; split source first")
        previous_time = t
        _require(isinstance(raw.get("players"), list) and "ball" in raw,
                 f"frame {i}: missing player array or ball field")
        points, seen = [], set()
        counts = {tid: 0 for tid in teams}
        for player in raw["players"]:
            _require(isinstance(player, dict) and _text(player.get("player_id")) and
                     _text(player.get("team_id")), f"frame {i}: invalid player ID")
            pid, tid = player["player_id"], player["team_id"]
            _require(pid not in seen and tid in teams, f"frame {i}: duplicate player or unknown team")
            _require(pid not in roster or roster[pid]["team_id"] == tid,
                     f"frame {i}: team conflict for {pid}")
            seen.add(pid)
            counts[tid] += 1
            roster.setdefault(pid, {"player_id": pid, "team_id": tid, "first_name": None,
                                    "last_name": None, "jersey": None, "position": None,
                                    "identity_kind": "anonymous_track"})
            point = _point(player, f"frame {i} player {pid}")
            point.update(player_id=pid, team_id=tid)
            add_point("player", pid, point, i)
            points.append(point)
        player_rows += len(points)
        incomplete += int(any(n != 5 for n in counts.values()))
        ball = None
        if raw["ball"] is not None:
            ball = _point(raw["ball"], f"frame {i} ball", ball=True)
            add_point("ball", "ball", ball, i)
        else:
            missing_ball += 1
        frames.append({
            "frame_index": i, "source_frame_index": i, "t_ms": t,
            "source_timestamp_ms": start + t, "source_moment_index": None,
            "period": None, "game_clock_s": None, "shot_clock_s": None,
            "source_aux": None, "players": points, "ball": ball,
        })

    duration = frames[-1]["t_ms"]
    n = len(frames)
    if missing_ball:
        warnings.append({"code": "MISSING_BALL", "message": f"{missing_ball}/{n} 影格缺少球位置。"})
    if incomplete:
        warnings.append({"code": "PLAYER_COUNT", "message": f"{incomplete}/{n} 影格隊伍追蹤數不符合 5 對 5；不補點。"})
    if extra_breaks:
        warnings.append({"code": "VIDEO_BREAK_REPAIR", "message": f"補上 {extra_breaks} 處缺席後的軌跡中斷；未連接缺漏點。"})
    clip = {
        "schema_version": "0.2.0",
        "clip_id": clip_id,
        "provenance": {
            "source_kind": "video_tracking", "source_file": source_name,
            "source_file_kind": "tracking_json", "source_file_sha256": source_sha256,
            "source_commit": None, "is_synthetic": is_synthetic, "is_excerpt": None,
            "source_clip_id": raw_id, "source_video": video, "video_start_ms": start,
            "video_sha256": video_sha256, "position_kind": "computer_vision_estimate",
            "identity_kind": "anonymous_track",
        },
        "game": {"game_id": None, "game_date": None},
        "source_event": {"event_id": None, "event_index": None,
                         "start_moment_index": None, "end_moment_index": None},
        "coordinate_system": {**expected, "unit_basis": "video_tracking_export",
                              "frame": "video_projected_court", "court_size_basis": "input_reference_geometry",
                              "display_orientation": "unconfirmed"},
        "timeline": {"time_basis": "video_timestamp_delta", "source_timestamp_origin_ms": start,
                     "duration_ms": duration, "nominal_interval_ms": nominal_interval_ms,
                     "nominal_interval_basis": "configured", "gap_threshold_ms": gap_threshold_ms},
        "teams": list(teams.values()), "players": list(roster.values()), "frames": frames,
        "trajectories": [
            {"entity_type": kind, "entity_id": eid, "segments": segments}
            for (kind, eid), segments in sorted(tracks.items())
        ],
        "quality": {
            "policy": {"missing_ball": "null", "missing_player": "omit",
                       "source_break": "preserve", "missing_point_break": "force",
                       "invalid_time_or_coordinate": "reject", "global_gap": "reject",
                       "coordinate_limit_ft": 1000, "gap_threshold_ms": gap_threshold_ms,
                       "analysis_status": "replay_only"},
            "summary": {
                "frame_count": n, "player_observations": player_rows,
                "unique_track_ids": len(roster),
                "track_ids_by_team": {tid: sum(p["team_id"] == tid for p in roster.values()) for tid in teams},
                "missing_ball_frames": missing_ball, "ball_observed_frames": n - missing_ball,
                "non_five_per_team_frames": incomplete, "out_of_court_points": outside,
                "source_break_count": source_break_count, "added_break_count": extra_breaks,
                "trajectory_segment_count": sum(len(s) for s in tracks.values()),
            },
            "warnings": warnings,
        },
    }
    if video_source is not None:
        clip["provenance"]["video_source"] = video_source
    entry = {"clip_id": clip_id, "source_kind": "video_tracking",
             "label": f"影片追蹤 · {raw_id}", "path": f"clips/{clip_id}.json",
             "duration_ms": duration, "frame_count": n}
    if is_segment(video_source):
        entry["label"] = f"影片片段 · {video_source['start_ms']/1000:g}–{video_source['end_ms']/1000:g}s · {video_source['video_id'][:11]}"
    manifest = {
        "schema_version": "0.2.0",
        "dataset": {"id": "local-video-tracking", "name": "Video tracking estimates",
                    "version": "phase-i1", "adoption_status": "local_video_replay_validation",
                    "license_status": "unconfirmed", "usage_scope": "local_small_scale",
                    "source_kind": "video_tracking"},
        "clips": [entry],
    }
    return manifest, clip


def convert_file(input_path, output_dir, **options):
    """Create a new export directory. Never overwrite existing exports."""
    source = Path(input_path)
    content = source.read_bytes()
    manifest, clip = make_export(
        json.loads(content.decode("utf-8-sig")), source_name=source.name,
        source_sha256=hashlib.sha256(content).hexdigest(), **options)
    documents = {
        Path("manifest.json"): manifest,
        Path(manifest["clips"][0]["path"]): clip,
    }
    encoded = {path: (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
               for path, value in documents.items()}
    _require(all(len(value) <= 10 * 1024 * 1024 for value in encoded.values()),
             "export exceeds preview file-size limit; split source")
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    try:
        for relative, value in encoded.items():
            path = output / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value)
    except Exception:
        shutil.rmtree(output)
        raise
    return manifest, clip


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--nominal-interval-ms", type=int, default=40)
    parser.add_argument("--gap-threshold-ms", type=int, default=120)
    parser.add_argument("--synthetic", action="store_true", help="explicitly mark synthetic test fixtures")
    args = parser.parse_args(argv)
    try:
        manifest, clip = convert_file(args.input, args.out, is_synthetic=args.synthetic,
                                      nominal_interval_ms=args.nominal_interval_ms,
                                      gap_threshold_ms=args.gap_threshold_ms)
    except (OSError, ValueError, OverflowError) as exc:
        parser.exit(1, f"Video conversion failed: {exc}\n")
    print(json.dumps({"clip_id": clip["clip_id"], "output": str(args.out),
                      **clip["quality"]["summary"]}, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
