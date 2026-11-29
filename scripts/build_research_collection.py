"""Attach pinned external research annotations to real exports in a new collection.

Coordinates and original exports are never changed. Annotations are optional
metadata, not model predictions or independently verified tactical ground truth.
"""

import argparse
from bisect import bisect_left
import csv
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import zipfile

from basketball_tactics.backend import export_event

SAMPLE_SHA = "5ad649c3b741cc45c01c586cbf073d56d67da0f2315fe7acedb477bc43116036"
ARCHIVE_SHA = "9a51521b19e01c18d482146261b03da72876f54ef0eafa22dd9f9aa98dd3a158"
SOURCE_COMMIT = "f7d4cf2c7e607029abfd5715a0d4073bedae328e"
SEQUENCES = (
    ("197", "0021500476_24812822-24816702.csv"),
    ("380", "0021500476_28216996-28220716.csv"),
    ("426", "0021500476_28803332-28806732.csv"),
)
TIME_MODULUS = 100_000_000


def integer_text(value):
    number = Decimal(value)
    if not number.is_finite() or number != number.to_integral_value():
        raise ValueError(f"Expected integer-valued CSV field: {value!r}")
    return int(number)


def load_sequences(archive_path):
    path = Path(archive_path)
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ARCHIVE_SHA:
            raise ValueError("Research annotation archive SHA-256 mismatch")
    result = {}
    with zipfile.ZipFile(path) as archive:
        for _, member in SEQUENCES:
            rows = list(csv.DictReader(io.StringIO(archive.read(member).decode("utf-8-sig"))))
            if not rows or not {"Unnamed: 0", "EVENT", "BALL_HANDLER"}.issubset(rows[0]):
                raise ValueError(f"Missing research annotation columns: {member}")
            result[member] = rows
    return result


def align_annotations(clip, rows, member):
    if clip["game"]["game_id"] != member.split("_")[0]:
        raise ValueError("Research annotations belong to another game")
    frames = clip["frames"]
    suffixes = [f["source_timestamp_ms"] % TIME_MODULUS for f in frames]
    if any(a >= b for a, b in zip(suffixes, suffixes[1:])):
        raise ValueError("Timestamp suffixes must be strictly increasing within this clip")
    samples = []
    previous_index, previous_time = -1, -1
    for row in rows:
        suffix = integer_text(row["Unnamed: 0"])
        if not 0 <= suffix < TIME_MODULUS or suffix <= previous_time:
            raise ValueError("Research times must be unique, ordered timestamp suffixes")
        previous_time = suffix
        insertion = bisect_left(suffixes, suffix)
        candidates = range(max(0, insertion - 1), min(len(frames), insertion + 1))
        index = min(candidates, key=lambda i: abs(suffixes[i] - suffix))
        error = suffixes[index] - suffix
        if abs(error) > 1 or index <= previous_index:
            raise ValueError("Research row has no unique source frame within 1 ms")
        previous_index = index
        frame = frames[index]
        ids = {p["player_id"] for p in frame["players"]}
        actions = [{"player_id": str(integer_text(key)), "label": value}
                   for key, value in row.items()
                   if key not in {"Unnamed: 0", "EVENT", "BALL_HANDLER"} and value]
        handler = str(integer_text(row["BALL_HANDLER"])) if row["BALL_HANDLER"] else None
        if any(a["player_id"] not in ids for a in actions) or (handler is not None and handler not in ids):
            raise ValueError("Annotated player is absent from the aligned source frame")
        samples.append({
            "frame_index": index, "annotation_timestamp_suffix_ms": suffix,
            "source_timestamp_ms": frame["source_timestamp_ms"], "alignment_error_ms": error,
            "event_label": row["EVENT"] or None, "ball_handler_id": handler,
            "player_actions": actions,
        })
    if not samples:
        raise ValueError("Empty research annotation sequence")
    return {
        "schema_version": "1.0.0",
        "source": {
            "citation": "Supola, Hoch & Baca (2023), S1 File: Sequence annotations",
            "doi": "10.1371/journal.pone.0281467.s031", "archive_sha256": ARCHIVE_SHA,
            "sequence_file": member, "kind": "external_research_action_event",
            "verification_status": "time_and_player_ids_aligned_not_independently_validated",
        },
        "alignment": {"method": "nearest_source_timestamp_suffix", "timestamp_modulus_ms": TIME_MODULUS,
                      "tolerance_ms": 1, "max_abs_error_ms": max(abs(s["alignment_error_ms"]) for s in samples)},
        "window": {"start_frame_index": samples[0]["frame_index"],
                   "end_frame_index": samples[-1]["frame_index"]},
        "samples": samples,
    }


def write_json(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        stream.write("\n")


def build_collection(input_path, archive_path, base_dir, output_dir):
    target, base = Path(output_dir).resolve(), Path(base_dir).resolve()
    if target.exists():
        raise FileExistsError(f"Choose a new output directory: {target}")
    sequences = load_sequences(archive_path)
    base_manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".research-collection-", dir=target.parent) as temporary:
        staging = Path(temporary) / "payload"
        (staging / "clips").mkdir(parents=True)
        research_entries, receipts = [], []
        for event_id, member in SEQUENCES:
            event_dir = staging / "source-events" / f"event-{event_id}"
            event_manifest = export_event(input_path, event_dir, event_id, gap_threshold_ms=120,
                                          source_commit=SOURCE_COMMIT, expected_sha256=SAMPLE_SHA)
            if len(event_manifest["clips"]) != 1:
                raise ValueError("Expected a single continuous context clip for this research sequence")
            entry = event_manifest["clips"][0]
            clip = json.loads((event_dir / entry["path"]).read_text(encoding="utf-8"))
            annotations = align_annotations(clip, sequences[member], member)
            clip["research_annotations"] = annotations
            frame = clip["frames"][annotations["window"]["start_frame_index"]]
            label = f"研究註解｜Q{frame['period']} 突破＋空切｜event {event_id}"
            research_entries.append({**entry, "label": label})
            write_json(staging / entry["path"], clip)
            receipts.append({"clip_id": entry["clip_id"], "sequence_file": member,
                             "matched_rows": len(annotations["samples"]),
                             "max_abs_error_ms": annotations["alignment"]["max_abs_error_ms"]})
        seen = {e["clip_id"] for e in research_entries}
        for entry in base_manifest["clips"]:
            relative = entry["path"]
            if relative != f"clips/{entry['clip_id']}.json" or entry["clip_id"] in seen:
                raise ValueError("Unsafe or duplicate base collection entry")
            seen.add(entry["clip_id"])
            source_file = (base / relative).resolve(strict=True)
            if not source_file.is_relative_to(base):
                raise ValueError("Base clip resolves outside its collection")
            with source_file.open("rb") as src, (staging / relative).open("xb") as dst:
                shutil.copyfileobj(src, dst)
        manifest = {**base_manifest, "clips": research_entries + base_manifest["clips"]}
        receipt = {"source_sha256": SAMPLE_SHA, "annotation_archive_sha256": ARCHIVE_SHA,
                   "annotation_source_doi": "10.1371/journal.pone.0281467.s031",
                   "clip_count": len(manifest["clips"]), "research_sequence_count": len(receipts),
                   "aligned_annotation_rows": sum(r["matched_rows"] for r in receipts), "sequences": receipts}
        write_json(staging / "collection-info.json", receipt)
        write_json(staging / "manifest.json", manifest)
        if target.exists():
            raise FileExistsError(f"Output appeared during export: {target}")
        staging.rename(target)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--annotations", required=True, type=Path)
    parser.add_argument("--base-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(build_collection(args.input, args.annotations, args.base_dir, args.output_dir), indent=2))


if __name__ == "__main__":
    main()
