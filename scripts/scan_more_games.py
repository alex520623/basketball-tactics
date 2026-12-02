"""Scan a fixed ten-game sample with unchanged S1/v2 rules; publish small real examples.

This is an exploratory candidate search, not a labelled accuracy evaluation.
No downloads, model calls, threshold changes, overwrites or source modifications.
"""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import re
import sys
import time

import ijson

from basketball_tactics.backend import convert_event
from basketball_tactics.extended_plays import ExtendedPlayRules, PATTERNS, VERSION, recognize_extended_plays
from basketball_tactics.named_plays import NamedPlayRules
from basketball_tactics.sportvu import SourceEvent, SportVUError
from basketball_tactics.tactical_review import encode, read_bound


RESOURCE_FIELDS = (("path", "clips"), ("analysis_path", "analysis"), ("review_path", "reviews"),
                   ("tactics_path", "tactics"), ("tactical_packet_path", "tactical-packets"),
                   ("tactical_review_path", "tactical-reviews"), ("named_play_path", "named-plays"))
LIMIT = 10 * 1024 * 1024


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(encode(value))


def file_hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def select_games(index, excluded, count=10):
    """Date-stratified, then maximize team coverage; never use tactical outcomes."""
    candidates, ids = [], set()
    for row in index:
        game = row.get("game", {})
        gid = game.get("game_id")
        match = re.search(r"\.([A-Z]{3})\.at\.([A-Z]{3})\.7z$", row.get("archive", ""))
        if (row.get("status") != "tracking_json_audited" or not game.get("has_tracking_data")
                or gid in excluded or not isinstance(gid, str) or not re.fullmatch(r"\d{10}", gid) or not match):
            continue
        if gid in ids:
            raise ValueError("Audited game ID is ambiguous")
        ids.add(gid)
        candidates.append({**row, "sample_teams": list(match.groups())})
    candidates.sort(key=lambda r: (r["game"]["game_date"], r["game"]["game_id"]))
    if not isinstance(count, int) or not 1 <= count <= len(candidates):
        raise ValueError("Requested sample exceeds available new verified games")
    selected, appearances = [], Counter()
    for n in range(count):
        lo, hi = n*len(candidates)//count, (n+1)*len(candidates)//count
        middle = (lo+hi-1)/2
        slot = list(enumerate(candidates[lo:hi], lo))
        _, choice = min(slot, key=lambda item: (
            -sum(appearances[t] == 0 for t in item[1]["sample_teams"]),
            sum(appearances[t] for t in item[1]["sample_teams"]),
            abs(item[0]-middle), item[1]["game"]["game_id"]))
        selected.append(choice)
        appearances.update(choice["sample_teams"])
    return selected


def distinct_candidates(result, game_id, used):
    retained = []
    for candidate in result["candidates"]:
        key = (game_id, candidate["pattern"], tuple(sorted(r["player_id"] for r in candidate["roles"].values())))
        timestamp = candidate["anchor"]["source_timestamp_ms"]
        if any(abs(timestamp-old) < NamedPlayRules().dedup_ms for old in used[key]):
            continue
        used[key].append(timestamp)
        retained.append(candidate)
    return retained


def clip_entry(clip, names):
    cid, frame = clip["clip_id"], clip["frames"][0]
    prefix = "具名配合候選 " + " / ".join(names) if names else "軌跡樣本（本視窗規則未命中）"
    return {"clip_id": cid, "path": f"clips/{cid}.json", "named_play_path": f"named-plays/{cid}.json",
            "named_play_names": names, "frame_count": len(clip["frames"]), "duration_ms": clip["timeline"]["duration_ms"],
            "label": f"{prefix}｜{clip['game']['game_date']} Q{frame['period']}｜event {clip['source_event']['event_id']} · {cid.rsplit('-s',1)[-1]}"}


def scan_game(info, run_root, source_commit, progress):
    source = Path(info["extracted_path"]).resolve(strict=True)
    gid, date = info["game"]["game_id"], info["game"]["game_date"]
    start, before = time.monotonic(), source.stat()
    if file_hash(source) != info["json_sha256"]:
        raise ValueError(f"Audited source SHA-256 changed: {gid}")
    root = run_root/"games"/gid
    root.mkdir(parents=True, exist_ok=False)
    report = {"game_id": gid, "game_date": date, "teams": info["sample_teams"], "source_path": str(source),
              "source_sha256": info["json_sha256"], "source_bytes": before.st_size, "status": "running",
              "source_events": 0, "converted_events": 0, "converted_clips": 0, "frames_including_overlaps": 0,
              "valid_frames_for_rules": 0, "raw_candidates_by_pattern": Counter(), "candidates_by_pattern": Counter(),
              "rejected_events": [], "clips": [], "stored_examples": [], "api_called": False, "trained_model": False}
    seen_events, seen_clips, used = set(), set(), defaultdict(list)
    control = None
    with source.open("rb") as stream:
        for event_index, event in enumerate(ijson.items(stream, "events.item", use_float=True)):
            event_id = str(event.get("eventId"))
            if event_id in seen_events:
                raise ValueError(f"Duplicate source event ID in game {gid}: {event_id}")
            seen_events.add(event_id)
            report["source_events"] += 1
            try:
                clips = convert_event(SourceEvent(source, gid, date, event_index, event, info["json_sha256"]),
                                      gap_threshold_ms=120, coordinate_limit_ft=1000, source_commit=source_commit)
            except SportVUError as exc:
                report["rejected_events"].append({"event_id": event_id, "event_index": event_index, "reason": str(exc)})
                continue
            report["converted_events"] += 1
            for clip in clips:
                cid = clip["clip_id"]
                if cid in seen_clips:
                    raise ValueError("Duplicate converted clip ID")
                seen_clips.add(cid)
                raw = encode(clip)
                result = recognize_extended_plays(clip, hashlib.sha256(raw).hexdigest())
                original_count = len(result["candidates"])
                report["raw_candidates_by_pattern"].update(c["pattern"] for c in result["candidates"])
                result["candidates"] = distinct_candidates(result, gid, used)
                result["coverage"]["overlap_deduplicated"] = True
                report["candidates_by_pattern"].update(c["pattern"] for c in result["candidates"])
                report["converted_clips"] += 1
                report["frames_including_overlaps"] += len(clip["frames"])
                report["valid_frames_for_rules"] += result["coverage"]["valid_frames"]
                names = sorted({c["name"] for c in result["candidates"]})
                row = {"clip_id": cid, "source_event_id": event_id, "frames": len(clip["frames"]),
                       "duration_ms": clip["timeline"]["duration_ms"], "input_clip_sha256": result["source"]["input_clip_sha256"],
                       "raw_candidates": original_count, "patterns": [c["pattern"] for c in result["candidates"]]}
                report["clips"].append(row)
                is_control = (control is None and original_count == 0 and clip["timeline"]["duration_ms"] >= 5000
                              and all(f["ball"] and len(f["players"]) == 10 for f in clip["frames"]))
                if names or is_control:
                    named_raw = encode(result)
                    entry = clip_entry(clip, names)
                    for relative, content in ((entry["path"], raw), (entry["named_play_path"], named_raw)):
                        destination = root/relative
                        destination.parent.mkdir(exist_ok=True)
                        with destination.open("xb") as output:
                            output.write(content)
                    if max(len(raw), len(named_raw)) > LIMIT:
                        row["preview_excluded_reason"] = "Resource exceeds unchanged 10 MiB viewer limit"
                    else:
                        report["stored_examples"].append({"entry": entry, "control": bool(is_control), "patterns": row["patterns"]})
                        if is_control:
                            control = cid
            if report["source_events"] % 100 == 0:
                progress({"phase": "scanning", "game_id": gid, "events": report["source_events"],
                          "clips": report["converted_clips"], "counts": dict(report["candidates_by_pattern"])})
    after = source.stat()
    if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns) or file_hash(source) != info["json_sha256"]:
        raise ValueError("Source changed during scan")
    expected_events = info["game"]["counts"]["events"]
    if report["source_events"] != expected_events:
        raise ValueError("Parsed event count differs from prior full-data audit")
    report.update(status="complete", elapsed_s=round(time.monotonic()-start, 3), source_hash_verified_after=True)
    for field in ("raw_candidates_by_pattern", "candidates_by_pattern"):
        report[field] = {p: report[field][p] for p in PATTERNS}
    write_json(root/"report.json", report)
    progress({"phase": "game_complete", "game_id": gid, "events": report["source_events"],
              "clips": report["converted_clips"], "counts": report["candidates_by_pattern"], "elapsed_s": report["elapsed_s"]})
    return report


def publish_collection(base, target, reports, examples_per_pattern=2):
    """Copy original bytes, then add a small, explicitly selected demonstration set."""
    if target.exists():
        raise FileExistsError("Choose a new collection directory")
    manifest = json.loads((base/"manifest.json").read_text(encoding="utf-8"))
    published, original_hashes, seen, counts = deepcopy(manifest), {}, set(), Counter()
    target.mkdir(parents=True, exist_ok=False)
    for entry in manifest["clips"]:
        cid = entry["clip_id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", cid) or cid in seen:
            raise ValueError("Unsafe or duplicate original ID")
        seen.add(cid)
        for field, folder in RESOURCE_FIELDS:
            if field not in entry:
                continue
            raw = read_bound(base, entry[field], folder, cid)
            destination = target/entry[field]
            destination.parent.mkdir(exist_ok=True)
            with destination.open("xb") as stream:
                stream.write(raw)
            original_hashes[entry[field]] = hashlib.sha256(raw).hexdigest()
            if field == "named_play_path":
                counts.update(c["pattern"] for c in json.loads(raw)["candidates"])
    selected, per_pattern = [], Counter()
    for report in reports:
        game_root = target.parent/"games"/report["game_id"]
        for item in report["stored_examples"]:
            if not item["control"] and not any(per_pattern[p] < examples_per_pattern for p in item["patterns"]):
                continue
            entry = item["entry"]
            cid = entry["clip_id"]
            if cid in seen:
                raise ValueError("New example would replace an original clip")
            seen.add(cid)
            for field, folder in (("path", "clips"), ("named_play_path", "named-plays")):
                raw = read_bound(game_root, entry[field], folder, cid)
                with (target/entry[field]).open("xb") as stream:
                    stream.write(raw)
            selected.append(entry)
            per_pattern.update(item["patterns"])
            counts.update(item["patterns"])
    published["clips"] = [e for e in selected if e["named_play_names"]] + published["clips"] + [e for e in selected if not e["named_play_names"]]
    summary = {"version": VERSION, "clips_scanned": len(published["clips"]),
               "candidate_clips": sum(bool(e.get("named_play_names")) for e in published["clips"]),
               "candidates_by_pattern": {p: counts[p] for p in PATTERNS},
               "unmatched_clips": sum(not e.get("named_play_names") for e in published["clips"]),
               "scope": "Displayed examples only; full ten-game scan is reported separately, not an accuracy evaluation.",
               "api_called": False, "trained_model": False, "independent_accuracy_verified": False}
    published["named_play_summary"] = summary
    published["multi_game_scan_summary"] = {"new_games": [r["game_id"] for r in reports],
        "new_source_events": sum(r["source_events"] for r in reports), "new_converted_clips": sum(r["converted_clips"] for r in reports),
        "new_scan_candidates_by_pattern": {p: sum(r["candidates_by_pattern"][p] for r in reports) for p in PATTERNS},
        "added_display_clips": len(selected), "selection": "First examples for each pattern plus one eligible replay sample per game; not representative prevalence."}
    for relative, digest in original_hashes.items():
        if file_hash(target/relative) != digest:
            raise ValueError("Published original bytes differ")
    write_json(target/"manifest.json", published)
    return {"display": summary, "scan": published["multi_game_scan_summary"], "original_resources_preserved": len(original_hashes)}


def run(audit_index, base_dir, output_dir, count=10):
    base, root = Path(base_dir).resolve(strict=True), Path(output_dir).resolve()
    if root.exists():
        raise FileExistsError("Choose a new scan run directory")
    index = json.loads(Path(audit_index).read_text(encoding="utf-8"))
    manifest = json.loads((base/"manifest.json").read_text(encoding="utf-8"))
    excluded = set()
    for entry in manifest["clips"]:
        match = re.match(r"(\d{10})-", entry["clip_id"])
        if match and match[1] not in excluded:
            clip = json.loads(read_bound(base, entry["path"], "clips", entry["clip_id"]))
            if clip["game"]["game_id"] != match[1]:
                raise ValueError("Original game ID does not match its clip ID")
            excluded.add(match[1])
    games = select_games(index, excluded, count)
    config_path = Path(audit_index).resolve().parent/"config.json"
    source_commit = json.loads(config_path.read_text(encoding="utf-8"))["source_commit"]
    project = Path(__file__).resolve().parents[1]
    protected = [project/"src/basketball_tactics"/name for name in ("backend.py", "sportvu.py", "named_plays.py", "extended_plays.py")]
    hashes = {str(p.relative_to(project)): file_hash(p) for p in protected}
    root.mkdir(parents=True, exist_ok=False)
    config = {"kind": "fixed_rule_exploratory_game_scan", "version": VERSION, "requested_games": count,
              "selection": "Ten chronological rank strata; within each, prioritize new teams, then proximity to stratum centre; no tactical outcomes used.",
              "excluded_original_games": sorted(excluded), "source_commit": source_commit,
              "base_dir": str(base), "base_manifest_sha256": file_hash(base/"manifest.json"),
              "s1": {"gap_threshold_ms": 120, "coordinate_limit_ft": 1000, "interpolation": False},
              "legacy_rules": asdict(NamedPlayRules()), "extended_rules": asdict(ExtendedPlayRules()),
              "protected_code_sha256": hashes, "script_sha256": file_hash(__file__),
              "games": [{"game_id": r["game"]["game_id"], "game_date": r["game"]["game_date"], "teams": r["sample_teams"],
                         "source_sha256": r["json_sha256"]} for r in games],
              "api_called": False, "trained_model": False, "independent_accuracy_verified": False}
    write_json(root/"config.json", config)
    def progress(row):
        with (root/"progress.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=True)+"\n")
        print(json.dumps(row, ensure_ascii=True), flush=True)
    progress({"phase": "selected_games", "games": config["games"]})
    reports = []
    try:
        for info in games:
            reports.append(scan_game(info, root, source_commit, progress))
        if any(file_hash(project/relative) != digest for relative, digest in hashes.items()):
            raise ValueError("Protected S1 or recognition code changed during the run")
        result = publish_collection(base, root/"collection", reports)
        result.update(status="complete", scanned_games=len(reports), protected_code_unchanged=True,
                      source_hashes_verified=True, api_called=False, trained_model=False, independent_accuracy_verified=False)
        write_json(root/"summary.json", result)
        progress({"phase": "complete", **result})
        return result
    except Exception as exc:
        write_json(root/"failure.json", {"error_type": type(exc).__name__, "message": str(exc), "completed_games": [r["game_id"] for r in reports]})
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit-index", type=Path, required=True)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--games", type=int, default=10)
    args = parser.parse_args()
    run(args.audit_index, args.base_dir, args.output_dir, args.games)
