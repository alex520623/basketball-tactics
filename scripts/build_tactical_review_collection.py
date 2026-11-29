"""Publish source-bound conversation reviews without invoking a model or overwriting output."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import tempfile

from basketball_tactics.tactical_review import SECTIONS, digest, encode, packet_container, read_bound, validate_review


def compile_review(authored, packet):
    if authored["packet_fingerprint"] != packet["fingerprint"]:
        raise ValueError("Authored review is bound to a different evidence packet")
    review = {k: authored[k] for k in ("candidate_id", "assessment", "summary", "limitations")}
    for section in SECTIONS:
        review[section] = []
        for item in authored[section]:
            keys = item["measurements"]
            refs = [f'{packet["candidate_id"]}-f{i:05d}' for i in item["frames"]]
            refs += [packet["measurements"][k]["evidence_id"] for k in keys]
            value = {"text": item["text"], "evidence_ids": list(dict.fromkeys(refs)), "measurement_keys": keys}
            if section == "conditional_suggestions":
                value["condition"] = item["condition"]
            review[section].append(value)
    return validate_review(review, packet)


def build_collection(base_dir, packets_dir, reports_path, output_dir):
    base, prepared, target = Path(base_dir).resolve(strict=True), Path(packets_dir).resolve(strict=True), Path(output_dir).resolve()
    if target.exists():
        raise FileExistsError("Choose a new output directory")
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    index = json.loads((prepared / "index.json").read_text(encoding="utf-8"))
    knowledge_bytes = (prepared / "knowledge.json").read_bytes()
    knowledge_sha = digest(knowledge_bytes)
    authored = json.loads(Path(reports_path).read_text(encoding="utf-8"))
    provenance = authored.get("provenance", {})
    if (authored.get("schema_version") != "1.0.0" or authored.get("knowledge_sha256") != knowledge_sha
            or index.get("knowledge_sha256") != knowledge_sha or provenance.get("author") != "Codex"
            or provenance.get("method") != "conversation_llm_review" or provenance.get("api_called") is not False
            or provenance.get("semantic_accuracy_verified") is not False
            or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", provenance.get("authored_date", ""))):
        raise ValueError("Review provenance or knowledge fingerprint differs")
    by_candidate = {r["candidate_id"]: r for r in authored["reviews"]}
    if not by_candidate or len(by_candidate) != len(authored["reviews"]):
        raise ValueError("Empty or duplicate authored reviews")
    indexed = {r["clip_id"]: r for r in index["clips"]}
    if len(indexed) != len(index["clips"]):
        raise ValueError("Duplicate packet clip ID")
    used, used_clips, assessments = set(), set(), {}
    published = deepcopy(manifest)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".tactical-reviews-", dir=target.parent) as temporary:
        staging = Path(temporary) / "payload"
        staging.mkdir()
        for entry in published["clips"]:
            cid = entry["clip_id"]
            if not isinstance(cid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", cid) or any(k in entry for k in ("tactical_packet_path", "tactical_review_path")):
                raise ValueError("Unsafe clip ID or previously published tactical reviews")
            raw_sources = {}
            for field, folder in (("path", "clips"), ("analysis_path", "analysis"), ("review_path", "reviews"), ("tactics_path", "tactics")):
                if field not in entry:
                    continue
                raw = read_bound(base, entry[field], folder, cid)
                raw_sources[field] = raw
                destination = staging / entry[field]
                destination.parent.mkdir(exist_ok=True)
                with destination.open("xb") as stream:
                    stream.write(raw)
            if "tactics_path" not in raw_sources:
                continue
            clip, tactics = json.loads(raw_sources["path"]), json.loads(raw_sources["tactics_path"])
            if not tactics["candidates"]:
                continue
            indexed_clip = indexed[cid]
            if indexed_clip["packet_file"] != f"{cid}.json":
                raise ValueError("Unsafe packet path")
            packet_file = (prepared / indexed_clip["packet_file"]).resolve(strict=True)
            if not packet_file.is_relative_to(prepared) or packet_file.stat().st_size > 10 * 1024 * 1024:
                raise ValueError("Unsafe or oversized packet file")
            packet_bytes = packet_file.read_bytes()
            container = json.loads(packet_bytes)
            regenerated = packet_container(clip, tactics, digest(raw_sources["path"]), digest(raw_sources["tactics_path"]), json.loads(knowledge_bytes), knowledge_sha)
            if (digest(packet_bytes) != indexed_clip["file_sha256"] or container != regenerated
                    or indexed_clip["candidates"] != [{"candidate_id": p["candidate_id"], "fingerprint": p["fingerprint"]} for p in container["packets"]]):
                raise ValueError("Prepared packet is stale or differs from tracking")
            reviews = []
            for packet in container["packets"]:
                candidate_id = packet["candidate_id"]
                if candidate_id in used:
                    raise ValueError("Duplicate candidate")
                review = compile_review(by_candidate[candidate_id], packet)
                reviews.append({"packet_fingerprint": packet["fingerprint"], "review": review})
                used.add(candidate_id)
                assessments[review["assessment"]] = assessments.get(review["assessment"], 0) + 1
            used_clips.add(cid)
            report = {"schema_version": "1.0.0", "kind": "saved_tactical_reviews", "clip_id": cid,
                      "source": {**container["source"], "input_packets_sha256": digest(packet_bytes)},
                      "provenance": provenance, "reviews": reviews}
            for field, folder, raw in (("tactical_packet_path", "tactical-packets", packet_bytes), ("tactical_review_path", "tactical-reviews", encode(report))):
                entry[field] = f"{folder}/{cid}.json"
                (staging / folder).mkdir(exist_ok=True)
                with (staging / entry[field]).open("xb") as stream:
                    stream.write(raw)
        if used != set(by_candidate) or used_clips != set(indexed):
            raise ValueError("Reviews or prepared packets do not cover exactly the candidate set")
        with (staging / "manifest.json").open("xb") as stream:
            stream.write(encode(published))
        if target.exists():
            raise FileExistsError("Output appeared while publishing")
        staging.rename(target)
    return {"clips": len(published["clips"]), "tactical_review_clips": len(used_clips), "reviews": len(used),
            "assessments": assessments, "api_called": False, "output_dir": str(target)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--packets-dir", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build_collection(args.base_dir, args.packets_dir, args.reports, args.output_dir)))
