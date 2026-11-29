"""Extract pinned archives to a new directory and audit raw observations without changing them."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

import ijson

from basketball_tactics.backend import _metadata, _number
from basketball_tactics.sportvu import SportVUError
from scripts.download_sportvu_archives import COMMIT, inventory, verify


def write_json(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        stream.write("\n")


def id_key(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and value and value == value.strip():
        try:
            integer = int(value)
            return integer if str(integer) == value else value
        except ValueError:
            return value
    raise ValueError("Invalid ID")


def audit_game(path):
    """Count raw issues; no deduplication, role inference, smoothing or conversion."""
    path = Path(path)
    metadata = {}
    with path.open("rb") as stream:
        for prefix, kind, value in ijson.parse(stream, use_float=True):
            if prefix in ("gameid", "gamedate") and kind in ("string", "number", "null"):
                metadata[prefix] = value
            if len(metadata) == 2:
                break
    metadata_errors = []
    if not isinstance(metadata.get("gameid"), str) or metadata.get("gameid") != path.stem:
        metadata_errors.append("Game ID is absent, not a string, or differs from the extracted filename")
    try:
        date.fromisoformat(metadata.get("gamedate", ""))
    except (TypeError, ValueError):
        metadata_errors.append("Missing or invalid ISO game date")
    counts, event_keys, periods = Counter(), Counter(), set()
    event_ids, unique_times, event_reports = set(), set(), []
    with path.open("rb") as stream:
        for event_index, event in enumerate(ijson.items(stream, "events.item", use_float=True)):
            counts["events"] += 1
            local = Counter()
            row = {"event_index": event_index}
            if not isinstance(event, dict):
                counts["malformed_events"] += 1
                row["error"] = "Event is not an object"
                event_reports.append(row)
                continue
            event_keys.update(event.keys())
            event_id = event.get("eventId")
            row["event_id"] = str(event_id)
            try:
                key = id_key(event_id)
                if key in event_ids:
                    local["duplicate_event_ids"] += 1
                event_ids.add(key)
            except ValueError:
                local["invalid_event_ids"] += 1
            teams, membership = set(), {}
            try:
                team_data, _, roster_membership = _metadata(event)
                teams = {id_key(t["team_id"]) for t in team_data}
                membership = {id_key(pid): id_key(tid) for pid, tid in roster_membership.items()}
            except SportVUError as exc:
                local["team_metadata_errors"] += 1
                row["team_metadata_error"] = str(exc)
            moments = event.get("moments")
            if not isinstance(moments, list):
                local["malformed_events"] += 1
                row["error"] = "moments is not an array"
                moments = []
            if not moments:
                local["empty_events"] += 1
            local["moments_including_event_overlaps"] = len(moments)
            previous = None
            first_conflict = None
            for index, moment in enumerate(moments):
                if (not isinstance(moment, list) or len(moment) != 6 or not isinstance(moment[5], list)
                        or type(moment[0]) is not int or moment[0] <= 0
                        or type(moment[1]) is not int or moment[1] < 0):
                    local["invalid_moments"] += 1
                    previous = None
                    continue
                period, timestamp, game_clock, shot_clock, aux, entities = moment
                local["valid_timestamped_moments"] += 1
                periods.add(period)
                unique_times.add((period, timestamp))
                if previous is not None and previous[0] == period:
                    delta = timestamp - previous[1]
                    if delta == 0:
                        if previous == moment:
                            local["adjacent_identical_timestamp_duplicates"] += 1
                        else:
                            local["adjacent_timestamp_conflicts"] += 1
                            if first_conflict is None:
                                first_conflict = index
                    elif delta < 0:
                        local["timestamp_rollbacks"] += 1
                    elif delta > 120:
                        local["time_gaps_over_120ms"] += 1
                previous = moment
                for name, value in (("game_clock", game_clock), ("shot_clock", shot_clock)):
                    if value is None:
                        local[f"missing_{name}"] += 1
                    elif not _number(value) or value < 0:
                        local[f"invalid_{name}"] += 1
                if aux is not None:
                    local["non_null_aux_fields"] += 1
                players, balls, ids = 0, 0, set()
                for entity in entities:
                    if not isinstance(entity, list) or len(entity) != 5:
                        local["malformed_entities"] += 1
                        continue
                    tid, pid, x, y, z = entity
                    if type(tid) is not int or type(pid) is not int:
                        try:
                            tid, pid = id_key(tid), id_key(pid)
                        except ValueError:
                            local["invalid_entity_ids"] += 1
                            continue
                    if (tid == -1) != (pid == -1):
                        local["invalid_entity_ids"] += 1
                        continue
                    if pid in ids:
                        local["duplicate_entity_ids"] += 1
                    ids.add(pid)
                    if not _number(x) or not _number(y):
                        local["invalid_xy_points"] += 1
                        continue
                    if abs(x) > 1000 or abs(y) > 1000:
                        local["extreme_xy_points_over_1000ft"] += 1
                        continue
                    local["valid_xy_points"] += 1
                    if x < 0 or x > 94 or y < 0 or y > 50:
                        local["out_of_court_points"] += 1
                    if z is not None and not _number(z):
                        local["invalid_z_points"] += 1
                    if pid == -1:
                        balls += 1
                    else:
                        players += 1
                        if tid not in teams:
                            local["unknown_team_points"] += 1
                        if pid not in membership:
                            local["unknown_roster_points"] += 1
                        elif membership[pid] != tid:
                            local["roster_team_mismatch_points"] += 1
                if balls == 0:
                    local["missing_ball_moments"] += 1
                elif balls > 1:
                    local["multiple_ball_moments"] += 1
                if players != 10:
                    local["non_ten_player_moments"] += 1
            if local["adjacent_timestamp_conflicts"]:
                counts["events_with_timestamp_conflicts"] += 1
                row["first_adjacent_timestamp_conflict_index"] = first_conflict
            row["counts"] = dict(local)
            counts.update(local)
            event_reports.append(row)
    return {"game_id": metadata.get("gameid"), "game_date": metadata.get("gamedate"),
            "metadata_errors": metadata_errors, "counts": dict(counts), "periods_observed": sorted(periods),
            "unique_period_timestamp_count": len(unique_times), "observed_event_keys": dict(event_keys),
            "has_tracking_data": counts["valid_xy_points"] > 0,
            "events": event_reports}


def inspect_archive(entry, archives, extracted, reports, tar):
    start = time.perf_counter()
    result = {"archive": entry["name"], "archive_bytes": entry["size"], "source_size_anomaly": entry["size"] < 100_000}
    try:
        archive = Path(archives) / entry["name"]
        result["archive_sha256"] = verify(archive, entry)
        listing = subprocess.run([tar, "-tf", str(archive)], capture_output=True, timeout=60)
        if listing.returncode:
            raise ValueError("Archive listing failed: " + listing.stderr.decode("utf-8", "replace")[:2000])
        members = listing.stdout.decode("utf-8", "strict").splitlines()
        result["members"] = members
        if not members:
            result["status"] = "empty_archive"
        elif len(members) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]+\.json", members[0]):
            result["status"] = "unexpected_archive_members"
        else:
            directory = Path(extracted) / Path(entry["name"]).stem
            directory.mkdir(exist_ok=False)
            member = members[0]
            partial, final = directory / (member + ".part"), directory / member
            # tar writes only to stdout. Archive member names never control filesystem paths.
            with partial.open("xb") as dst:
                completed = subprocess.run([tar, "-xOf", str(archive), "--", member], stdout=dst,
                                           stderr=subprocess.PIPE, timeout=180)
            if completed.returncode:
                raise ValueError("Archive extraction/CRC failed: " + completed.stderr.decode("utf-8", "replace")[:2000])
            if partial.stat().st_size > 2 * 1024**3:
                raise ValueError("Extracted JSON exceeds the 2 GiB per-file audit limit")
            partial.rename(final)
            result.update(extracted_path=str(final), extracted_bytes=final.stat().st_size, extraction_crc_passed=True)
            with final.open("rb") as stream:
                result["json_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
            result["game"] = audit_game(final)
            result["status"] = "tracking_json_audited" if result["game"]["has_tracking_data"] else "json_without_tracking"
            if result["game"]["metadata_errors"]:
                result["status"] = "json_metadata_error"
    except Exception as exc:
        result.update(status="inspection_error", error_type=type(exc).__name__, error=str(exc)[:4000])
    result["elapsed_s"] = round(time.perf_counter() - start, 3)
    report_path = Path(reports) / "games" / (Path(entry["name"]).stem + ".json")
    write_json(report_path, result)
    brief = {k: v for k, v in result.items() if k != "game"}
    if "game" in result:
        brief["game"] = {k: v for k, v in result["game"].items() if k != "events"}
    return brief


def run_audit(entries, archives, extracted, reports, workers=4):
    start = time.perf_counter()
    archives, extracted, reports = Path(archives).resolve(strict=True), Path(extracted).resolve(), Path(reports).resolve()
    if extracted.exists() or reports.exists():
        raise FileExistsError("Choose new extraction and report directories; existing files are preserved")
    tar = shutil.which("tar")
    if not tar:
        raise RuntimeError("An existing tar with 7z support is required; no software is installed automatically")
    extracted.mkdir(parents=True)
    (reports / "games").mkdir(parents=True)
    write_json(reports / "config.json", {"source_commit": COMMIT, "archive_count": len(entries), "workers": workers,
               "raw_only": True, "time_gap_reference_ms": 120, "coordinate_guard_reference_ft": 1000,
               "interpolation": False, "tactic_inference": False, "archive_dir": str(archives),
               "extraction_dir": str(extracted), "tar": tar})
    rows, statuses, counts = [], Counter(), Counter()
    with (reports / "progress.jsonl").open("x", encoding="utf-8", buffering=1) as progress, ProcessPoolExecutor(max_workers=workers) as pool:
        pending = {pool.submit(inspect_archive, e, str(archives), str(extracted), str(reports), tar): e for e in entries}
        for future in as_completed(pending):
            row = future.result()
            rows.append(row)
            statuses[row["status"]] += 1
            counts.update(row.get("game", {}).get("counts", {}))
            progress.write(json.dumps({"archive": row["archive"], "status": row["status"], "elapsed_s": row["elapsed_s"]}) + "\n")
            if len(rows) % 20 == 0 or len(rows) == len(entries):
                print(json.dumps({"checked": len(rows), "total": len(entries), "statuses": dict(statuses),
                                  "elapsed_s": round(time.perf_counter() - start, 1)}), flush=True)
    game_ids = Counter(r.get("game", {}).get("game_id") for r in rows if r.get("game", {}).get("game_id"))
    summary = {"audit_version": "1.0.0", "source_commit": COMMIT, "checked_archives": len(rows),
               "complete": len(rows) == len(entries), "statuses": dict(statuses), "raw_counts_including_event_overlaps": dict(counts),
               "extracted_json_bytes": sum(r.get("extracted_bytes", 0) for r in rows),
               "distinct_game_ids": len(game_ids), "duplicate_game_ids": {k: v for k, v in game_ids.items() if v > 1},
               "games_with_timestamp_conflicts": sum(r.get("game", {}).get("counts", {}).get("events_with_timestamp_conflicts", 0) > 0 for r in rows),
               "inspection_errors": [r for r in rows if r["status"] == "inspection_error"],
               "other_exceptions": [r for r in rows if r["status"] not in ("tracking_json_audited", "inspection_error")],
               "extraction_dir": str(extracted), "report_dir": str(reports), "elapsed_s": round(time.perf_counter() - start, 2),
               "limitations": ["Raw structural/quality audit, not a full S1 conversion or a completeness guarantee.",
                   "Counts retain overlapping event windows; event IDs are not possessions.",
                   "No coordinate correction, deduplication, interpolation, tactic labeling, training or LLM calls.",
                   "Timestamp conflicts count adjacent raw valid moments within each event; they are not repaired."]}
    write_json(reports / "summary.json", summary)
    write_json(reports / "game-index.json", sorted(rows, key=lambda r: r["archive"]))
    print(json.dumps({k: v for k, v in summary.items() if k not in ("inspection_errors", "other_exceptions")}), flush=True)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--archives", type=Path, required=True)
    parser.add_argument("--extracted", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=4)
    args = parser.parse_args()
    result = run_audit(inventory(args.inventory), args.archives, args.extracted, args.reports, args.workers)
    raise SystemExit(0 if result["complete"] and not result["inspection_errors"] else 1)
