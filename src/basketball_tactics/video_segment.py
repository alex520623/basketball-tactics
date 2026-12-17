"""Extract only the requested source-video interval before CV inference."""
from __future__ import annotations

import math
from pathlib import Path
import re
import shutil
import subprocess

from basketball_tactics.shorts_source import is_segment, validate_source_descriptor
from basketball_tactics.video_pipeline import sha256_file

FRAME_TIME = re.compile(r"\bn:\s*\d+\s+pts:\s*-?\d+\s+pts_time:([0-9.eE+-]+)")


def trim_command(ffmpeg, original, output, source):
    source=validate_source_descriptor(source)
    if not is_segment(source):
        raise ValueError("segment source required")
    start,end=source["start_ms"]/1000,source["end_ms"]/1000
    # Normalise first decoded video PTS, select [start,end), log original-relative
    # frame PTS, then reset the selected clip timeline. Re-encode: no keyframe-only cut.
    vf=f"setpts=PTS-STARTPTS,trim=start={start:.3f}:end={end:.3f},showinfo,setpts=PTS-STARTPTS"
    return [str(ffmpeg),"-hide_banner","-nostdin","-loglevel","info","-n","-i",str(original),
            "-map","0:v:0","-an","-sn","-dn","-vf",vf,"-fps_mode","passthrough",
            "-c:v","libx264","-preset","fast","-crf","16","-pix_fmt","yuv420p",
            "-movflags","+faststart",str(output)]


def extract_segment(original, output, source, *, original_media, log, timeout_s):
    source=validate_source_descriptor(source)
    if not is_segment(source):
        raise ValueError("segment source required")
    start,end=source["start_ms"],source["end_ms"]
    if end > original_media["duration_seconds"]*1000 + 0.001:
        raise ValueError("selected end time exceeds source video duration")
    ffmpeg=shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("ffmpeg not found on PATH")
    original,output=Path(original),Path(output)
    original_sha=sha256_file(original)
    cmd=trim_command(ffmpeg,original,output,source)
    with Path(log).open("xb") as stream:
        result=subprocess.run(cmd,stdout=stream,stderr=subprocess.STDOUT,timeout=timeout_s,check=False)
    if result.returncode or not output.is_file() or not output.stat().st_size:
        raise RuntimeError("FFmpeg segment extraction failed; see local trim.log")
    if sha256_file(original)!=original_sha:
        raise ValueError("source video changed during extraction")
    times=[float(v)*1000 for v in FRAME_TIME.findall(Path(log).read_text(encoding="utf-8",errors="replace"))]
    # FFmpeg showinfo prints rounded decimal PTS, so allow 1ms representation tolerance.
    if (not times or any(not math.isfinite(t) for t in times) or
            any(b<=a for a,b in zip(times,times[1:])) or
            times[0]<start-1 or times[0]>start+250 or times[-1]>=end+1 or
            end-times[-1]>250):
        raise ValueError("selected frames do not cover the requested time range; see trim.log")
    return {"start_ms":start,"end_ms":end,"first_frame_source_ms":round(times[0]),
            "last_frame_source_ms":round(times[-1]),"selected_frame_count":len(times),
            "original_video_sha256":original_sha,"segment_video_sha256":sha256_file(output),
            "original_media":original_media,"method":"ffmpeg_decode_trim_reencode_pts_reset"}


def validate_segment_receipt(source, segment, video_hash, frame_count=None):
    if not is_segment(source):
        if segment is not None:
            raise ValueError("unexpected segment receipt")
        return
    if not isinstance(segment,dict):
        raise ValueError("missing segment receipt")
    start,end=source["start_ms"],source["end_ms"]
    first,last,n=(segment.get(k) for k in ("first_frame_source_ms","last_frame_source_ms","selected_frame_count"))
    if (segment.get("start_ms")!=start or segment.get("end_ms")!=end or
        segment.get("segment_video_sha256")!=video_hash or
        not isinstance(segment.get("original_video_sha256"),str) or
        not re.fullmatch(r"[a-f0-9]{64}",segment["original_video_sha256"]) or
        segment.get("method")!="ffmpeg_decode_trim_reencode_pts_reset" or
        any(type(x) is not int for x in (first,last,n)) or
        not start-1<=first<=last<=end+1 or first>start+250 or end-last>250 or n<=0 or
        not isinstance(segment.get("original_media"),dict) or
        not isinstance(segment["original_media"].get("duration_seconds"),(int,float)) or
        segment["original_media"]["duration_seconds"]*1000<end-0.001 or
        (frame_count is not None and frame_count!=n)):
        raise ValueError("invalid segment lineage")
