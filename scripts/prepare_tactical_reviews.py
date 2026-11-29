"""Prepare real evidence packets for conversation review; no API, no overwrite."""

import argparse
import json
from pathlib import Path
import tempfile

from basketball_tactics.tactical_review import digest, encode, packet_container, read_bound


def prepare(base_dir, knowledge_path, output_dir):
    base, target = Path(base_dir).resolve(strict=True), Path(output_dir).resolve()
    if target.exists():
        raise FileExistsError("Choose a new evidence packet directory")
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    knowledge_bytes = Path(knowledge_path).read_bytes()
    knowledge = json.loads(knowledge_bytes)
    index = []
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".tactical-inputs-", dir=target.parent) as temporary:
        staging = Path(temporary) / "payload"
        staging.mkdir()
        for entry in manifest["clips"]:
            if not entry.get("tactics_path"):
                continue
            cid = entry["clip_id"]
            raw_clip = read_bound(base, entry["path"], "clips", cid)
            raw_tactics = read_bound(base, entry["tactics_path"], "tactics", cid)
            clip, tactics = json.loads(raw_clip), json.loads(raw_tactics)
            if not tactics["candidates"]:
                continue
            container = packet_container(clip, tactics, digest(raw_clip), digest(raw_tactics), knowledge, digest(knowledge_bytes))
            raw = encode(container)
            with (staging / f"{cid}.json").open("xb") as stream:
                stream.write(raw)
            index.append({"clip_id": cid, "packet_file": f"{cid}.json", "file_sha256": digest(raw),
                          "candidates": [{"candidate_id": p["candidate_id"], "fingerprint": p["fingerprint"]} for p in container["packets"]]})
        with (staging / "index.json").open("xb") as stream:
            stream.write(encode({"knowledge_sha256": digest(knowledge_bytes), "clips": index}))
        with (staging / "knowledge.json").open("xb") as stream:
            stream.write(knowledge_bytes)
        if target.exists():
            raise FileExistsError("Packet directory appeared during preparation")
        staging.rename(target)
    return {"clips": len(index), "candidates": sum(len(r["candidates"]) for r in index), "api_called": False, "output_dir": str(target)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--knowledge", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.base_dir, args.knowledge, args.output_dir)))
