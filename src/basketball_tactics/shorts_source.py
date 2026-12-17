"""Strict Shorts URL + provenance policy; this module performs no network access."""
from __future__ import annotations

import re
from urllib.parse import urlsplit


VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com"}
MODES = {"authorized_download", "local_mp4", "fixture"}
FIXTURE_ID = "fixture0000"


def normalize_shorts_url(url):
    """Return canonical URL and ID. Strip sharing parameters; accept no other host/path."""
    if not isinstance(url, str) or not url or any(ch.isspace() or ord(ch) < 32 for ch in url) or "\\" in url:
        raise ValueError("invalid Shorts URL")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc.lower() not in HOSTS:
        raise ValueError("expected HTTPS YouTube Shorts URL")
    match = re.fullmatch(r"/shorts/([A-Za-z0-9_-]{11})/?", parsed.path)
    if not match:
        raise ValueError("expected /shorts/<11-character video ID>")
    video_id = match.group(1)
    return f"https://www.youtube.com/shorts/{video_id}", video_id


def source_descriptor(url, mode, *, permission_attested):
    canonical, video_id = normalize_shorts_url(url)
    if mode not in MODES:
        raise ValueError("invalid acquisition mode")
    if type(permission_attested) is not bool or not permission_attested:
        raise ValueError("explicit permission to obtain/process this video is required")
    if (mode == "fixture") != (video_id == FIXTURE_ID):
        raise ValueError("fixture mode requires reserved fixture0000 ID; it never accesses YouTube")
    return {
        "kind": "youtube_shorts",
        "video_id": video_id,
        "canonical_url": canonical,
        "acquisition_mode": mode,
        "permission_attested": True,
        "source_association": {
            "authorized_download": "downloader_id_checked",
            "local_mp4": "user_asserted",
            "fixture": "simulated_not_a_real_youtube_source",
        }[mode],
    }


def validate_source_descriptor(source):
    if not isinstance(source, dict):
        raise ValueError("invalid Shorts source descriptor")
    if is_segment(source):
        expected = segment_descriptor(source.get("canonical_url"),source.get("acquisition_mode"),
                   permission_attested=source.get("permission_attested"),start_ms=source.get("start_ms"),
                   end_ms=source.get("end_ms"),local_id=source.get("video_id") if source.get("kind")=="local_video_segment" else None)
    else:
        expected = source_descriptor(source.get("canonical_url"), source.get("acquisition_mode"),
                                     permission_attested=source.get("permission_attested"))
    if source != expected:
        raise ValueError("invalid or inconsistent Shorts source descriptor")
    return expected

# I8: full-video sources with a selected, half-open time range.
MAX_SOURCE_SECONDS = 1200
SEGMENT_KINDS = {"youtube_video_segment", "local_video_segment"}
IMPORTED_CLIP_PATTERN = r"video-(?:shorts-[A-Za-z0-9_-]{11}|segment-(?:y-[A-Za-z0-9_-]{11}|l-[a-f0-9]{32})-[0-9]{1,7}-[0-9]{1,7})"


def normalize_youtube_url(url):
    from urllib.parse import parse_qs
    if not isinstance(url, str) or not url or any(ch.isspace() or ord(ch)<32 for ch in url) or "\\" in url:
        raise ValueError("invalid YouTube video URL")
    p = urlsplit(url)
    if p.scheme != "https":
        raise ValueError("HTTPS YouTube URL required")
    host = p.netloc.lower()
    if host in HOSTS and p.path == "/watch":
        values = parse_qs(p.query, keep_blank_values=True).get("v", [])
        video_id = values[0] if len(values)==1 else ""
    elif host in HOSTS and re.fullmatch(r"/shorts/[^/]+/?", p.path):
        video_id = p.path.strip("/").split("/")[1]
    elif host == "youtu.be":
        video_id = p.path.strip("/")
    else:
        raise ValueError("expected a single YouTube watch, youtu.be or Shorts URL")
    if not VIDEO_ID.fullmatch(video_id) or video_id == FIXTURE_ID:
        raise ValueError("invalid YouTube video ID")
    return f"https://www.youtube.com/watch?v={video_id}", video_id


def segment_descriptor(url, mode, *, permission_attested, start_ms, end_ms, local_id=None,
                       max_duration_s=180):
    if permission_attested is not True:
        raise ValueError("explicit permission to obtain/process this video is required")
    if (type(start_ms) is not int or type(end_ms) is not int or
            not 0 <= start_ms < end_ms <= MAX_SOURCE_SECONDS * 1000 or
            not 1000 <= end_ms-start_ms <= max_duration_s * 1000):
        raise ValueError(f"choose a range of 1–{max_duration_s}s within the first {MAX_SOURCE_SECONDS}s")
    if mode == "authorized_download" and local_id is None:
        canonical, video_id = normalize_youtube_url(url)
        kind, association = "youtube_video_segment", "downloader_id_checked"
    elif mode == "local_mp4" and url in (None, "") and isinstance(local_id,str) and re.fullmatch(r"[a-f0-9]{32}",local_id):
        canonical, video_id = None, local_id
        kind, association = "local_video_segment", "user_uploaded"
    else:
        raise ValueError("choose a single authorized YouTube source or uploaded MP4")
    return {"kind":kind, "video_id":video_id, "canonical_url":canonical, "acquisition_mode":mode,
            "permission_attested":True,"source_association":association,"start_ms":start_ms,"end_ms":end_ms}


def is_segment(source):
    return isinstance(source,dict) and source.get("kind") in SEGMENT_KINDS


def raw_clip_id(source):
    if not is_segment(source):
        return "shorts-" + source["video_id"]
    prefix = "y" if source["kind"]=="youtube_video_segment" else "l"
    return f"segment-{prefix}-{source['video_id']}-{source['start_ms']}-{source['end_ms']}"


def imported_clip_id(source):
    return "video-" + raw_clip_id(source)
