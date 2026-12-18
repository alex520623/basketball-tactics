import argparse
import json
import math
import subprocess
from pathlib import Path
from collections import Counter

from crowded_roles import MIN_PRESENCE, P_REF_MARGIN, TEAM_LIMIT, crowded_outliers
from observed_recovery import recover_observations

COURT_LENGTH_CM = 2865
COURT_WIDTH_CM = 1524
ROLE_MAP = {
    "team_0": "A",
    "team_1": "B",
}

def load_json(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )

def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2,
            allow_nan=False
        ),
        encoding="utf-8"
    )

def get_timestamps(video_path):
    command = [
        "ffprobe",
        "-v", "error", "-protocol_whitelist", "file,pipe",
        "-select_streams", "v:0",
        "-show_frames",
        "-show_entries",
        "frame=best_effort_timestamp_time",
        "-of", "json",
        str(video_path)
    ]
    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=True
    )
    records = json.loads(result.stdout)["frames"]
    timestamps = [
        float(frame["best_effort_timestamp_time"])
        for frame in records
    ]
    if not timestamps:
        raise ValueError("No decoded video frames")
    start = timestamps[0]
    timestamps_ms = [
        round((t - start) * 1000)
        for t in timestamps
    ]
    if any(
        b <= a
        for a, b in zip(
            timestamps_ms,
            timestamps_ms[1:]
        )
    ):
        raise ValueError("Non-increasing timestamps")
    return timestamps_ms

def convert_coordinates(x_cm, y_cm):
    if not (
        math.isfinite(x_cm)
        and math.isfinite(y_cm)
    ):
        return None
    if not (
        0 <= x_cm <= COURT_LENGTH_CM
        and 0 <= y_cm <= COURT_WIDTH_CM
    ):
        return None
    return (
        round(x_cm / COURT_LENGTH_CM * 94, 3),
        round(y_cm / COURT_WIDTH_CM * 50, 3)
    )

def export_tracking(args):
    ROLE_MAP = {
        "team_0": args.team0_id,
        "team_1": "B" if args.team0_id == "A" else "A"
    }

    input_dir = Path(args.input_dir)
    video_path = Path(args.video)
    output_path = Path(args.output)
    analysis = load_json(input_dir / "analysis.json")
    detections = load_json(input_dir / "detections.json")
    calibration = load_json(input_dir / "calib.json")
    ball_data = load_json(input_dir / "ball.json")
    timestamps = get_timestamps(video_path)
    frame_count = len(timestamps)
    detection_indices = [
        int(record["frame"])
        for record in detections
    ]
    if detection_indices != list(range(frame_count)):
        raise ValueError(
            "Detection and decoded frame indices "
            "do not match"
        )
    frames = [
        {
            "frame_index": i,
            "t_ms": timestamp,
            "players": [],
            "ball": None
        }
        for i, timestamp in enumerate(timestamps)
    ]
    team_counters = Counter()
    qa = Counter()
    id_mapping = []
    recovered_observations = []
    tracks = sorted(
        analysis["tracks"],
        key=lambda track: (
            track["first_frame"],
            track["track_id"]
        )
    )
    accepted = {}
    track_teams = {}
    for track in tracks:
        role = track.get("role")
        if role not in ROLE_MAP:
            qa["excluded_non_player_tracks"] += 1
            continue
        tid = track["track_id"]
        track_teams[tid] = ROLE_MAP[role]
        valid_rows = []
        rows = track["court_trajectory_smoothed_cm"]
        for row in sorted(rows, key=lambda r: r[0]):
            frame, x_cm, y_cm, status, segment = row
            qa["input_player_positions"] += 1
            if status != 0:
                qa["excluded_imputed"] += 1
                continue
            if not 0 <= frame < frame_count:
                qa["excluded_invalid_frame"] += 1
                continue
            if not calibration.get(
                str(frame), {}
            ).get("H"):
                qa["excluded_no_calibration"] += 1
                continue
            xy = convert_coordinates(x_cm, y_cm)
            if xy is None:
                qa["excluded_invalid_coordinates"] += 1
                continue
            valid_rows.append(
                (frame, xy, segment)
            )
        accepted[tid] = valid_rows

    crowded_excluded = []
    if args.exclude_crowded_outliers:
        roles = load_json(input_dir / "teams.json").get("roles", {})
        p_ref = {tid: roles.get(str(tid), {}).get("p_ref") for tid in accepted}
        for tid, evidence in crowded_outliers(accepted, track_teams, p_ref):
            crowded_excluded.append({"source_track_id": tid, **evidence})
            qa["excluded_crowded_outlier_positions"] += evidence["excluded_positions"]
            del accepted[tid]

    recovered = {}
    if args.recover_observed:
        recovered = recover_observations(tracks, accepted, track_teams, load_json(input_dir / "tracks.json"),
                                         detections, timestamps, calibration, convert_coordinates)

    for track in tracks:
        tid = track["track_id"]
        valid_rows = accepted.get(tid)
        if not valid_rows:
            continue
        team_id = track_teams[tid]
        restored = recovered.get(tid, [])
        if restored:
            valid_rows = sorted(valid_rows + [(point.frame, point.xy, point.segment) for point in restored])
        team_counters[team_id] += 1
        player_id = (
            f"{team_id}"
            f"{team_counters[team_id]:02d}"
        )
        id_mapping.append({
            "source_track_id": track["track_id"],
            "player_id": player_id,
            "team_id": team_id,
            "role_confidence": track.get(
                "role_confidence"
            )
        })
        for point in restored:
            recovered_observations.append({"frame_index": point.frame, "source_track_id": tid,
                                           "player_id": player_id, "detection_index": point.detection_index,
                                           "method": point.method, "x": point.xy[0], "y": point.xy[1]})
            qa["recovered_observed_positions"] += 1
        previous_frame = None
        previous_segment = None
        for frame, xy, segment in valid_rows:
            if previous_frame == frame:
                raise ValueError(
                    f"Duplicate frame for {player_id}"
                )
            break_before = (
                previous_frame is None
                or frame != previous_frame + 1
                or segment != previous_segment
            )
            frames[frame]["players"].append({
                "player_id": player_id,
                "team_id": team_id,
                "x": xy[0],
                "y": xy[1],
                "break_before": break_before
            })
            qa["exported_player_positions"] += 1
            if break_before:
                qa["player_breaks"] += 1
            previous_frame = frame
            previous_segment = segment
    for frame in frames:
        frame["players"].sort(
            key=lambda player: player["player_id"]
        )
    output = {
        "clip_id": args.clip_id,
        "source_video": (
            args.source_video or video_path.name
        ),
        "video_start_ms": args.video_start_ms,
        "coordinate_system": {
            "unit": "ft",
            "court_length": 94,
            "court_width": 50,
            "origin": "top_left",
            "x_direction": "right",
            "y_direction": "down"
        },
        "teams": [
            {"team_id": "A", "name": "分群 A" if args.anonymous_teams else "白隊"},
            {"team_id": "B", "name": "分群 B" if args.anonymous_teams else "黑隊"}
        ],
        "frames": frames
    }
    # Strict policy:
    # No reliable 3D ball localization is available.
    # Do not treat image pixels as court coordinates.
    ball_status = Counter(
        record["status"]
        for record in ball_data
        if 0 <= record["frame"] < frame_count
    )
    player_counts = Counter(
        len(frame["players"])
        for frame in frames
    )
    report = {
        "clip_id": args.clip_id,
        "decoded_frames": frame_count,
        "reported_frames": analysis["frames_processed"],
        "calibration_frames": len(calibration),
        "first_timestamp_ms": timestamps[0],
        "last_timestamp_ms": timestamps[-1],
        "team_track_counts": dict(team_counters),
        "role_mapping": ROLE_MAP,
        "player_count_distribution": dict(player_counts),
        "player_id_mapping": id_mapping,
        "player_statistics": dict(qa),
        "source_ball_status": dict(ball_status),
        "exported_ball_frames": 0,
        "null_ball_frames": frame_count,
        "ball_policy": "strict_null_unreliable_court_xy",
        "warnings": [
            "Track IDs may not represent unique people.",
            "Team mapping is explicitly configured per export.",
            "Imputed player positions are excluded.",
            "Ball image coordinates are not court coordinates."
        ]
    }
    if args.exclude_crowded_outliers:
        report["crowded_outlier_rule"] = {"team_limit": TEAM_LIMIT, "p_ref_margin": P_REF_MARGIN,
                                          "min_presence": MIN_PRESENCE}
        report["crowded_outlier_tracks"] = crowded_excluded
        report["warnings"].append("Tracks excluded as crowded-cluster outliers are listed in crowded_outlier_tracks.")
    if args.recover_observed:
        report["recovered_observations"] = sorted(recovered_observations, key=lambda item: (item["frame_index"], item["player_id"]))
    save_json(output_path, output)
    report_path = output_path.with_name(
        output_path.stem + "_qa.json"
    )
    save_json(report_path, report)
    print("\n=== EXPORT COMPLETE ===")
    print("Frames:", frame_count)
    print("Team track counts:", dict(team_counters))
    print("Player positions:",
          qa["exported_player_positions"])
    print("Player breaks:", qa["player_breaks"])
    print("Ball frames: 0 (strict policy)")
    print("Output:", output_path)
    print("QA report:", report_path)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--team0-id",
        choices=["A", "B"],
        required=True
    )
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--anonymous-teams", action="store_true", help="Export cluster labels when jersey colors are unconfirmed")
    parser.add_argument("--recover-observed", action="store_true", help="Restore directly supported detections; do not interpolate")
    parser.add_argument("--exclude-crowded-outliers", action="store_true",
                        help="Drop a track whose p_ref clearly exceeds the rest of a cluster holding more than five people")
    parser.add_argument("--video", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--clip-id", default="clip_001")
    parser.add_argument("--source-video", default=None)
    parser.add_argument(
        "--video-start-ms",
        type=int,
        default=0
    )
    export_tracking(parser.parse_args())
