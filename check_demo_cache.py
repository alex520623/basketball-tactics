"""Check that every demo candidate's two shortcut answers come from the local review cache.

Never runs the model: Ollama is asked only for the model list, and a cache miss is reported
instead of being generated. Run from the repository or from the Mac bundle:
  PYTHONPATH=src python check_demo_cache.py [DATA_DIR]
"""
import json
from pathlib import Path
import sys

from basketball_tactics.llm import ReviewError
from basketball_tactics.local_llm import LocalReviewService, ollama_request

QUESTIONS = ("解釋這段戰術", "防守可以怎麼應對")


class CacheMiss(Exception):
    pass


def tags_only(path, payload=None):
    if payload is not None:
        raise CacheMiss
    return ollama_request(path)


def main(data_dir="outputs/demo-library"):
    data_dir = Path(data_dir)
    manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    service = LocalReviewService(data_dir, manifest, transport=tags_only)
    hits, misses = 0, []
    for entry in manifest["clips"]:
        if not entry.get("named_packet_path"):
            continue
        packets = json.loads((data_dir / entry["named_packet_path"]).read_text(encoding="utf-8"))["packets"]
        for packet in packets:
            for question in QUESTIONS:
                binding = {"clip_id": entry["clip_id"], "candidate_id": packet["candidate_id"]}
                try:
                    request = service.request(**binding, question=question)
                    service.analyze(**binding, question=question, request_id=request["request_id"])
                    hits += 1
                except CacheMiss:
                    misses.append(f'{packet["candidate_id"]} {question}')
                except ReviewError as exc:
                    print(f"無法檢查：{exc}")
                    return 2
    print(f"快取命中 {hits} 筆，缺少 {len(misses)} 筆。")
    for miss in misses:
        print("  缺少：" + miss)
    return 1 if misses else 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
