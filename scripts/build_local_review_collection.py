"""Publish saved conversation reviews with unchanged S1/S2 files, without an API call."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import shutil
import tempfile

from basketball_tactics.llm import ReviewService, validate_review


def build_collection(base_dir, reports_path, output_dir):
    base, target = Path(base_dir).resolve(strict=True), Path(output_dir).resolve()
    if target.exists():
        raise FileExistsError(f"Choose a new output directory: {target}")
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    service = ReviewService(base, manifest)
    reports = json.loads(Path(reports_path).read_text(encoding="utf-8"))["reports"]
    if not isinstance(reports, list) or not reports:
        raise ValueError("No saved reviews supplied")
    by_id = {}
    for report in reports:
        cid = report.get("clip_id")
        if not isinstance(cid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", cid) or cid in by_id:
            raise ValueError("Unsafe or duplicate review ID")
        packet, digest = service.packet(cid)  # Hash verification only; never analyze().
        origin = report.get("provenance", {})
        if (report.get("kind") != "saved_evidence_review" or report.get("schema_version") != "1.0.0"
                or origin.get("author") != "Codex" or origin.get("method") != "conversation_evidence_review"
                or origin.get("api_called") is not False or origin.get("semantic_accuracy_verified") is not False
                or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", origin.get("authored_date", ""))):
            raise ValueError("Invalid saved review provenance")
        if report.get("source") != {"input_clip_sha256": packet["source"]["input_clip_sha256"],
                                    "input_evidence_sha256": digest}:
            raise ValueError(f"Saved review source hashes differ: {cid}")
        validate_review(report["review"], packet)
        by_id[cid] = report
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".local-reviews-", dir=target.parent) as temporary:
        staging = Path(temporary) / "payload"
        for name in ("clips", "analysis", "reviews"):
            (staging / name).mkdir(parents=True, exist_ok=True)
        published = deepcopy(manifest)
        for entry in published["clips"]:
            cid = entry["clip_id"]
            if not isinstance(cid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", cid):
                raise ValueError("Unsafe clip ID")
            for field, folder in (("path", "clips"), ("analysis_path", "analysis")):
                if field not in entry:
                    continue
                relative = entry[field]
                source = (base / relative).resolve(strict=True)
                if relative != f"{folder}/{cid}.json" or not source.is_relative_to(base):
                    raise ValueError("Unsafe source path")
                with source.open("rb") as src, (staging / relative).open("xb") as dst:
                    shutil.copyfileobj(src, dst)
            entry.pop("review_path", None)
            if cid in by_id:
                entry["review_path"] = f"reviews/{cid}.json"
                with (staging / entry["review_path"]).open("x", encoding="utf-8", newline="\n") as stream:
                    json.dump(by_id[cid], stream, ensure_ascii=False, allow_nan=False, indent=2)
                    stream.write("\n")
        with (staging / "manifest.json").open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(published, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.write("\n")
        if target.exists():
            raise FileExistsError(f"Output appeared during export: {target}")
        staging.rename(target)
    return {"clips": len(manifest["clips"]), "saved_reviews": len(by_id), "api_called": False,
            "output_dir": str(target)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build_collection(args.base_dir, args.reports, args.output_dir), ensure_ascii=False))
