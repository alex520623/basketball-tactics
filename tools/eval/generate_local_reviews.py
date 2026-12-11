"""Generate one local Ollama review per named-play candidate for the claim check.

Uses the product path (LocalReviewService, current prompt, default question)
with a separate cache folder, so the app's own cache is not touched.

Usage:
  .venv/Scripts/python.exe tools/eval/generate_local_reviews.py DATA_DIR OUT_DIR
"""
import json
from pathlib import Path
import sys
import time

from basketball_tactics.llm import ReviewError
from basketball_tactics.local_llm import MODEL, PROMPT_VERSION, LocalReviewService


def main(data_dir, out_dir):
    data_dir, out_dir = Path(data_dir).resolve(), Path(out_dir).resolve()
    manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    service = LocalReviewService(data_dir, manifest, cache_dir=out_dir / "ollama-reviews")
    log = []
    for entry in manifest["clips"]:
        if not entry.get("named_packet_path"):
            continue
        packets = json.loads((data_dir / entry["named_packet_path"]).read_text(encoding="utf-8"))["packets"]
        for packet in packets:
            binding = {"clip_id": entry["clip_id"], "candidate_id": packet["candidate_id"]}
            started = time.time()
            try:
                request = service.request(**binding)
                result = service.analyze(**binding, question="", request_id=request["request_id"])
                row = {**binding, "status": "ok", "cached": result["cached"], "created_at": result["created_at"]}
            except ReviewError as exc:
                row = {**binding, "status": "error", "code": exc.code if hasattr(exc, "code") else None, "message": str(exc)}
            row["seconds"] = round(time.time() - started, 1)
            log.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    (out_dir / "generation-log.json").write_text(json.dumps(
        {"model": MODEL, "prompt_version": PROMPT_VERSION, "question": "default", "runs": log},
        ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:3])
