"""One-command authorized Shorts -> tracking -> screened viewer export.

I5B orchestrates the verified I3 and I4A stages without changing their policies.
No network or model inference when reusing an existing I3 run.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

from basketball_tactics.shorts_pipeline import run_shorts, DEFAULT_MAX_SECONDS
from basketball_tactics.shorts_source import source_descriptor, validate_source_descriptor, is_segment
from basketball_tactics.video_segment import validate_segment_receipt
from basketball_tactics.video_pipeline import run_command, sha256_file
from basketball_tactics.video_quality import _read_valid_i3, run_quality
from basketball_tactics.video_tracking_export import load_json

CLASSIFICATION = "screened_video_estimates_not_validated_accuracy"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run_import(*, output_dir, legacy_root, legacy_python=None, url=None,
               local_video=None, authorized_download=False, reuse_i3_run=None,
               permission_attested=False, nbacv=None, ffprobe=None,
               max_duration_s=DEFAULT_MAX_SECONDS, timeout_s=1800, segment_source=None):
    require(permission_attested is True, "explicit source permission required")
    require(type(max_duration_s) is int and 1 <= max_duration_s <= 180,
            "maximum duration must be 1-180 seconds")
    require(type(timeout_s) is int and timeout_s > 0, "positive timeout required")
    if reuse_i3_run is not None:
        require(url is None and local_video is None and not authorized_download and segment_source is None,
                "reuse must not be combined with new acquisition")
        i3_root = Path(reuse_i3_run).resolve(strict=True)
        mode = "reuse_i3"
    else:
        require((url is not None or segment_source is not None) and authorized_download != (local_video is not None),
                "choose authorized download or local MP4")
        mode = "authorized_download" if authorized_download else "local_mp4"
        if segment_source is None:
            source_descriptor(url, mode, permission_attested=True)
        else:
            segment_source=validate_source_descriptor(segment_source)
            require(is_segment(segment_source) and segment_source["acquisition_mode"]==mode and
                    segment_source["canonical_url"]==url and
                    segment_source["end_ms"]-segment_source["start_ms"]<=max_duration_s*1000,"invalid selected segment")
        i3_root = None
    legacy = Path(legacy_root).resolve(strict=True)
    python = Path(legacy_python or legacy / ".venv/Scripts/python.exe").resolve(strict=True)
    scanner = Path(__file__).resolve().parents[2] / "scripts/scan_video_i4.py"
    require(legacy.is_dir() and python.is_file() and scanner.is_file(), "legacy scan tools unavailable")
    out = Path(output_dir).resolve()
    require(not out.exists() and not out.is_relative_to(legacy), "new output outside legacy required")
    if i3_root is not None:
        require(not out.is_relative_to(i3_root), "new output must be outside reused I3")
    else:
        nbacv = Path(nbacv or legacy / ".venv/Scripts/nbacv.exe").resolve(strict=True)
        probe = ffprobe or shutil.which("ffprobe")
        require(probe is not None, "ffprobe not found")
        ffprobe = Path(probe).resolve(strict=True)
        require(nbacv.is_file() and ffprobe.is_file(), "legacy tracking tools unavailable")
        i3_root = out / "i3"

    out.mkdir(parents=True, exist_ok=False)
    receipt = {
        "phase": "I5B", "status": "running", "mode": mode,
        "classification": CLASSIFICATION,
        "accuracy_validated": False, "clip_specific_i4b_calibration_applied": False,
        "stages": {k: "pending" for k in ("i3", "scene_scan", "i4a", "publish")},
        "i3_run": str(i3_root), "outputs": None,
    }
    active = None
    started = time.monotonic()
    path = out / "import_manifest.json"

    def save():
        tmp = out / "import_manifest.tmp"
        tmp.write_text(json.dumps(receipt, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(tmp, path)

    def begin(stage):
        nonlocal active
        active = stage
        receipt["stages"][stage] = "running"
        save()
        print(f"[I5B] {stage} started", flush=True)

    def done():
        receipt["stages"][active] = "passed"
        save()

    try:
        begin("i3")
        if mode != "reuse_i3":
            run_shorts(url, mode=mode, permission_attested=True, local_video=local_video,
                       output_dir=i3_root, legacy_root=legacy, nbacv=nbacv, ffprobe=ffprobe,
                       max_duration_s=max_duration_s, timeout_s=timeout_s,
                       **({"segment_source":segment_source} if segment_source is not None else {}))
        outer, inner, _, _ = _read_valid_i3(i3_root)
        source = validate_source_descriptor(outer["source"])
        video = Path(inner["video"]).resolve(strict=True)
        require(sha256_file(video) == outer["video_sha256"], "source MP4 hash mismatch")
        require(outer["media"]["duration_seconds"] <= max_duration_s+(0.25 if is_segment(source) else 0), "reused clip exceeds duration limit")
        if is_segment(source):
            validate_segment_receipt(source,outer.get("segment"),outer["video_sha256"],inner["timing"]["decoded_frames"])
            receipt["segment"]=outer["segment"]
        receipt["source"] = source
        receipt["video_sha256"] = outer["video_sha256"]
        receipt["media"] = outer["media"]
        receipt["baseline_clip_sha256"] = outer["clip_sha256"]
        done()

        begin("scene_scan")
        scene = out / "scene"
        run_command([python, scanner, "--video", video, "--out", scene,
                     "--expected-sha256", outer["video_sha256"], "--expected-frames",
                     inner["timing"]["decoded_frames"]], out / "scene_scan.log",
                    cwd=legacy, timeout=timeout_s)
        done()

        begin("i4a")
        candidate = out / "screened"
        r = run_quality(i3_root, scene / "scene_scan.json", candidate)
        done()

        begin("publish")
        require(r["status"] == "passed" and r["video_sha256"] == outer["video_sha256"]
                and r["baseline_clip_sha256"] == outer["clip_sha256"]
                and r["baseline_tracking_sha256"] == outer["tracking_sha256"], "screened lineage mismatch")
        files = {
            "tracking": ("screened/candidate_tracking.json", r["candidate_tracking_sha256"]),
            "viewer_clip": ("screened/" + r["clip_path"], r["clip_sha256"]),
            "quality_report": ("screened/quality_report.json", r["report_sha256"]),
            "ball_image_observations": ("screened/ball_image_observations.json", r["ball_image_sha256"]),
            "scene_scan": ("scene/scene_scan.json", r["scene_scan_sha256"]),
        }
        outputs = {}
        for key, (relative, digest) in files.items():
            f = (out / relative).resolve(strict=True)
            require(f.is_relative_to(out) and sha256_file(f) == digest, f"{key} invalid path or hash")
            outputs[key] = {"path": relative, "sha256": digest}
        manifest = candidate / "export/manifest.json"
        doc = load_json(manifest)
        require(doc["schema_version"] == "0.2.0" and len(doc["clips"]) == 1, "invalid viewer manifest")
        entry = doc["clips"][0]
        require((manifest.parent / entry["path"]).resolve() == (out / files["viewer_clip"][0]).resolve(),
                "viewer manifest clip mismatch")
        outputs["viewer_manifest"] = {"path": "screened/export/manifest.json", "sha256": sha256_file(manifest)}
        report = load_json(candidate / "quality_report.json")
        receipt["summary"] = {
            "frames": r["candidate"]["frames"],
            "baseline_player_observations": r["baseline"]["player_observations"],
            "screened_player_observations": r["candidate"]["player_observations"],
            "frames_with_players": r["candidate"]["frames_with_players"],
            "empty_player_frames": r["candidate"]["empty_player_frames"],
            "retained_observation_fraction": report["retained_observation_fraction"],
            "screen_accepted_frames": report["screen_accepted_frames"],
            "screen_rejected_frames": report["screen_rejected_frames"],
            "candidate_cut_indices": report["candidate_cut_indices"],
            "court_ball_observed_frames": r["candidate"]["ball_observed_frames"],
            "ball_pixel_observations": report["ball_pixel_observations"],
        }
        receipt["outputs"] = outputs
        receipt["viewer_data_dir"] = "screened/export"
        receipt["baseline_viewer_data_dir"] = str(i3_root / "pipeline/export")
        receipt["status"] = "passed"
        receipt["elapsed_seconds"] = round(time.monotonic() - started, 3)
        done()
        print(f"[I5B] Tracking JSON: {out / outputs['tracking']['path']}")
        print(f"[I5B] Viewer data-dir: {candidate / 'export'}")
        print("[I5B] Coverage is not accuracy; estimated anonymous tracks, court ball unavailable.")
        return receipt
    except (Exception, KeyboardInterrupt) as exc:
        if active:
            receipt["stages"][active] = "failed"
        receipt.update(status="failed", outputs=None, error=f"{type(exc).__name__}: {exc}",
                       elapsed_seconds=round(time.monotonic() - started, 3))
        receipt.pop("viewer_data_dir", None)
        save()
        raise


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url")
    acq = p.add_mutually_exclusive_group(required=True)
    acq.add_argument("--authorized-download", action="store_true")
    acq.add_argument("--local-video", type=Path)
    acq.add_argument("--reuse-i3-run", type=Path)
    p.add_argument("--confirm-permission", action="store_true", required=True)
    p.add_argument("--legacy-root", required=True, type=Path)
    p.add_argument("--legacy-python", type=Path)
    p.add_argument("--nbacv", type=Path)
    p.add_argument("--ffprobe", type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--max-duration-s", type=int, default=DEFAULT_MAX_SECONDS)
    p.add_argument("--timeout-s", type=int, default=1800)
    a = p.parse_args(argv)
    try:
        run_import(output_dir=a.out, legacy_root=a.legacy_root, legacy_python=a.legacy_python,
                   url=a.url, authorized_download=a.authorized_download, local_video=a.local_video,
                   reuse_i3_run=a.reuse_i3_run, permission_attested=a.confirm_permission,
                   nbacv=a.nbacv, ffprobe=a.ffprobe, max_duration_s=a.max_duration_s, timeout_s=a.timeout_s)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, OverflowError, subprocess.SubprocessError) as exc:
        p.exit(1, f"I5B import failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
