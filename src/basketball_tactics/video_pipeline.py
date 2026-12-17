"""Phase I2: local MP4 -> separate legacy nbacv -> tracking JSON -> COURTSIDE.

Uses the existing nbacv executable in its own environment; no model or
dependency installation, no network video ingestion, no S2/S3 analysis.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import time

from basketball_tactics.video_adapter import convert_file
from basketball_tactics.shorts_source import validate_source_descriptor, raw_clip_id, is_segment
from basketball_tactics.video_tracking_export import (
    RAW_FILENAMES, find_raw_dir, load_json, parse_probe_frames, tracking_from_raw, write_json,
)


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def option_present(help_text, option):
    # Exact long option; "--output" must not silently substitute for "--out".
    return re.search(r"(?<![\w-])" + re.escape(option) + r"(?![\w-])", help_text) is not None


def run_command(command, log, *, cwd, timeout):
    """Record argv separately in run_manifest; no shell or string interpolation."""
    with Path(log).open("xb") as stream:
        completed = subprocess.run([str(arg) for arg in command], cwd=cwd, stdout=stream,
                                   stderr=subprocess.STDOUT, timeout=timeout, check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"{Path(command[0]).name} returned {completed.returncode}; see {log}")


def run_local_video(video, *, legacy_root, nbacv, ffprobe, output_dir, clip_id, team0_id,
                    timeout_s=1800, minimap=False, is_synthetic=False, video_source=None, video_start_ms=0):
    """Execute one isolated run; return receipt. On failure retain partial evidence."""
    video, legacy_root, nbacv, ffprobe = map(lambda p: Path(p).resolve(strict=True),
                                            (video, legacy_root, nbacv, ffprobe))
    output = Path(output_dir).resolve()
    _require(video.is_file() and video.suffix.lower() == ".mp4", "input must be a local MP4 file")
    _require(legacy_root.is_dir() and nbacv.is_file() and ffprobe.is_file(), "legacy tools unavailable")
    _require(re.fullmatch(r"[A-Za-z0-9_-]{1,100}", clip_id) is not None, "unsafe clip_id")
    _require(team0_id in ("A", "B"), "team0_id must be A or B")
    if video_source is not None:
        video_source = validate_source_descriptor(video_source)
        _require(clip_id == raw_clip_id(video_source), "Shorts clip ID/source mismatch")
    _require(type(video_start_ms) is int and video_start_ms >= 0, "invalid video start")
    if is_segment(video_source):
        _require(video_source["start_ms"]-1 <= video_start_ms < video_source["end_ms"], "segment start mismatch")
    _require(type(timeout_s) is int and timeout_s > 0, "positive timeout required")
    _require(not output.is_relative_to(legacy_root), "output must be outside the legacy project")
    _require(not output.exists(), "run output directory already exists")
    output.mkdir(parents=True, exist_ok=False)

    receipt_path = output / "run_manifest.json"
    receipt = {
        "phase": "I2", "status": "running", "video": str(video), "video_sha256": None,
        "legacy_root": str(legacy_root), "nbacv": str(nbacv), "ffprobe": str(ffprobe),
        "clip_id": clip_id, "is_synthetic": is_synthetic, "team0_id": team0_id,
        "python": sys.version.split()[0], "output_dir": str(output),
        "stages": {name: "pending" for name in ("preflight", "ffprobe", "tracking", "export_tracking", "adapter")},
        "commands": {},
    }
    if video_source is not None:
        receipt["video_source"] = video_source
    active = None
    started = time.monotonic()

    def persist():
        # Atomic replacement of this run's receipt only; never touch other exports.
        tmp = receipt_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(receipt, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                       encoding="utf-8")
        os.replace(tmp, receipt_path)

    def begin(name):
        nonlocal active
        active = name
        receipt["stages"][name] = "running"
        persist()
        print(f"[I2] {name} started", flush=True)

    def done():
        receipt["stages"][active] = "passed"
        persist()
        print(f"[I2] {active} passed", flush=True)

    def logged(name, command, filename, timeout, *, cwd=legacy_root):
        receipt["commands"][name] = [str(arg) for arg in command]
        persist()
        run_command(command, output / filename, cwd=cwd, timeout=timeout)

    try:
        begin("preflight")
        video_hash = sha256_file(video)
        receipt["video_sha256"] = video_hash
        logged("nbacv_help", [nbacv, "--help"], "nbacv_help.log", 120)
        help_text = (output / "nbacv_help.log").read_text(encoding="utf-8", errors="replace")
        required = ["--out", "--skip-jersey"] + (["--minimap"] if minimap else [])
        missing = [opt for opt in required if not option_present(help_text, opt)]
        _require(not missing, f"installed nbacv does not advertise {missing}; inspect nbacv_help.log")
        logged("ffprobe_version", [ffprobe, "-version"], "ffprobe_version.log", 30)
        done()

        begin("ffprobe")
        # Keep stdout as actual JSON, stderr in a separate log.
        cmd = [str(ffprobe), "-v", "error", "-select_streams", "v:0",
               "-show_frames", "-show_entries", "frame=best_effort_timestamp_time",
               "-of", "json", str(video)]
        receipt["commands"]["ffprobe"] = cmd
        persist()
        with (output / "ffprobe_frames.json").open("xb") as stdout, (output / "ffprobe.log").open("xb") as stderr:
            completed = subprocess.run(cmd, cwd=legacy_root, stdout=stdout, stderr=stderr,
                                       timeout=120, check=False)
        if completed.returncode != 0:
            raise RuntimeError(f"ffprobe returned {completed.returncode}; see ffprobe.log")
        timestamps, first_pts = parse_probe_frames(load_json(output / "ffprobe_frames.json"))
        gaps = [b - a for a, b in zip(timestamps, timestamps[1:])]
        nominal = max(1, round(statistics.median(gaps))) if gaps else 40
        gap_threshold = 120  # I1 single continuous clip policy, not silently increased.
        _require(nominal <= gap_threshold and all(gap <= gap_threshold for gap in gaps),
                 "video has a timestamp gap over 120 ms; split before I2")
        receipt["timing"] = {
            "decoded_frames": len(timestamps), "first_pts_seconds": first_pts,
            "duration_ms": timestamps[-1], "nominal_interval_ms": nominal,
            "max_interval_ms": max(gaps) if gaps else 0, "gap_threshold_ms": gap_threshold,
        }
        done()

        begin("tracking")
        raw_root = output / "tracker_raw"
        cmd = [nbacv, video, "--out", raw_root, "--skip-jersey"]
        if minimap:
            cmd.append("--minimap")
        logged("nbacv", cmd, "nbacv.log", timeout_s)
        raw = find_raw_dir(raw_root)
        receipt["tracker_raw_relative_dir"] = raw.relative_to(output).as_posix()
        receipt["raw_file_sha256"] = {name: sha256_file(raw / name) for name in RAW_FILENAMES}
        _require(sha256_file(video) == video_hash, "video bytes changed during tracking")
        done()

        begin("export_tracking")
        tracking, qa = tracking_from_raw(raw, timestamps, clip_id=clip_id,
                                         source_video="source.mp4" if is_segment(video_source) else video.name, team0_id=team0_id)
        tracking["video_start_ms"] = video_start_ms
        qa["video_sha256"] = video_hash
        qa["raw_file_sha256"] = receipt["raw_file_sha256"]
        qa["first_pts_seconds"] = first_pts
        write_json(output / "tracking.json", tracking)
        write_json(output / "tracking_qa.json", qa)
        receipt["tracking_sha256"] = sha256_file(output / "tracking.json")
        done()

        begin("adapter")
        manifest, clip = convert_file(output / "tracking.json", output / "export",
                                      nominal_interval_ms=nominal, gap_threshold_ms=gap_threshold,
                                      is_synthetic=is_synthetic, video_sha256=video_hash, video_source=video_source)
        receipt["manifest_path"] = "export/manifest.json"
        receipt["clip_path"] = "export/" + manifest["clips"][0]["path"]
        receipt["clip_sha256"] = sha256_file(output / receipt["clip_path"])
        receipt["quality_summary"] = clip["quality"]["summary"]
        done()
        receipt["status"] = "passed"
        receipt["elapsed_seconds"] = round(time.monotonic() - started, 3)
        persist()
        print(f"[I2] Complete. Export: {output / 'export'}", flush=True)
        print(json.dumps(receipt["quality_summary"], ensure_ascii=False, indent=2), flush=True)
        return receipt
    except (Exception, KeyboardInterrupt) as exc:
        if active is not None:
            receipt["stages"][active] = "failed"
        receipt["status"] = "failed"
        receipt["error"] = f"{type(exc).__name__}: {exc}"
        receipt["elapsed_seconds"] = round(time.monotonic() - started, 3)
        persist()
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--legacy-root", required=True, type=Path)
    parser.add_argument("--nbacv", type=Path, help="legacy executable; default: legacy-root/.venv/Scripts/nbacv.exe")
    parser.add_argument("--ffprobe", type=Path, help="ffprobe executable; default: resolve from PATH")
    parser.add_argument("--out", type=Path, required=True, help="new run directory")
    parser.add_argument("--clip-id", default="clip_001")
    parser.add_argument("--team0-id", choices=["A", "B"], required=True)
    parser.add_argument("--timeout-s", type=int, default=1800)
    parser.add_argument("--minimap", action="store_true")
    args = parser.parse_args(argv)
    nbacv = args.nbacv or args.legacy_root / ".venv" / "Scripts" / "nbacv.exe"
    ffprobe = args.ffprobe or shutil.which("ffprobe")
    if not ffprobe:
        parser.exit(1, "I2 preflight failed: ffprobe not found on PATH; supply --ffprobe\n")
    try:
        run_local_video(args.video, legacy_root=args.legacy_root, nbacv=nbacv, ffprobe=ffprobe,
                        output_dir=args.out, clip_id=args.clip_id, team0_id=args.team0_id,
                        timeout_s=args.timeout_s, minimap=args.minimap)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, KeyError, TypeError, OverflowError) as exc:
        parser.exit(1, f"I2 failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
