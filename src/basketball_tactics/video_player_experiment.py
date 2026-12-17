"""I10B1: isolated image-size experiment on three already acquired video clips.

No publishing, new video download, LLM, manual labels or inferred court-ball data.
No source/weight changes in the legacy project. Comparisons are proxy metrics only.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter
import json
import math
import os
from pathlib import Path
import statistics
import time

from basketball_tactics.video_pipeline import sha256_file, run_command, option_present
from basketball_tactics.video_quality import (
    _read_valid_i3, calibration_screen, screen_tracking, observation_summary, require,
)
from basketball_tactics.video_tracking_export import (
    RAW_FILENAMES, find_raw_dir, load_json, write_json, tracking_from_raw,
)
from basketball_tactics.web_import import verify_result

LIMITS = {"min_inliers": 6, "max_reproj_cm": 60.0, "max_propagation_ms": 200}


def cli_imgsz_default(path):
    """Read a literal declared CLI default; never import/execute legacy source."""
    if not path.is_file():
        return None
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "add_argument" or not any(
            isinstance(a, ast.Constant) and a.value == "--imgsz" for a in node.args
        ):
            continue
        for kw in node.keywords:
            if kw.arg == "default" and isinstance(kw.value, ast.Constant):
                value = kw.value.value
                return value if type(value) is int and value > 0 else None
    return None


def choose_imgsz(default):
    # Higher resolution only when useful/testing within bounded memory. If the
    # installed default is already large, compare a lower-cost setting instead.
    return 1280 if default is None or default < 1280 else 1536 if default < 1536 else 960


def detection_summary(detections, n):
    require(isinstance(detections, list) and len(detections) == n, "detection frame count mismatch")
    counts, scores = [], []
    for i, record in enumerate(detections):
        require(isinstance(record, dict) and str(record.get("frame")) == str(i), "detection frame mismatch")
        boxes = record.get("persons")
        require(isinstance(boxes, list), "missing person detections")
        counts.append(len(boxes))
        for box in boxes:
            require(isinstance(box, list) and len(box) == 5 and
                    all(type(x) in (int, float) and math.isfinite(x) for x in box)
                    and 0 <= box[4] <= 1, "invalid person box/score")
            scores.append(box[4])
    return {
        "person_boxes": sum(counts), "frames_with_person_boxes": sum(c > 0 for c in counts),
        "mean_person_boxes": round(sum(counts)/n, 6),
        "median_person_confidence": statistics.median(scores) if scores else None,
        "box_counts_at_score_threshold": {str(x): sum(s >= x for s in scores) for x in (0.2, 0.3, 0.5, 0.7)},
    }, counts


def tracking_proxies(frames):
    result = observation_summary(frames)
    by_team = Counter()
    speeds = []
    prev = {}
    long_empty, current_empty = 0, 0
    both, gt10, gt5 = 0, 0, 0
    for f in frames:
        groups = Counter(p["team_id"] for p in f["players"])
        by_team.update(groups)
        both += groups["A"] > 0 and groups["B"] > 0
        gt10 += len(f["players"]) > 10
        gt5 += max(groups.values(), default=0) > 5
        current_empty = 0 if f["players"] else current_empty + 1
        long_empty = max(long_empty, current_empty)
        for p in f["players"]:
            old = prev.get(p["player_id"])
            if old and old[0] == f["frame_index"] - 1 and not p["break_before"]:
                dt = (f["t_ms"] - old[1]) / 1000
                require(dt > 0, "non-increasing time")
                speeds.append(math.hypot(p["x"] - old[2], p["y"] - old[3]) / dt)
            prev[p["player_id"]] = (f["frame_index"], f["t_ms"], p["x"], p["y"])
    ordered = sorted(speeds)
    p95 = ordered[math.ceil(.95 * len(ordered)) - 1] if ordered else None
    result.update({
        "team_observations": {team: by_team[team] for team in ("A", "B")},
        "frames_with_both_clusters": both, "frames_over_10": gt10, "frames_any_cluster_over_5": gt5,
        "longest_empty_run_frames": long_empty,
        "continuous_steps": len(speeds), "continuous_speed_p95_ft_s": round(p95, 4) if p95 is not None else None,
        "continuous_steps_over_30_ft_s": sum(s > 30 for s in speeds),
        "continuous_steps_over_30_fraction": round(sum(s > 30 for s in speeds)/len(speeds), 6) if speeds else None,
    })
    return result


def model_summary(raw):
    a = load_json(raw / "analysis.json")
    roles = Counter(str(t.get("role")) for t in a["tracks"])
    return {"nbacv_version": a.get("nbacv_version"), "models": a.get("models"),
            "raw_track_count": len(a["tracks"]), "raw_tracks_by_role": dict(roles),
            "runtime_s_reported": a.get("runtime_s")}


def assess(raw, tracking, rows, screened):
    ds, counts = detection_summary(load_json(raw/"detections.json"), len(rows))
    return {
        "detections": ds, "raw": tracking_proxies(tracking["frames"]),
        "screened": tracking_proxies(screened["frames"]),
        "calibration_accepted_frames": sum(r["accepted"] for r in rows),
        "calibration_rejection_reasons": dict(Counter(reason for r in rows for reason in r["reasons"])),
        "legacy": model_summary(raw),
    }, [{"frame_index": i, "t_ms": f["t_ms"], "raw_person_boxes": counts[i],
         "raw_court_players": len(f["players"]), "screened_players": len(g["players"]),
         "calibration_accepted": r["accepted"]}
        for i, (f,g,r) in enumerate(zip(tracking["frames"], screened["frames"], rows, strict=True))]


def load_seed(root):
    receipt, entry = verify_result(root)
    i3 = Path(receipt["i3_run"]).resolve(strict=True)
    outer, inner, raw, tracking = _read_valid_i3(i3)
    require(receipt["video_sha256"] == outer["video_sha256"] and receipt["source"] == outer["source"]
            and receipt["baseline_clip_sha256"] == outer["clip_sha256"], "seed source mismatch")
    video = Path(inner["video"]).resolve(strict=True)
    require(video.is_file() and sha256_file(video) == outer["video_sha256"], "cached video missing/changed")
    require(not inner.get("is_synthetic"), "real clips only")
    report = load_json(root/"screened/quality_report.json")
    require(all(report["policy"].get(k) == v for k,v in LIMITS.items()), "screen policy differs")
    scan = load_json(root/"scene/scene_scan.json")
    require(scan["video_sha256"] == outer["video_sha256"] and
            scan["frame_count"] == len(tracking["frames"]) and
            scan["candidate_frame_indices"] == report["candidate_cut_indices"], "scene scan mismatch")
    cuts = scan["candidate_frame_indices"]
    timestamps = [f["t_ms"] for f in tracking["frames"]]
    rows = calibration_screen(load_json(raw/"calib.json"), timestamps, cuts, **LIMITS)
    reconstructed, _ = screen_tracking(tracking, rows, set(cuts))
    screened = load_json(root/"screened/candidate_tracking.json")
    require(reconstructed == screened, "frozen baseline cannot be reconstructed with unchanged screening")
    cmd = list(inner["commands"]["nbacv"])
    expected = [inner["nbacv"], inner["video"], "--out",
                str(Path(inner["output_dir"])/"tracker_raw"), "--skip-jersey"]
    # Compare the recorded paths as paths (separator spelling may vary).
    require(len(cmd) == 5 and Path(cmd[0]) == Path(expected[0]) and Path(cmd[1]) == Path(expected[1])
            and cmd[2] == "--out" and Path(cmd[3]) == Path(expected[3]) and cmd[4] == "--skip-jersey",
            "baseline used unsupported command options; stop rather than changing other factors")
    return {"root": root, "receipt": receipt, "entry": entry, "outer": outer, "inner": inner,
            "video": video, "raw": raw, "tracking": tracking, "screened": screened,
            "rows": rows, "cuts": cuts, "timestamps": timestamps}


def run_candidate(seed, work, evidence, imgsz, timeout):
    inner, outer = seed["inner"], seed["outer"]
    work.mkdir(parents=True, exist_ok=False)
    evidence.mkdir(parents=True, exist_ok=False)
    exe = Path(inner["nbacv"]).resolve(strict=True)
    legacy = Path(inner["legacy_root"]).resolve(strict=True)
    require(not work.resolve().is_relative_to(legacy), "candidate directory must be outside legacy project")
    command = [str(exe), str(seed["video"]), "--out", str(work/"tracker_raw"), "--skip-jersey"]
    if imgsz is not None:
        command += ["--imgsz", str(imgsz)]
    write_json(evidence/"command.json", {"argv": command, "video_sha256": outer["video_sha256"],
                "screen": LIMITS, "imgsz": imgsz, "source_video_start_ms": seed["tracking"]["video_start_ms"],
                "scene_cut_indices": seed["cuts"], "accuracy_validated": False})
    started = time.monotonic()
    run_command(command, evidence/"nbacv.log", cwd=legacy, timeout=timeout)
    elapsed = round(time.monotonic() - started, 3)
    raw = find_raw_dir(work/"tracker_raw")
    require(sha256_file(seed["video"]) == outer["video_sha256"], "source video changed during candidate")
    meta = model_summary(raw)
    baseline_meta = model_summary(seed["raw"])
    require(meta["models"] == baseline_meta["models"] and meta["nbacv_version"] == baseline_meta["nbacv_version"],
            "legacy model/version metadata changed; resolution comparison not controlled")
    # Preserve raw detector evidence even if the exporter rejects all court observations.
    det, det_counts = detection_summary(load_json(raw/"detections.json"), len(seed["timestamps"]))
    write_json(evidence/"detector_only.json", {"summary": det, "persons_per_frame": det_counts})
    tracking, qa = tracking_from_raw(raw, seed["timestamps"], clip_id=inner["clip_id"],
                                   source_video=seed["tracking"]["source_video"], team0_id=inner["team0_id"])
    tracking["video_start_ms"] = seed["tracking"]["video_start_ms"]
    rows = calibration_screen(load_json(raw/"calib.json"), seed["timestamps"], seed["cuts"], **LIMITS)
    screened, _ = screen_tracking(tracking, rows, set(seed["cuts"]))
    metrics, per_frame = assess(raw, tracking, rows, screened)
    write_json(evidence/"candidate_tracking.json", screened)
    write_json(evidence/"tracking_qa.json", qa)
    write_json(evidence/"per_frame.json", per_frame)
    write_json(evidence/"metrics.json", metrics)
    write_json(evidence/"run_receipt.json", {"status": "completed", "accuracy_validated": False,
               "elapsed_seconds": elapsed, "raw_file_sha256": {name: sha256_file(raw/name) for name in RAW_FILENAMES},
               "candidate_tracking_sha256": sha256_file(evidence/"candidate_tracking.json"),
               "raw_location": str(raw), "published": False})
    return metrics


def delta(baseline, candidate):
    b,c = baseline["screened"], candidate["screened"]
    keys = ("player_observations", "frames_with_players", "empty_player_frames",
            "frames_with_both_clusters", "unique_track_ids", "track_breaks",
            "frames_over_10", "frames_any_cluster_over_5", "longest_empty_run_frames")
    return {**{k: c[k] - b[k] for k in keys},
            "person_boxes": candidate["detections"]["person_boxes"] - baseline["detections"]["person_boxes"],
            "accepted_calibration_frames": candidate["calibration_accepted_frames"] - baseline["calibration_accepted_frames"]}


def experiment(seeds, out, work, *, imgsz=None, timeout=1800):
    require(len(seeds) == 3, "two Shorts and one landscape segment required")
    require(type(timeout) is int and timeout > 0, "timeout must be positive")
    out, work = Path(out).resolve(), Path(work).resolve()
    require(not out.exists() and not work.exists() and not out.is_relative_to(work)
            and not work.is_relative_to(out), "new independent evidence/work directories required")
    seeds = [load_seed(Path(p).resolve(strict=True)) for p in seeds]
    require(len({s["outer"]["video_sha256"] for s in seeds}) == 3, "duplicate seed video")
    require(all(s["receipt"]["media"]["width"] < s["receipt"]["media"]["height"] for s in seeds[:2])
            and seeds[2]["receipt"]["media"]["width"] > seeds[2]["receipt"]["media"]["height"],
            "expected two portrait clips followed by one landscape clip")
    legacy = Path(seeds[0]["inner"]["legacy_root"]).resolve(strict=True)
    exe = Path(seeds[0]["inner"]["nbacv"]).resolve(strict=True)
    require(all(Path(s["inner"]["legacy_root"]).resolve() == legacy and
                Path(s["inner"]["nbacv"]).resolve() == exe for s in seeds), "legacy executable differs between seeds")
    require(not out.is_relative_to(legacy) and not work.is_relative_to(legacy), "output inside legacy project")
    out.mkdir(parents=True, exist_ok=False)
    work.mkdir(parents=True, exist_ok=False)

    # Block common model hub network access; this is not a general network firewall.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    # Do not pass live analysis credentials into the legacy inference subprocess.
    for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEYS"):
        os.environ.pop(k, None)
    run_command([exe, "--help"], out/"nbacv_help.log", cwd=legacy, timeout=120)
    require(option_present((out/"nbacv_help.log").read_text(encoding="utf-8", errors="replace"), "--imgsz"),
            "installed nbacv has no --imgsz option")
    default = cli_imgsz_default(legacy/"src/nbacv/cli.py")
    size = choose_imgsz(default) if imgsz is None else imgsz
    require(type(size) is int and 640 <= size <= 1536 and size % 32 == 0 and size != default,
            "choose a multiple of 32 in 640..1536 different from current literal default")
    sources = legacy/"src/nbacv"
    source_hashes = {p.name: sha256_file(p) for p in sorted(sources.glob("*.py"))}
    report = {"phase": "I10B1", "status": "running", "accuracy_validated": False,
              "classification": "engineering_proxies_only_no_ground_truth",
              "live_llm_calls": 0, "new_video_downloads": 0, "published": False,
              "installed_cli_literal_default": default, "candidate_imgsz": size,
              "baseline_imgsz": "historical omitted CLI option; exact effective size not in receipt",
              "legacy_source_sha256": source_hashes, "screen_policy": LIMITS,
              "runs": [], "warnings": [
                  "Person boxes may include spectators/referees; confidence is not accuracy.",
                  "Anonymous team and track labels can permute/change; no ID or team accuracy claim.",
                  "Coverage, calibration and motion flags are proxies, not precision/recall or position error.",
                  "Legacy/model metadata checks do not prove identical historical weight bytes.",
                  "Only the landscape clip has a fresh default-config control. No automatic adoption.",
              ]}
    def persist():
        path = out/"comparison.json"
        tmp = out/"comparison.tmp"
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
        tmp.replace(path)
    persist()
    for index, seed in enumerate(seeds, 1):
        key = f"clip_{index}"
        base_dir = out/key/"baseline"
        base_dir.mkdir(parents=True, exist_ok=False)
        b, per_frame = assess(seed["raw"], seed["tracking"], seed["rows"], seed["screened"])
        write_json(base_dir/"metrics.json", b)
        write_json(base_dir/"per_frame.json", per_frame)
        write_json(base_dir/"import_manifest.json", seed["receipt"])
        write_json(base_dir/"i2_manifest.json", seed["inner"])
        item = {"clip_id": seed["entry"]["clip_id"], "video_sha256": seed["outer"]["video_sha256"],
                "orientation": seed["receipt"]["media"]["orientation_from_encoded_dimensions"],
                "baseline": b, "variants": []}
        report["runs"].append(item)
        persist()
        variants = [("default_control", None), (f"imgsz_{size}", size)] if index == 3 else [(f"imgsz_{size}", size)]
        for name, value in variants:
            print(f"[I10B1] {key} {name} started (local inference only)", flush=True)
            try:
                metrics = run_candidate(seed, work/key/name, out/key/name, value, timeout)
                item["variants"].append({"name": name, "status": "completed", "metrics": metrics,
                                        "delta_vs_historical_baseline": delta(b, metrics)})
                print(f"[I10B1] {key} {name} completed", flush=True)
            except Exception as exc:
                item["variants"].append({"name": name, "status": "failed",
                                        "error": f"{type(exc).__name__}: {exc}"})
                print(f"[I10B1] {key} {name} failed: {exc}", flush=True)
            persist()
        if index == 3 and len(item["variants"]) == 2 and all(v["status"] == "completed" for v in item["variants"]):
            control, candidate = item["variants"]
            item["candidate_delta_vs_fresh_default"] = delta(control["metrics"], candidate["metrics"])
    report["status"] = "completed" if all(v["status"] == "completed" for r in report["runs"] for v in r["variants"]) else "incomplete"
    persist()
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", type=Path, action="append", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--imgsz", type=int)
    p.add_argument("--timeout", type=int, default=1800)
    a = p.parse_args(argv)
    try:
        r = experiment(a.seed, a.out, a.work, imgsz=a.imgsz, timeout=a.timeout)
    except Exception as exc:
        p.exit(1, f"I10B1 failed: {type(exc).__name__}: {exc}\n")
    return 0 if r["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
