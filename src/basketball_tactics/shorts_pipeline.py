"""Phase I3: permitted public Shorts URL (or authorized local MP4) -> I2 pipeline.

No credentials, browser cookies, authentication bypass, playlist, or arbitrary
URL support. Direct download is opt-in and requires user-attested permission
from YouTube and the applicable rights holders. Local MP4 is also supported.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import time

from basketball_tactics.shorts_source import (source_descriptor,validate_source_descriptor, is_segment, raw_clip_id, MAX_SOURCE_SECONDS)
from basketball_tactics.video_segment import extract_segment, validate_segment_receipt
from basketball_tactics.video_pipeline import run_local_video, sha256_file
from basketball_tactics.video_tracking_export import load_json, write_json

MAX_BYTES = 200 * 1024 * 1024
MAX_SHORTS_SECONDS = 180
DEFAULT_MAX_SECONDS = 30
MAX_SEGMENT_SOURCE_BYTES = 1024 * 1024 * 1024
SEGMENT_ESTIMATED_BYTES = 900 * 1024 * 1024
MAX_SEGMENT_DOWNLOAD_ATTEMPTS = 3


def require(condition, message):
    if not condition:
        raise ValueError(message)


def positive_seconds(value, label):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"missing/invalid {label}") from exc
    require(not isinstance(value, bool) and math.isfinite(result) and result > 0, f"invalid {label}")
    return result


def downloader_base():
    # Ignore machine/user configs and plugins; no login, cookies, or remote code fetch.
    return [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-plugin-dirs",
            "--no-remote-components", "--no-cookies", "--no-cookies-from-browser",
            "--no-js-runtimes", "--js-runtimes", "node", "--no-playlist",
            "--socket-timeout", "15", "--retries", "1", "--fragment-retries", "1"]


def run_json(command, log, timeout=120):
    with Path(log).open("xb") as stderr:
        result = subprocess.run([str(x) for x in command], stdout=subprocess.PIPE, stderr=stderr,
                                timeout=timeout, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"external tool failed with exit {result.returncode}; see {log}")
    return json.loads(result.stdout.decode("utf-8"))


def metadata_summary(data, video_id, max_duration_s):
    require(isinstance(data, dict) and data.get("id") == video_id and
            data.get("_type", "video") == "video", "downloader did not return requested single video ID")
    require(data.get("is_live") is False and data.get("live_status") in ("not_live", None),
            "live streams/premieres are outside I3 scope")
    require(data.get("availability") in ("public", "unlisted", None), "non-public/login-restricted video rejected")
    require((data.get("age_limit") or 0) < 18, "age-restricted video rejected")
    duration = positive_seconds(data.get("duration"), "Shorts duration")
    require(duration <= max_duration_s, f"Shorts exceeds configured {max_duration_s}s limit")
    return {"id": video_id, "duration_seconds": duration, "live": False}


def _positive_number(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def segment_download_candidates(data, duration):
    """Choose native 480–1080p AVC/VP9/AV1 video formats within the source budget.

    Prefer resolution; within one resolution prefer known sizes and higher FPS.
    Metadata is only an estimate; the completed file is always size checked.
    """
    candidates = {}
    for fmt in data.get("formats") or []:
        if not isinstance(fmt, dict):
            continue
        fid, height = fmt.get("format_id"), fmt.get("height")
        ext, codec = fmt.get("ext"), str(fmt.get("vcodec","")).lower()
        supported = ((ext=="mp4" and codec.startswith(("avc1","av01","vp09","vp9")))
                     or (ext=="webm" and codec.startswith(("vp9","vp09","av01"))))
        if (not isinstance(fid,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}",fid)
                or not supported
                or not _positive_number(height) or not 480<=height<=1080
                or bool(fmt.get("has_drm"))):
            continue
        exact, approx, bitrate = fmt.get("filesize"), fmt.get("filesize_approx"), fmt.get("tbr")
        if _positive_number(exact):
            size, basis, limit = math.ceil(exact), "filesize", MAX_SEGMENT_SOURCE_BYTES
        elif _positive_number(approx):
            size, basis, limit = math.ceil(approx), "filesize_approx", SEGMENT_ESTIMATED_BYTES
        elif _positive_number(bitrate):
            size, basis, limit = math.ceil(bitrate*1000*duration/8), "estimated_bitrate", SEGMENT_ESTIMATED_BYTES
        else:
            size, basis, limit = None, "unknown", MAX_SEGMENT_SOURCE_BYTES
        if size is not None and size>limit:
            continue
        fps=fmt.get("fps")
        width=fmt.get("width")
        record={"format_id":fid,"ext":ext,"vcodec":codec,"height":int(height),"width":int(width) if _positive_number(width) else None,
                "fps":float(fps) if _positive_number(fps) else None,"estimated_bytes":size,"size_basis":basis}
        candidates.setdefault(fid,record)
    return sorted(candidates.values(),key=lambda x:(-x["height"],x["estimated_bytes"] is None,
                -(x["fps"] or 0),x["estimated_bytes"] or 0,x["format_id"]))


def bounded_quality_attempts(candidates):
    """Retain a high-quality first choice and a lower-resolution fallback.

    Keep one best candidate per quality tier, then fill remaining slots.
    """
    chosen=[]; tiers=set()
    for c in candidates:
        tier=1080 if c["height"]>=1080 else 720 if c["height"]>=720 else 480
        if tier not in tiers:
            tiers.add(tier); chosen.append(c)
    chosen.extend(c for c in candidates if c not in chosen)
    return chosen[:MAX_SEGMENT_DOWNLOAD_ATTEMPTS]


def _download_segment_source(source, run, base, data, duration, max_duration_s, timeout_s):
    """Bounded file-size-aware format attempts. Never accept a .part or unconfirmed ID."""
    url,video_id=source["canonical_url"],source["video_id"]
    candidates=segment_download_candidates(data,duration)
    log={"phase":"I10R8HQ1","max_bytes":MAX_SEGMENT_SOURCE_BYTES,"estimated_size_budget_bytes":SEGMENT_ESTIMATED_BYTES,
         "max_attempts":MAX_SEGMENT_DOWNLOAD_ATTEMPTS,"candidates":candidates,
         "attempts":[],"status":"running"}
    report=run/"download_attempts.json"
    def save():
        # This record contains only format IDs, dimensions, sizes and exit status;
        # do not persist downloader metadata/signed URLs or arbitrary stdout.
        report.write_text(json.dumps(log,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    save()
    if not candidates:
        log["status"]="failed_no_suitable_format"
        save()
        raise ValueError("No 480p–1080p MP4/WebM AVC/VP9/AV1 format fits the source-file size budget; use an authorized local MP4")
    # Source may be close to 1 GiB; reserve headroom for the selected MP4.
    require(shutil.disk_usage(run).free >= MAX_SEGMENT_SOURCE_BYTES + 512*1024*1024,
            "Not enough free disk for high-quality video import (need at least 1.5 GiB before download)")
    media=run/"media"
    media.mkdir()
    attempts_dir=run/"download_attempts"
    attempts_dir.mkdir()
    # The timeout remains a total allowance for actual download subprocesses.
    deadline=time.monotonic()+timeout_s
    for index,candidate in enumerate(bounded_quality_attempts(candidates),1):
        folder=attempts_dir/f"attempt_{index}"
        folder.mkdir()
        command=[*base,"--no-progress","--no-simulate",
                 "--match-filters",f"duration > 0 & duration <= {max_duration_s} & !is_live",
                 "--max-filesize",str(MAX_SEGMENT_SOURCE_BYTES),"--format",candidate["format_id"],
                 "--output",str(folder/"source.%(ext)s"),"--print","after_move:%(id)s","--",url]
        item={"candidate":candidate,"attempt":index,"status":"running"}
        log["attempts"].append(item)
        save()
        try:
            remaining=deadline-time.monotonic()
            if remaining<=0:
                raise subprocess.TimeoutExpired(command,timeout_s)
            with (folder/"download.log").open("xb") as stderr:
                result=subprocess.run(command,stdout=subprocess.PIPE,stderr=stderr,timeout=remaining,check=False)
        except subprocess.TimeoutExpired:
            item["status"]="timeout"
            log["status"]="failed_timeout"
            save()
            raise RuntimeError("Segment source download exceeded its total timeout") from None
        stdout=result.stdout.decode("utf-8",errors="replace").strip()
        video=folder/("source."+candidate["ext"])
        parts=[f for f in folder.iterdir() if f.is_file() and not f.is_symlink() and ".part" in f.name]
        part_bytes=sum(f.stat().st_size for f in parts)
        complete_bytes=video.stat().st_size if video.is_file() and not video.is_symlink() else 0
        confirmed=stdout==video_id
        item.update({"returncode":result.returncode,"stdout_id_confirmed":confirmed,
                     "stdout_empty":not stdout,"partial_file_count":len(parts),
                     "partial_bytes":part_bytes,"complete_bytes":complete_bytes})
        if (result.returncode==0 and confirmed and 0<complete_bytes<=MAX_SEGMENT_SOURCE_BYTES
                and not parts and sorted(f for f in folder.iterdir() if f.suffix.lower() in (".mp4",".webm"))==[video]):
            destination=media/video.name
            video.replace(destination)
            item["status"]="passed"
            log["status"]="passed"
            log["selected_format"]=candidate
            log["selected_below_720p"]=candidate["height"]<720
            log["source_file"]=destination.name
            save()
            return destination
        # Fail closed if an unexpected ID/output is returned or a non-size
        # downloader error occurred. Only an unconfirmed empty/partial transfer
        # after successful exit (or an explicitly oversized output) is retried.
        retryable=(result.returncode==0 and (not stdout or confirmed)
                   and (not complete_bytes or complete_bytes>MAX_SEGMENT_SOURCE_BYTES or bool(parts)))
        item["status"]="retryable_incomplete" if retryable else "failed_unconfirmed_or_downloader_error"
        save()
        if not retryable:
            log["status"]="failed_unconfirmed_or_downloader_error"
            save()
            raise RuntimeError("Download failed or did not confirm the requested ID; see download_attempts.json")
        # Remove only this newly created attempt's transfer artifacts after
        # recording their sizes. Keep its stderr log and every existing run.
        for artifact in parts+[video]:
            if artifact.is_file() and not artifact.is_symlink():
                artifact.unlink()
    log["status"]="failed_size_or_incomplete"
    save()
    raise RuntimeError("No complete verified source after bounded format attempts; use an authorized local MP4")


def authorized_download(source, run, max_duration_s, timeout_s):
    require(source["acquisition_mode"] == "authorized_download" and source["permission_attested"],
            "download permission required")
    require(shutil.which("node") is not None, "Node.js is required by the configured yt-dlp runtime")
    base = downloader_base()
    version = subprocess.run([sys.executable, "-m", "yt_dlp", "--version"],
                             capture_output=True, timeout=30, check=False)
    if version.returncode != 0:
        raise RuntimeError("yt-dlp unavailable; install optional yt-dlp[default] in the project venv")
    (run / "yt_dlp_version.txt").write_bytes(version.stdout)
    url, video_id = source["canonical_url"], source["video_id"]
    # Metadata JSON can contain temporary signed URLs; do not persist it to disk.
    data = run_json([*base, "--dump-single-json", "--skip-download", "--", url], run / "metadata.log")
    summary = metadata_summary(data, video_id, max_duration_s)
    write_json(run / "download_metadata.json", summary)
    if is_segment(source):
        return _download_segment_source(source,run,base,data,summary["duration_seconds"],max_duration_s,timeout_s)
    download_dir = run / "media"
    download_dir.mkdir()
    destination = download_dir / "source.%(ext)s"
    command = [*base, "--no-progress", "--no-simulate",
               "--match-filters", f"duration > 0 & duration <= {max_duration_s} & !is_live",
               "--max-filesize", "200M", "--format",
               "bv*[ext=mp4][vcodec^=avc1][height<=1920]/b[ext=mp4][vcodec^=avc1][height<=1920]",
               "--output", str(destination), "--print", "after_move:%(id)s", "--", url]
    with (run / "download.log").open("xb") as stderr:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=stderr, timeout=timeout_s, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"yt-dlp failed with exit {result.returncode}; see download.log")
    require(result.stdout.decode("utf-8").strip() == video_id, "download did not confirm requested video ID")
    video = download_dir / "source.mp4"
    require(video.is_file() and not video.is_symlink() and
            list(download_dir.glob("*.mp4")) == [video], "one completed MP4 was not produced")
    require(0 < video.stat().st_size <= MAX_BYTES, "downloaded file exceeds size limit or is empty")
    return video


def probe_media(video, ffprobe, run, max_duration_s, *, max_bytes=MAX_BYTES, allow_webm=False):
    suffix=video.suffix.lower()
    require(video.is_file() and not video.is_symlink() and (suffix==".mp4" or (allow_webm and suffix==".webm")), "expected MP4 or authorized WebM source")
    require(0 < video.stat().st_size <= max_bytes, f"media empty or exceeds {max_bytes//(1024*1024)} MiB")
    document = run_json([ffprobe, "-v", "error", "-select_streams", "v:0",
                         "-show_entries", "stream=codec_type,codec_name,width,height,duration,avg_frame_rate,pix_fmt:format=duration,format_name",
                         "-of", "json", video], run / "media_probe.log")
    streams = document.get("streams", [])
    require(len(streams) == 1 and streams[0].get("codec_type") == "video", "video stream missing")
    stream = streams[0]
    container = document.get("format", {})
    formats=container.get("format_name", "").split(",")
    require(("mp4" in formats if suffix==".mp4" else allow_webm and "webm" in formats), "source container mismatch")
    stream_duration=stream.get("duration")
    if stream_duration in (None,"N/A",""):
        stream_duration=container.get("duration")
    duration = positive_seconds(stream_duration, "media duration")
    require(duration <= max_duration_s, f"media exceeds {max_duration_s}s limit")
    width, height = stream.get("width"), stream.get("height")
    require(type(width) is int and type(height) is int and width > 0 and height > 0, "invalid video dimensions")
    return {"duration_seconds": duration, "width": width, "height": height,
            "codec": stream.get("codec_name"), "bytes": video.stat().st_size,
            "avg_frame_rate": stream.get("avg_frame_rate"), "pixel_format": stream.get("pix_fmt"),
            "orientation_from_encoded_dimensions": "portrait" if height > width else "landscape_or_square"}


def run_shorts(url, *, mode, permission_attested, local_video, output_dir, legacy_root, nbacv, ffprobe,
               team0_id="A", max_duration_s=DEFAULT_MAX_SECONDS, timeout_s=1800, segment_source=None):
    source = (validate_source_descriptor(segment_source) if segment_source is not None else
              source_descriptor(url, mode, permission_attested=permission_attested))
    segmented = is_segment(source)
    if segmented:
        require(permission_attested is True and source["acquisition_mode"]==mode and
                source["end_ms"]-source["start_ms"]<=max_duration_s*1000,"invalid segment policy")
    require(type(max_duration_s) is int and 1 <= max_duration_s <= MAX_SHORTS_SECONDS,
            "maximum duration must be 1-180 seconds")
    require(type(timeout_s) is int and timeout_s > 0, "positive timeout required")
    require((mode == "authorized_download") == (local_video is None), "choose exactly one acquisition mode")
    require(team0_id in ("A", "B"), "invalid team mapping")
    legacy_root, nbacv, ffprobe = [Path(p).resolve(strict=True) for p in (legacy_root, nbacv, ffprobe)]
    require(legacy_root.is_dir() and nbacv.is_file() and ffprobe.is_file(), "legacy tools unavailable")
    run = Path(output_dir).resolve()
    require(not run.is_relative_to(legacy_root) and not run.exists(),
            "use a new run directory outside legacy project")
    run.mkdir(parents=True)
    receipt = {"phase": "I3", "status": "running", "source": source,
               "stages": {stage: "pending" for stage in ("acquisition", "media_probe", "i2_pipeline")},
               "max_duration_s": max_duration_s, "max_bytes": MAX_SEGMENT_SOURCE_BYTES if segmented else MAX_BYTES,
               "i2_run_relative_dir": "pipeline", "video_sha256": None}
    if segmented:
        receipt["stages"] = {stage:"pending" for stage in ("acquisition","source_probe","segment_trim","media_probe","i2_pipeline")}
    path = run / "run_manifest.json"
    active = None
    started = time.monotonic()

    def save():
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(receipt, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                       encoding="utf-8")
        os.replace(tmp, path)

    def begin(stage):
        nonlocal active
        active = stage
        receipt["stages"][stage] = "running"
        save()
        print(f"[I3] {stage} started", flush=True)

    def done():
        receipt["stages"][active] = "passed"
        save()
        print(f"[I3] {active} passed", flush=True)

    try:
        begin("acquisition")
        if mode == "authorized_download":
            video = authorized_download(source, run, MAX_SOURCE_SECONDS if segmented else max_duration_s, timeout_s)
            receipt["downloaded"] = True
        else:
            video = Path(local_video).resolve(strict=True)
            receipt["downloaded"] = False
        require(video.is_file(), "video source is missing")
        receipt["video_filename"] = video.name
        receipt["video_sha256"] = sha256_file(video)
        done()
        if segmented:
            begin("source_probe")
            original_dir=run/"original_probe"
            original_dir.mkdir()
            original_media=probe_media(video,ffprobe,original_dir,MAX_SOURCE_SECONDS,
                                       max_bytes=MAX_SEGMENT_SOURCE_BYTES,allow_webm=(mode=="authorized_download"))
            done()
            begin("segment_trim")
            target=run/"segment.mp4"
            segment=extract_segment(video,target,source,original_media=original_media,
                                    log=run/"trim.log",timeout_s=timeout_s)
            require(segment["original_video_sha256"] == receipt["video_sha256"],"original hash mismatch")
            video=target
            receipt["segment"]=segment
            receipt["video_filename"]=video.name
            receipt["video_sha256"]=segment["segment_video_sha256"]
            done()
        begin("media_probe")
        receipt["media"] = probe_media(video, ffprobe, run, max_duration_s+0.25 if segmented else max_duration_s,
                                       max_bytes=MAX_SEGMENT_SOURCE_BYTES if segmented else MAX_BYTES)
        if segmented:
            # No spatial scaling: the selected CV segment must retain encoded source dimensions.
            require(all(receipt["media"][k]==original_media[k] for k in ("width","height")),
                    "trimmed dimensions do not match native source dimensions")
            receipt["input_quality"]={"policy":"I10R8HQ1_native_1080p_target","source_width":original_media["width"],
                "source_height":original_media["height"],"segment_width":receipt["media"]["width"],
                "segment_height":receipt["media"]["height"],"native_dimensions_preserved":True,
                "below_720p":receipt["media"]["height"]<720,"accuracy_validated":False}
            require(abs(receipt["media"]["duration_seconds"]-(source["end_ms"]-source["start_ms"])/1000)<=0.25,
                    "trimmed duration does not match selected range")
        done()
        begin("i2_pipeline")
        inner = run_local_video(video, legacy_root=legacy_root, nbacv=nbacv, ffprobe=ffprobe,
                                output_dir=run / "pipeline", clip_id=raw_clip_id(source),
                                team0_id=team0_id, timeout_s=timeout_s, video_source=source,
                                **({"video_start_ms":receipt["segment"]["first_frame_source_ms"]} if segmented else {}))
        if segmented:
            validate_segment_receipt(source,receipt["segment"],receipt["video_sha256"],inner["timing"]["decoded_frames"])
        require(inner["video_sha256"] == receipt["video_sha256"], "video changed between acquisition and I2")
        receipt["manifest_path"] = "pipeline/" + inner["manifest_path"]
        receipt["clip_path"] = "pipeline/" + inner["clip_path"]
        receipt["clip_sha256"] = inner["clip_sha256"]
        receipt["tracking_sha256"] = inner["tracking_sha256"]
        receipt["quality_summary"] = inner["quality_summary"]
        require(sha256_file(run / receipt["clip_path"]) == receipt["clip_sha256"], "I2 clip hash mismatch")
        done()
        receipt["status"] = "passed"
        receipt["elapsed_seconds"] = round(time.monotonic() - started, 3)
        save()
        print(f"[I3] Complete: {run / 'pipeline' / 'export'}", flush=True)
        return receipt
    except (Exception, KeyboardInterrupt) as exc:
        if active:
            receipt["stages"][active] = "failed"
        receipt["status"] = "failed"
        receipt["error"] = f"{type(exc).__name__}: {exc}"
        receipt["elapsed_seconds"] = round(time.monotonic() - started, 3)
        save()
        raise


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", required=True)
    acquisition = p.add_mutually_exclusive_group(required=True)
    acquisition.add_argument("--authorized-download", action="store_true",
                             help="download only with permission from YouTube and applicable rights holders")
    acquisition.add_argument("--local-video", type=Path)
    p.add_argument("--confirm-permission", action="store_true", required=True,
                   help="attest required permission for the selected acquisition and processing")
    p.add_argument("--fixture", action="store_true", help="reserved fixture0000 URL + local MP4, no network")
    p.add_argument("--legacy-root", required=True, type=Path)
    p.add_argument("--nbacv", type=Path)
    p.add_argument("--ffprobe", type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--team0-id", choices=["A", "B"], default="A")
    p.add_argument("--max-duration-s", type=int, default=DEFAULT_MAX_SECONDS)
    p.add_argument("--timeout-s", type=int, default=1800)
    args = p.parse_args(argv)
    if args.fixture and args.authorized_download:
        p.error("fixture requires --local-video and never downloads")
    mode = "authorized_download" if args.authorized_download else "fixture" if args.fixture else "local_mp4"
    ffprobe = args.ffprobe or shutil.which("ffprobe")
    if not ffprobe:
        p.exit(1, "ffprobe not found on PATH\n")
    try:
        run_shorts(args.url, mode=mode, permission_attested=args.confirm_permission,
                   local_video=args.local_video, output_dir=args.out, legacy_root=args.legacy_root,
                   nbacv=args.nbacv or args.legacy_root / ".venv" / "Scripts" / "nbacv.exe",
                   ffprobe=ffprobe, team0_id=args.team0_id, max_duration_s=args.max_duration_s,
                   timeout_s=args.timeout_s)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, KeyError, TypeError, OverflowError) as exc:
        p.exit(1, f"I3 failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
