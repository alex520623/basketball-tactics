"""Add a small, reproducible untrained screen-candidate demo to an unchanged viewer collection."""

import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

import ijson

from basketball_tactics.backend import convert_event
from basketball_tactics.sportvu import SourceEvent, SportVUError
from basketball_tactics.tactics import ScreenRules, VERSION, analyze_tactics

COMMIT = "f7d4cf2c7e607029abfd5715a0d4073bedae328e"
GAMES = ("0021500209", "0021500289", "0021500552")


def encode(value):
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode("utf-8")


def build_collection(audit_index, base_dir, output_dir, games=GAMES, candidates_per_game=2):
    target, base = Path(output_dir).resolve(), Path(base_dir).resolve(strict=True)
    if target.exists():
        raise FileExistsError(f"Choose a new output directory: {target}")
    index = json.loads(Path(audit_index).read_text(encoding="utf-8"))
    base_manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    rules = ScreenRules()
    seen_anchors, new_rows, receipts = [], [], []
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".tactical-demo-", dir=target.parent) as temporary:
        staging = Path(temporary) / "payload"
        for folder in ("clips", "analysis", "reviews", "tactics"):
            (staging / folder).mkdir(parents=True, exist_ok=True)
        for gid in games:
            matching = [r for r in index if r.get("game", {}).get("game_id") == gid and r["status"] == "tracking_json_audited"]
            if len(matching) != 1:
                raise ValueError("Game must have one verified tracking source")
            info = matching[0]
            source = Path(info["extracted_path"]).resolve(strict=True)
            before = source.stat()
            with source.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != info["json_sha256"]:
                    raise ValueError("Audited source file changed")
            chosen, control, scanned, rejected = [], None, 0, []
            with source.open("rb") as stream:
                for event_index, event in enumerate(ijson.items(stream, "events.item", use_float=True)):
                    scanned += 1
                    try:
                        clips = convert_event(SourceEvent(source, gid, info["game"]["game_date"], event_index, event, info["json_sha256"]),
                                              gap_threshold_ms=120, source_commit=COMMIT)
                    except SportVUError as exc:
                        rejected.append({"event_id": event.get("eventId"), "reason": str(exc)})
                        continue
                    for clip in clips:
                        raw = encode(clip)
                        analysis = analyze_tactics(clip, hashlib.sha256(raw).hexdigest(), rules)
                        unique = []
                        for c in analysis["candidates"]:
                            key = (gid, c["roles"]["handler"]["player_id"], c["roles"]["screener"]["player_id"])
                            ts = c["anchor"]["source_timestamp_ms"]
                            if not any(k == key and abs(previous - ts) < rules.dedup_interval_ms for k, previous in seen_anchors):
                                unique.append(c)
                        if unique and len(chosen) < candidates_per_game:
                            analysis["candidates"] = unique[:3]
                            chosen.append((clip, raw, analysis))
                            seen_anchors.extend(((gid, c["roles"]["handler"]["player_id"], c["roles"]["screener"]["player_id"]), c["anchor"]["source_timestamp_ms"]) for c in analysis["candidates"])
                        elif control is None and not analysis["candidates"] and clip["timeline"]["duration_ms"] >= 5000 and all(f["ball"] and len(f["players"]) == 10 for f in clip["frames"]):
                            control = clip, raw, analysis
                    if len(chosen) >= candidates_per_game and control is not None:
                        break
            if (source.stat().st_size, source.stat().st_mtime_ns) != (before.st_size, before.st_mtime_ns):
                raise ValueError("Source changed during prototype extraction")
            if not chosen:
                raise ValueError(f"No screen candidates found with the declared rules: {gid}")
            selected = chosen + ([control] if control else [])
            for clip, raw, analysis in selected:
                cid = clip["clip_id"]
                kind = "疑似持球掩護" if analysis["candidates"] else "規則未找到候選（非負例標註）"
                frame = clip["frames"][0]
                entry = {"clip_id": cid, "label": f"S2 {kind}｜{info['game']['game_date']} Q{frame['period']}｜event {clip['source_event']['event_id']}",
                         "path": f"clips/{cid}.json", "tactics_path": f"tactics/{cid}.json", "frame_count": len(clip["frames"]),
                         "duration_ms": clip["timeline"]["duration_ms"]}
                with (staging / entry["path"]).open("xb") as dest:
                    dest.write(raw)
                with (staging / entry["tactics_path"]).open("xb") as dest:
                    dest.write(encode(analysis))
                new_rows.append(entry)
            receipts.append({"game_id": gid, "scanned_source_events": scanned, "selected_candidate_clips": len(chosen),
                             "control_clips": int(control is not None), "source_sha256": info["json_sha256"], "rejected_events": rejected})
            print(json.dumps(receipts[-1]), flush=True)
        ids = {e["clip_id"] for e in new_rows}
        if len(ids) != len(new_rows):
            raise ValueError("Prototype selected duplicate clip IDs")
        for entry in base_manifest["clips"]:
            cid = entry["clip_id"]
            if cid in ids:
                raise ValueError("Prototype would replace a baseline clip")
            ids.add(cid)
            for field, folder in (("path", "clips"), ("analysis_path", "analysis"), ("review_path", "reviews"), ("tactics_path", "tactics")):
                if field not in entry:
                    continue
                relative = entry[field]
                path = (base / relative).resolve(strict=True)
                if relative != f"{folder}/{cid}.json" or not path.is_relative_to(base):
                    raise ValueError("Unsafe baseline resource")
                with path.open("rb") as src, (staging / relative).open("xb") as dst:
                    shutil.copyfileobj(src, dst)
        receipt = {"kind": "tactical_prototype_collection", "version": VERSION, "games": receipts,
                   "added_clips": len(new_rows), "baseline_clips": len(base_manifest["clips"]),
                   "trained_model": False, "api_called": False, "rules": asdict(rules),
                   "selection": "First qualifying distinct source-time candidates per game plus the first eligible no-candidate example; not an evaluation sample."}
        manifest = {k: v for k, v in base_manifest.items() if k not in ("clips", "collection_summary")}
        manifest.update(clips=new_rows + base_manifest["clips"], prototype_summary={"added_clips": len(new_rows), "games": list(games), "baseline_clips": len(base_manifest["clips"])})
        for filename, data in (("manifest.json", manifest), ("prototype-info.json", receipt)):
            with (staging / filename).open("xb") as dest:
                dest.write(encode(data))
        if target.exists():
            raise FileExistsError(f"Output appeared during export: {target}")
        staging.rename(target)
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit-index", type=Path, required=True)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build_collection(args.audit_index, args.base_dir, args.output_dir)), flush=True)
