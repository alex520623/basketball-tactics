"""Generate one local Ollama review per named-play candidate and question.

Uses the product path (LocalReviewService, current prompt). By default the
question is the default prompt question and the cache is OUT_DIR/ollama-reviews,
so the app's own cache is not touched. --cache-dir and --question let the same
path pre-generate the answers the page's shortcut buttons request.

Usage:
  .venv/Scripts/python.exe tools/eval/generate_local_reviews.py DATA_DIR OUT_DIR [--cache-dir DIR] [--question TEXT ...]
"""
import argparse
import json
from pathlib import Path
import time

from basketball_tactics.llm import ReviewError
from basketball_tactics.local_llm import MODEL, PROMPT_VERSION, LocalReviewService


def main(data_dir, out_dir, cache_dir=None, questions=("",)):
    data_dir, out_dir = Path(data_dir).resolve(), Path(out_dir).resolve()
    manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    service = LocalReviewService(data_dir, manifest, cache_dir=Path(cache_dir) if cache_dir else out_dir / "ollama-reviews")
    log = []
    for entry in manifest["clips"]:
        if not entry.get("named_packet_path"):
            continue
        packets = json.loads((data_dir / entry["named_packet_path"]).read_text(encoding="utf-8"))["packets"]
        jobs = [(packet, question) for packet in packets for question in questions]
        for packet, question in jobs:
            binding = {"clip_id": entry["clip_id"], "candidate_id": packet["candidate_id"]}
            started = time.time()
            try:
                request = service.request(**binding, question=question)
                result = service.analyze(**binding, question=question, request_id=request["request_id"])
                row = {**binding, "question": question or "default", "status": "ok", "cached": result["cached"],
                       "created_at": result["created_at"], "request_id": request["request_id"]}
            except ReviewError as exc:
                row = {**binding, "question": question or "default", "status": "error", "code": exc.code if hasattr(exc, "code") else None, "message": str(exc)}
            row["seconds"] = round(time.time() - started, 1)
            log.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "generation-log.json").write_text(json.dumps(
        {"model": MODEL, "prompt_version": PROMPT_VERSION, "questions": [q or "default" for q in questions],
         "cache_dir": str(service.cache_dir), "runs": log}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("data_dir")
    parser.add_argument("out_dir")
    parser.add_argument("--cache-dir")
    parser.add_argument("--question", action="append")
    args = parser.parse_args()
    main(args.data_dir, args.out_dir, args.cache_dir, tuple(args.question or [""]))
