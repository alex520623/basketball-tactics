"""Create named-action evidence and publish cited conversation reviews; no API calls."""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from basketball_tactics.named_review import packet_container, prompt_for, validate_named_review
from basketball_tactics.tactical_review import digest, encode, read_bound
from scripts.build_tactical_review_collection import compile_review
from scripts.scan_more_games import RESOURCE_FIELDS, write_json


def prepare(base_dir, output_dir):
    base, target = Path(base_dir).resolve(strict=True), Path(output_dir).resolve()
    if target.exists():
        raise FileExistsError("Choose a new named evidence directory")
    manifest = json.loads((base/"manifest.json").read_text(encoding="utf-8"))
    target.mkdir(parents=True, exist_ok=False)
    index, examples = [], {}
    for entry in manifest["clips"]:
        if not entry.get("named_play_names"):
            continue
        cid = entry["clip_id"]
        clip_raw = read_bound(base, entry["path"], "clips", cid)
        named_raw = read_bound(base, entry["named_play_path"], "named-plays", cid)
        clip, named = json.loads(clip_raw), json.loads(named_raw)
        container = packet_container(clip, named, digest(clip_raw), digest(named_raw))
        raw = encode(container)
        write_json(target/"named-packets"/f"{cid}.json", container)
        candidates = []
        for packet in container["packets"]:
            file = target/"prompts"/f'{packet["candidate_id"]}.txt'
            file.parent.mkdir(exist_ok=True)
            text = prompt_for(packet)
            with file.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
            row = {"candidate_id": packet["candidate_id"], "pattern": packet["pattern"], "fingerprint": packet["fingerprint"],
                   "prompt_file": f"prompts/{file.name}", "prompt_characters": len(text)}
            candidates.append(row)
            examples.setdefault(packet["pattern"], {"clip_id": cid, **row})
        index.append({"clip_id": cid, "packet_file": f"named-packets/{cid}.json", "file_sha256": digest(raw), "candidates": candidates})
    result = {"schema_version": "1.0.0", "kind": "prepared_named_action_inputs", "base_dir": str(base),
              "base_manifest_sha256": digest((base/"manifest.json").read_bytes()), "clips": index,
              "first_example_per_pattern": examples, "api_called": False}
    write_json(target/"index.json", result)
    return {"clips": len(index), "candidates": sum(len(r["candidates"]) for r in index), "api_called": False}


def publish(base_dir, prepared_dir, authored_path, output_dir):
    base, prepared, target = Path(base_dir).resolve(strict=True), Path(prepared_dir).resolve(strict=True), Path(output_dir).resolve()
    if target.exists():
        raise FileExistsError("Choose a new named-review collection directory")
    manifest_raw = (base/"manifest.json").read_bytes()
    manifest = json.loads(manifest_raw)
    index = json.loads((prepared/"index.json").read_text(encoding="utf-8"))
    authored = json.loads(Path(authored_path).read_text(encoding="utf-8"))
    origin = authored.get("provenance", {})
    if (index["base_manifest_sha256"] != digest(manifest_raw) or authored.get("schema_version") != "1.0.0"
            or origin.get("author") != "Codex" or origin.get("method") != "conversation_llm_review"
            or origin.get("api_called") is not False or origin.get("semantic_accuracy_verified") is not False):
        raise ValueError("Named review provenance or source manifest differs")
    by_candidate = {r["candidate_id"]: r for r in authored["reviews"]}
    if not by_candidate or len(by_candidate) != len(authored["reviews"]):
        raise ValueError("Missing or duplicate authored named reviews")
    published, additions, used = deepcopy(manifest), {}, set()
    indexed = {r["clip_id"]: r for r in index["clips"]}
    # Validate every prepared packet and review before creating the destination.
    for entry in published["clips"]:
        cid = entry["clip_id"]
        if not entry.get("named_play_names"):
            continue
        clip_raw = read_bound(base, entry["path"], "clips", cid)
        named_raw = read_bound(base, entry["named_play_path"], "named-plays", cid)
        expected = packet_container(json.loads(clip_raw), json.loads(named_raw), digest(clip_raw), digest(named_raw))
        row = indexed[cid]
        prepared_raw = read_bound(prepared, row["packet_file"], "named-packets", cid)
        if digest(prepared_raw) != row["file_sha256"] or json.loads(prepared_raw) != expected:
            raise ValueError("Prepared named packet is stale or source-altered")
        reviews = []
        for packet in expected["packets"]:
            aid = packet["candidate_id"]
            if aid not in by_candidate:
                continue
            record = by_candidate[aid]
            review = compile_review(record, {**packet, "four_role_trajectory": packet["trajectory"]})
            validate_named_review(review, packet)
            reviews.append({"candidate_id": aid, "packet_fingerprint": packet["fingerprint"], "review": review})
            used.add(aid)
        entry["named_packet_path"] = f"named-packets/{cid}.json"
        additions[entry["named_packet_path"]] = prepared_raw
        if reviews:
            entry["named_review_path"] = f"named-reviews/{cid}.json"
            additions[entry["named_review_path"]] = encode({"schema_version": "1.0.0", "kind": "saved_named_action_reviews", "clip_id": cid,
                "source": {**expected["source"], "input_packets_sha256": digest(prepared_raw)}, "provenance": origin, "reviews": reviews})
    if used != set(by_candidate):
        raise ValueError("Authored named review references an unavailable candidate")
    target.mkdir(parents=True, exist_ok=False)
    preserved = 0
    for entry in manifest["clips"]:
        for field, folder in RESOURCE_FIELDS:
            if field not in entry:
                continue
            raw = read_bound(base, entry[field], folder, entry["clip_id"])
            destination = target/entry[field]
            destination.parent.mkdir(exist_ok=True)
            with destination.open("xb") as stream:
                stream.write(raw)
            preserved += 1
    for relative, raw in additions.items():
        destination = target/relative
        destination.parent.mkdir(exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(raw)
    summary = {"prepared_candidates": sum(len(r["candidates"]) for r in index["clips"]), "saved_reviews": len(used),
               "original_resources_preserved": preserved, "api_called": False, "semantic_accuracy_verified": False}
    published["named_llm_summary"] = summary
    write_json(target/"manifest.json", published)
    write_json(target/"named-review-info.json", summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--prepared-dir", type=Path)
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    if bool(args.prepared_dir) != bool(args.reviews):
        parser.error("--prepared-dir and --reviews are required together")
    result = publish(args.base_dir, args.prepared_dir, args.reviews, args.output_dir) if args.reviews else prepare(args.base_dir, args.output_dir)
    print(json.dumps(result), flush=True)
