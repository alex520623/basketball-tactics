"""Export the verified local game for replay; retain existing research and saved reviews."""

import argparse
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re
import tempfile

import ijson

from basketball_tactics.backend import convert_event
from basketball_tactics.llm import ReviewService, validate_review
from basketball_tactics.sportvu import read_event
from scripts.check_sportvu_sample import check_game, GAP_MS, SAMPLE_SHA, SOURCE_COMMIT


def write_json(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        stream.write("\n")


def read_local(base, relative, folder, cid):
    if relative != f"{folder}/{cid}.json":
        raise ValueError("Unsafe base collection path")
    path = (base / relative).resolve(strict=True)
    if not path.is_relative_to(base) or path.stat().st_size > 10 * 1024 * 1024:
        raise ValueError("Base resource is outside the collection or too large")
    return path.read_bytes()


def build_collection(input_path, base_dir, output_dir):
    target, base = Path(output_dir).resolve(), Path(base_dir).resolve(strict=True)
    if target.exists():
        raise FileExistsError(f"Choose a new output directory: {target}")
    base_manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    entries = {}
    for entry in base_manifest["clips"]:
        cid = entry.get("clip_id")
        if not isinstance(cid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", cid) or cid in entries:
            raise ValueError("Unsafe or duplicate base clip ID")
        entries[cid] = entry
    print("Validating every source observation with the existing S1 policy...", flush=True)
    audit = check_game(input_path)
    source = read_event(input_path, "2", SAMPLE_SHA)
    service = ReviewService(base, base_manifest)
    converted_ids = {e["event_id"] for e in audit["events"] if e["status"] == "converted"}
    seen, output_entries, preserved, annotated = set(), [], set(), 0
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".full-game-", dir=target.parent) as temporary:
        staging = Path(temporary) / "payload"
        for folder in ("clips", "analysis", "reviews"):
            (staging / folder).mkdir(parents=True, exist_ok=True)
        with source.path.open("rb") as stream:
            for index, event in enumerate(ijson.items(stream, "events.item", use_float=True)):
                event_id = str(event["eventId"])
                if event_id in seen:
                    raise ValueError("Duplicate event appeared during export")
                seen.add(event_id)
                if event_id not in converted_ids:
                    continue
                clips = convert_event(replace(source, event=event, event_index=index),
                                      gap_threshold_ms=GAP_MS, source_commit=SOURCE_COMMIT)
                for clip in clips:
                    cid = clip["clip_id"]
                    entry = {"clip_id": cid, "path": f"clips/{cid}.json",
                             "duration_ms": clip["timeline"]["duration_ms"], "frame_count": len(clip["frames"])}
                    frame = clip["frames"][0]
                    clock = frame["game_clock_s"]
                    clock_text = "時鐘缺值" if clock is None else f"{int(clock // 60):02d}:{clock % 60:05.2f}"
                    entry["label"] = f"Q{frame['period']} {clock_text}｜event {event_id} · {cid.rsplit('-s', 1)[1]} · {entry['duration_ms'] / 1000:.2f}s"
                    if cid in entries:
                        original = entries[cid]
                        raw = read_local(base, original["path"], "clips", cid)
                        retained = json.loads(raw)
                        if {k: v for k, v in retained.items() if k != "research_annotations"} != clip:
                            raise ValueError(f"Existing clip differs from the source conversion: {cid}")
                        with (staging / entry["path"]).open("xb") as dest:
                            dest.write(raw)
                        annotated += bool(retained.get("research_annotations"))
                        for field, folder in (("analysis_path", "analysis"), ("review_path", "reviews")):
                            if field in original:
                                content = read_local(base, original[field], folder, cid)
                                if field == "review_path":
                                    packet, digest = service.packet(cid)
                                    report = json.loads(content)
                                    if (report.get("kind") != "saved_evidence_review" or report.get("clip_id") != cid
                                            or report.get("source") != {"input_clip_sha256": packet["source"]["input_clip_sha256"],
                                                                        "input_evidence_sha256": digest}):
                                        raise ValueError("Saved review source differs from its evidence")
                                    validate_review(report["review"], packet)
                                entry[field] = original[field]
                                with (staging / entry[field]).open("xb") as dest:
                                    dest.write(content)
                        if "review_path" in entry:
                            entry["label"] += "｜已存報告"
                        preserved.add(cid)
                    else:
                        write_json(staging / entry["path"], clip)
                    if (staging / entry["path"]).stat().st_size > 10 * 1024 * 1024:
                        raise ValueError(f"Clip exceeds preview size limit: {cid}")
                    output_entries.append(entry)
                if len(seen) % 100 == 0:
                    print(f"Exported source events: {len(seen)}/{audit['event_count']}", flush=True)
                del clips
        if seen != {e["event_id"] for e in audit["events"]} or preserved != set(entries):
            raise ValueError("Source events changed or an existing clip was not retained")
        if len(output_entries) != audit["clip_count"] or sum(e["frame_count"] for e in output_entries) != audit["exported_frames_including_overlaps"]:
            raise ValueError("Export totals differ from the source audit")
        with source.path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != SAMPLE_SHA:
                raise ValueError("Source changed during export")
        summary = {"source_event_count": audit["event_count"], "converted_event_count": len(converted_ids),
                   "rejected_event_count": audit["event_count"] - len(converted_ids), "clip_count": len(output_entries),
                   "annotated_clip_count": annotated, "saved_review_count": sum("review_path" in e for e in output_entries),
                   "overlapping_source_windows": True}
        manifest = {**base_manifest, "collection_summary": summary,
                    "clips": [e for e in output_entries if "review_path" in e] + [e for e in output_entries if "review_path" not in e]}
        write_json(staging / "manifest.json", manifest)
        write_json(staging / "export-report.json", {**audit, "collection_summary": summary, "api_called": False,
                                                  "retained_base_clip_ids": sorted(preserved)})
        if target.exists():
            raise FileExistsError(f"Output appeared during export: {target}")
        staging.rename(target)
    return {**summary, "output_dir": str(target), "api_called": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build_collection(args.input, args.base_dir, args.output_dir), ensure_ascii=False), flush=True)
