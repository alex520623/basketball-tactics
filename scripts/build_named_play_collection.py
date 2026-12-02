"""Add temporal named-pattern results while preserving all existing source resources."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import tempfile

from basketball_tactics.named_plays import recognize_named_plays, NamedPlayRules, VERSION
from basketball_tactics.tactical_review import read_bound, encode


def build_collection(base_dir, output_dir, *, extended=False):
    if extended:
        from basketball_tactics.extended_plays import recognize_extended_plays, VERSION as extended_version, PATTERNS
        recognizer, version, patterns = recognize_extended_plays, extended_version, tuple(PATTERNS)
    else:
        recognizer, version, patterns = recognize_named_plays, VERSION, ("horns", "floppy", "elevator")
    base, target = Path(base_dir).resolve(strict=True), Path(output_dir).resolve()
    if target.exists():
        raise FileExistsError("Choose a new named-play output directory")
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    published, summaries, used = deepcopy(manifest), [], []
    rules = NamedPlayRules()
    target.parent.mkdir(parents=True, exist_ok=True)
    fields = (("path", "clips"), ("analysis_path", "analysis"), ("review_path", "reviews"), ("tactics_path", "tactics"),
              ("tactical_packet_path", "tactical-packets"), ("tactical_review_path", "tactical-reviews"))
    with tempfile.TemporaryDirectory(prefix=".named-plays-", dir=target.parent) as temporary:
        staging = Path(temporary) / "payload"
        (staging / "named-plays").mkdir(parents=True)
        seen_ids = set()
        for index, entry in enumerate(published["clips"]):
            cid = entry["clip_id"]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", cid) or cid in seen_ids or "named_play_path" in entry:
                raise ValueError("Unsafe or duplicate source entry")
            seen_ids.add(cid)
            for field, folder in fields:
                if field not in entry:
                    continue
                raw = read_bound(base, entry[field], folder, cid)
                destination = staging / entry[field]
                destination.parent.mkdir(exist_ok=True)
                with destination.open("xb") as stream:
                    stream.write(raw)
                if field == "path":
                    clip_bytes = raw
            clip = json.loads(clip_bytes)
            result = (recognizer(clip, hashlib.sha256(clip_bytes).hexdigest()) if extended
                      else recognizer(clip, hashlib.sha256(clip_bytes).hexdigest(), rules))
            distinct = []
            for c in result["candidates"]:
                identity = (clip["game"]["game_id"], c["pattern"], tuple(sorted(r["player_id"] for r in c["roles"].values())))
                timestamp = c["anchor"]["source_timestamp_ms"]
                if any(key == identity and abs(ts-timestamp) < rules.dedup_ms for key, ts in used):
                    continue
                distinct.append(c)
                used.append((identity, timestamp))
            result["candidates"] = distinct
            result["coverage"]["overlap_deduplicated"] = True
            entry["named_play_path"] = f"named-plays/{cid}.json"
            names = sorted({c["name"] for c in distinct})
            entry["named_play_names"] = names
            if names:
                entry["label"] = "具名戰術候選 " + " / ".join(names) + "｜" + entry["label"]
            with (staging / entry["named_play_path"]).open("xb") as stream:
                stream.write(encode(result))
            summaries.append({"clip_id": cid, "patterns": [c["pattern"] for c in distinct], "candidates": len(distinct)})
            if (index+1) % 100 == 0:
                print(json.dumps({"scanned_clips": index+1, "distinct_candidates": len(used)}), flush=True)
        # The first preview shows a detected pattern; original relative source order is otherwise retained.
        published["clips"].sort(key=lambda e: not bool(e["named_play_names"]))
        counts = {name: sum(row["patterns"].count(name) for row in summaries) for name in patterns}
        summary = {"version": version, "clips_scanned": len(summaries), "candidate_clips": sum(bool(r["candidates"]) for r in summaries),
                   "candidates_by_pattern": counts, "unmatched_clips": sum(not r["candidates"] for r in summaries),
                   "scope": "Existing viewer clips only; overlapping source-time detections deduplicated. Not a possession dataset or accuracy evaluation.",
                   "api_called": False, "trained_model": False, "independent_accuracy_verified": False}
        published["named_play_summary"] = summary
        with (staging / "manifest.json").open("xb") as stream:
            stream.write(encode(published))
        with (staging / "named-play-info.json").open("xb") as stream:
            stream.write(encode({**summary, "clips": summaries}))
        if target.exists():
            raise FileExistsError("Named-play output appeared during generation")
        staging.rename(target)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--extended", action="store_true", help="Use v2 action chains; excludes Elevator")
    args = parser.parse_args()
    print(json.dumps(build_collection(args.base_dir, args.output_dir, extended=args.extended)), flush=True)
