"""Run the trajectory claim check over saved AI explanations.

Corpora:
  local   - Ollama reviews written by generate_local_reviews.py into OUT_DIR/ollama-reviews
  saved   - conversation-authored reviews in DATA_DIR/named-reviews

Writes OUT_DIR/claims.csv, OUT_DIR/summary.json and OUT_DIR/contradictions.md.

Usage:
  .venv/Scripts/python.exe tools/eval/run_claim_check.py DATA_DIR OUT_DIR
"""
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import sys

from basketball_tactics import claim_check as cc

FIELDS = ["corpus", "candidate_id", "pattern", "section", "type", "verdict", "players", "frames", "frame_scope",
          "min_distance_ft", "distance_change_ft", "max_displacement_ft", "baseline_rate", "sentence"]


def load_packets(data_dir):
    packets = {}
    for path in sorted((data_dir / "named-packets").glob("*.json")):
        for packet in json.loads(path.read_text(encoding="utf-8"))["packets"]:
            packets[packet["candidate_id"]] = packet
    return packets


def corpora(data_dir, out_dir):
    for path in sorted((out_dir / "ollama-reviews").glob("*.json")):
        result = json.loads(path.read_text(encoding="utf-8"))
        mismatches = result.get("evaluation", {}).get("mismatches", {})
        yield "local", result["reply"]["binding"]["candidate_id"], result["reply"]["review"], len(mismatches)
    for path in sorted((data_dir / "named-reviews").glob("*.json")):
        for row in json.loads(path.read_text(encoding="utf-8"))["reviews"]:
            yield "saved", row["candidate_id"], row["review"], None


def sensitivity(rows, packets):
    """Near-claim outcomes when the contradiction distance changes; the support distance stays fixed."""
    out = {}
    for far in (8.0, 10.0, 15.0):
        counts = Counter()
        for row in rows:
            if row["type"] == "near" and "min_distance_ft" in row:
                d = row["min_distance_ft"]
                counts[(row["corpus"], "supported" if d <= cc.NEAR_FT else "contradicted" if d > far else "borderline")] += 1
        out[f"far_{far:g}ft"] = {f"{c}:{v}": n for (c, v), n in sorted(counts.items())}
    return out


def main(data_dir, out_dir):
    data_dir, out_dir = Path(data_dir).resolve(), Path(out_dir).resolve()
    packets = load_packets(data_dir)
    rows, reviews, validator = [], Counter(), defaultdict(int)
    for corpus, candidate_id, review, mismatch_fields in corpora(data_dir, out_dir):
        packet = packets[candidate_id]
        reviews[corpus] += 1
        if mismatch_fields is not None:
            validator[corpus] += mismatch_fields
        names = {p["player_id"]: p["last_name"] for p in packet["players"]}
        for row in cc.check_review(review, packet):
            if row.get("players"):
                row["players"] = [names.get(pid, pid) for pid in row["players"]]
            rows.append({"corpus": corpus, "candidate_id": candidate_id, "pattern": packet["pattern"], **row})

    with (out_dir / "claims.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "players": ";".join(row.get("players") or []), "frames": ";".join(map(str, row.get("frames", [])))})

    discrimination = {}
    for key in sorted({(r["corpus"], r["type"]) for r in rows if "baseline_rate" in r}):
        scored = [r for r in rows if (r["corpus"], r["type"]) == key and r.get("baseline_rate") is not None]
        if scored:
            discrimination[f"{key[0]}:{key[1]}"] = {
                "claims": len(scored),
                "supported_rate": round(sum(r["verdict"] == "supported" for r in scored) / len(scored), 3),
                "mean_baseline_rate": round(sum(r["baseline_rate"] for r in scored) / len(scored), 3),
            }
    by_type = defaultdict(Counter)
    for row in rows:
        by_type[f'{row["corpus"]}:{row["type"]}'][row["verdict"]] += 1
    sentences = Counter((row["corpus"], row["candidate_id"], row["section"], row["sentence"]) for row in rows)
    summary = {
        "rules": {"near_ft": cc.NEAR_FT, "far_ft": cc.FAR_FT, "separation_ft": cc.SEPARATION_FT,
                  "move_ft": cc.MOVE_FT, "still_ft": cc.STILL_FT, "window_s": cc.WINDOW_S, "move_window_s": cc.MOVE_WINDOW_S},
        "reviews": dict(reviews),
        "sentences": dict(Counter(corpus for corpus, *_ in sentences)),
        "existing_validator_flagged_fields": dict(validator),
        "claims": {key: dict(value) for key, value in sorted(by_type.items())},
        "support_vs_baseline": discrimination,
        "near_sensitivity": sensitivity(rows, packets),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")

    lines = ["# 矛盾與過度斷言案例", "", "由 `tools/eval/run_claim_check.py` 產生。每列附原句，供核對解析是否正確。", ""]
    for verdict in ("contradicted", "overclaim", "borderline"):
        hits = [r for r in rows if r["verdict"] == verdict]
        lines += [f"## {verdict}（{len(hits)}）", ""]
        for r in hits:
            metric = next((f"{k}={r[k]}" for k in ("min_distance_ft", "distance_change_ft", "max_displacement_ft") if k in r), "")
            lines.append(f'- [{r["corpus"]}] {r["candidate_id"]} · {r["section"]} · {r["type"]} {metric} '
                         f'· players={",".join(r.get("players") or [])} · frames={r.get("frames")}（{r.get("frame_scope")}）')
            lines.append(f'  > {r["sentence"]}')
        lines.append("")
    (out_dir / "contradictions.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:3])
