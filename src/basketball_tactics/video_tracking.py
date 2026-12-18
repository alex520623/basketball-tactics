"""Validate Exporter V2 and adapt observed video tracks to the S1 replay contract."""

from collections import Counter, defaultdict
import math
import re


VIDEO_ID = re.compile(r"video-[0-9a-f]{32}")
MAX_VIDEO_FRAMES = 3600
VIDEO_COORDINATES = {
    "unit": "ft", "court_length": 94, "court_width": 50,
    "origin": "top_left", "x_direction": "right", "y_direction": "down",
}
VIDEO_LIMITATIONS = [
    "影片定位來自球場校正及追蹤，匿名軌跡不能當成已確認的球員身分。",
    "分群、攻守方向及場上角色可能有誤。空白影格或分段中斷不代表球員停止或離場。",
    "沒有可用的球場球座標、球權、傳球、出手或得分事件，也沒有身體朝向及掩護接觸證據。",
    "取樣之間的動作未知。戰術名稱及調整建議需對照原片確認。",
]


def _integer(value):
    return type(value) is int


def _coordinate(value, maximum):
    return type(value) in (int, float) and 0 <= value <= maximum and math.isfinite(value)


def adapt_tracking(export, qa, job):
    """Keep V2 unchanged on disk and supply an independent replay document."""
    clip_id = job["id"]
    if not VIDEO_ID.fullmatch(clip_id) or not isinstance(export, dict) or export.get("clip_id") != clip_id:
        raise ValueError("Exporter V2 的片段 ID 不符。")
    if (set(export) != {"clip_id", "source_video", "video_start_ms", "coordinate_system", "teams", "frames"}
            or export.get("coordinate_system") != VIDEO_COORDINATES or export.get("source_video") != job["name"]
            or not _integer(export.get("video_start_ms")) or export["video_start_ms"] != 0):
        raise ValueError("Exporter V2 的來源、座標規格或缺值政策不符。")
    teams = export.get("teams")
    names = ["分群 A", "分群 B"] if job["team0"] == "unknown" else ["白隊", "黑隊"]
    if (not isinstance(teams, list) or len(teams) != 2 or any(not isinstance(t, dict) for t in teams)
            or [team.get("team_id") for team in teams] != ["A", "B"]
            or [team.get("name") for team in teams] != names):
        raise ValueError("Exporter V2 的隊伍分群不符。")
    source = export.get("frames")
    if not isinstance(source, list) or not 2 <= len(source) <= MAX_VIDEO_FRAMES:
        raise ValueError("影片影格數超出支援範圍。")
    frames, tracks, roster, warnings = [], defaultdict(list), {}, []
    position_count = breaks = previous_time = 0
    for index, frame in enumerate(source):
        if not isinstance(frame, dict) or set(frame) != {"frame_index", "t_ms", "players", "ball"}:
            raise ValueError("Exporter V2 的影格欄位不符。")
        stamp = frame["t_ms"]
        if (not _integer(frame["frame_index"]) or frame["frame_index"] != index or not _integer(stamp)
                or not (previous_time < stamp <= 60_000 if index else stamp == 0)
                or frame["ball"] is not None or not isinstance(frame["players"], list)):
            raise ValueError("影片時間戳、球座標政策或影格順序不符。")
        previous_time = stamp
        seen = set()
        counts = Counter()
        for point in frame["players"]:
            if not isinstance(point, dict) or set(point) != {"player_id", "team_id", "x", "y", "break_before"}:
                raise ValueError("Exporter V2 的球員位置欄位不符。")
            pid, team = point["player_id"], point["team_id"]
            if (not isinstance(pid, str) or not re.fullmatch(r"[AB][0-9]{2,5}", pid) or pid in seen
                    or team != pid[0] or not _coordinate(point["x"], 94) or not _coordinate(point["y"], 50)
                    or type(point["break_before"]) is not bool):
                raise ValueError("球員匿名 ID、座標、分群或中斷旗標不符。")
            seen.add(pid)
            counts[team] += 1
            position_count += 1
            roster.setdefault(pid, {"player_id": pid, "team_id": team, "first_name": None, "last_name": pid,
                                    "jersey": None, "position": None})
            segments = tracks[pid]
            if point["break_before"]:
                breaks += 1
                segments.append({"start_frame_index": index, "end_frame_index": index})
            else:
                if not segments or segments[-1]["end_frame_index"] != index - 1:
                    raise ValueError("軌跡跨過缺漏，或首次出現時未標記中斷。")
                segments[-1]["end_frame_index"] = index
        if not seen or any(count > 5 for count in counts.values()):
            message = "此影格沒有可用定位。" if not seen else "此影格單一分群超過五條軌跡，需核對分群與身分。"
            warnings.append({"code": "video_tracking_coverage", "frame_index": index, "message": message})
        frames.append({**frame, "period": None, "game_clock_s": None, "shot_clock_s": None})
    if not roster:
        raise ValueError("影片沒有任何通過校正的球員座標，無法回放。請選擇能看見球場線的比賽畫面。")
    mapping = {"team_0": "B", "team_1": "A"} if job["team0"] == "B" else {"team_0": "A", "team_1": "B"}
    if (not isinstance(qa, dict) or qa.get("clip_id") != clip_id or qa.get("role_mapping") != mapping
            or qa.get("decoded_frames") != len(frames)
            or qa.get("reported_frames") != len(frames) or qa.get("first_timestamp_ms") != 0
            or qa.get("last_timestamp_ms") != previous_time or qa.get("exported_ball_frames") != 0
            or qa.get("null_ball_frames") != len(frames) or not isinstance(qa.get("player_statistics"), dict)
            or qa["player_statistics"].get("exported_player_positions") != position_count
            or qa["player_statistics"].get("player_breaks") != breaks):
        raise ValueError("Exporter V2 的品質報告和回放資料不一致。")
    recovered = qa.get("recovered_observations", [])
    if not isinstance(recovered, list) or qa["player_statistics"].get("recovered_observed_positions", 0) != len(recovered):
        raise ValueError("補回定位的品質報告筆數不符。")
    recovered_keys = set()
    for item in recovered:
        if (not isinstance(item, dict) or not _integer(item.get("frame_index")) or not 0 <= item["frame_index"] < len(frames)
                or not isinstance(item.get("player_id"), str) or not _integer(item.get("source_track_id"))
                or not _integer(item.get("detection_index")) or item["detection_index"] < 0
                or item.get("method") not in ("accepted_raw_edge", "matched_raw_detection", "unique_unassigned_detection")):
            raise ValueError("補回定位缺少可核對的原始偵測引用。")
        index, pid = item["frame_index"], item["player_id"]
        point = next((p for p in frames[index]["players"] if p["player_id"] == pid), None)
        if (index, pid) in recovered_keys or not point or (point["x"], point["y"]) != (item.get("x"), item.get("y")):
            raise ValueError("補回定位與回放座標不一致。")
        recovered_keys.add((index, pid))
    label = job["name"]
    entry = {"clip_id": clip_id, "path": f"clips/{clip_id}.json", "label": label,
             "frame_count": len(frames), "duration_ms": previous_time, "source_kind": "video"}
    clip = {
        "schema_version": "0.2.0", "clip_id": clip_id,
        "source_video": {"name": label, "sha256": job["video_sha256"], "profile": job["profile"],
                         "team0": job["team0"], "exporter": "2"},
        "coordinate_system": {**VIDEO_COORDINATES, "display_orientation": "unconfirmed"},
        "timeline": {"duration_ms": previous_time},
        "teams": [{**t, "abbreviation": t["name"], "side": None} for t in teams],
        "players": list(roster.values()), "frames": frames,
        "trajectories": [{"entity_type": "player", "entity_id": pid, "segments": segments}
                         for pid, segments in tracks.items()],
        "quality": {"warnings": warnings},
    }
    return entry, clip


def video_movements(clip):
    """Measure the net movement of a few long, uninterrupted observed tracks."""
    frames = clip["frames"]
    spans = []
    for track in clip["trajectories"]:
        def duration(span):
            return frames[span["end_frame_index"]]["t_ms"] - frames[span["start_frame_index"]]["t_ms"]

        longest = max(track["segments"], key=duration)
        if duration(longest) > 0:
            spans.append((duration(longest), track["entity_id"], longest))
    movements = []
    for elapsed, pid, span in sorted(spans, key=lambda row: (-row[0], row[1]))[:4]:
        start, end = (span[key] for key in ("start_frame_index", "end_frame_index"))
        first, last = [next(point for point in frames[i]["players"] if point["player_id"] == pid) for i in (start, end)]
        dx, dy = last["x"] - first["x"], last["y"] - first["y"]
        movements.append({"player_id": pid, "start_frame_index": start, "end_frame_index": end,
                          "elapsed_ms": elapsed, "dx_ft": round(dx, 3), "dy_ft": round(dy, 3),
                          "displacement_ft": round(math.hypot(dx, dy), 3),
                          "evidence_ids": [f"f{start:05d}", f"f{end:05d}"]})
    return movements


def video_evidence(clip, include=()):
    """Sample actual frames and include the observed segment number for each point."""
    frames = clip["frames"]
    observed = [f for f in frames if f["players"]]
    if len(observed) < 2:
        return []
    sample_count = min(10, len(observed))
    selected = {observed[round(i * (len(observed) - 1) / (sample_count - 1))]["frame_index"] for i in range(sample_count)}
    chosen = [frames[i] for i in sorted(selected.union(include))]
    segments = {track["entity_id"]: track["segments"] for track in clip["trajectories"]}
    positions = defaultdict(int)
    result = []
    for frame in chosen:
        index = frame["frame_index"]
        players = []
        for point in frame["players"]:
            pid = point["player_id"]
            while segments[pid][positions[pid]]["end_frame_index"] < index:
                positions[pid] += 1
            players.append([pid, point["x"], point["y"], positions[pid] + 1])
        result.append({"evidence_id": f"f{index:05d}", "frame_index": index, "t_ms": frame["t_ms"],
                       "players": players, "ball_xy": None})
    return result
