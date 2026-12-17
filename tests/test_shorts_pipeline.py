"""I3 unit tests and explicit local end-to-end acceptance."""
import json
import os
from pathlib import Path

import pytest

from basketball_tactics.shorts_source import normalize_shorts_url, source_descriptor, validate_source_descriptor
from basketball_tactics import shorts_pipeline as pipeline
from basketball_tactics.video_pipeline import sha256_file

URL = "https://www.youtube.com/shorts/E_xample123"
ID = "E_xample123"


@pytest.mark.parametrize("url", [
    "http://www.youtube.com/shorts/E_xample123",
    "https://youtube.com.evil.test/shorts/E_xample123",
    "https://youtube.com@evil.test/shorts/E_xample123",
    "https://youtube.com:443/shorts/E_xample123",
    "https://www.youtube.com/watch?v=E_xample123",
    "https://youtu.be/E_xample123",
    "https://www.youtube.com/playlist?list=abc",
    "https://www.youtube.com/shorts/short",
    "https://www.youtube.com/shorts/E_xample123/extra",
    "https://www.youtube.com/shorts/E_xample123\n",
])
def test_reject_invalid_url(url):
    with pytest.raises(ValueError):
        normalize_shorts_url(url)


def test_normalize_and_permission():
    assert normalize_shorts_url("https://m.youtube.com/shorts/" + ID + "?si=secret&list=discard#anchor") == (URL, ID)
    with pytest.raises(ValueError, match="permission"):
        source_descriptor(URL, "authorized_download", permission_attested=False)
    source = source_descriptor(URL, "authorized_download", permission_attested=True)
    assert source["source_association"] == "downloader_id_checked"
    assert validate_source_descriptor(source) == source
    with pytest.raises(ValueError, match="inconsistent"):
        validate_source_descriptor({**source, "video_id": "wrong"})
    fixture = source_descriptor("https://youtube.com/shorts/fixture0000", "fixture", permission_attested=True)
    assert fixture["source_association"] == "simulated_not_a_real_youtube_source"
    with pytest.raises(ValueError, match="fixture"):
        source_descriptor(URL, "fixture", permission_attested=True)
    with pytest.raises(ValueError, match="fixture"):
        source_descriptor(fixture["canonical_url"], "authorized_download", permission_attested=True)


def test_download_policy_metadata():
    data = {"id": ID, "duration": 12, "is_live": False,
            "live_status": "not_live", "availability": "public", "age_limit": 0}
    assert pipeline.metadata_summary(data, ID, 30) == {"id": ID, "duration_seconds": 12.0, "live": False}
    for bad in [{"id": "other"}, {"duration": 31}, {"duration": None}, {"is_live": True},
                {"availability": "private"}, {"age_limit": 18}, {"_type": "playlist"}]:
        with pytest.raises(ValueError):
            pipeline.metadata_summary({**data, **bad}, ID, 30)
    command = pipeline.downloader_base()
    for opt in ("--ignore-config", "--no-cookies", "--no-cookies-from-browser",
                "--no-playlist", "--no-remote-components", "--no-plugin-dirs"):
        assert opt in command


def test_permission_denied_does_not_download(tmp_path, monkeypatch):
    def forbidden(*a, **k):
        pytest.fail("permission check must precede acquisition")
    monkeypatch.setattr(pipeline, "authorized_download", forbidden)
    with pytest.raises(ValueError, match="permission"):
        pipeline.run_shorts(URL, mode="authorized_download", permission_attested=False, local_video=None,
                            output_dir=tmp_path/"out", legacy_root=tmp_path, nbacv=tmp_path/"missing",
                            ffprobe=tmp_path/"missing")
    assert not (tmp_path/"out").exists()


def test_mock_authorized_flow(tmp_path, monkeypatch):
    legacy = tmp_path/"legacy"
    legacy.mkdir()
    nbacv, ffprobe = legacy/"nbacv.exe", legacy/"ffprobe.exe"
    nbacv.write_bytes(b"fixture")
    ffprobe.write_bytes(b"fixture")

    def acquire(source, run, max_duration_s, timeout_s):
        assert source["video_id"] == ID and source["permission_attested"]
        target = run/"fixture.mp4"
        target.write_bytes(b"fake MP4 fixture (not a real downloaded video)")
        return target

    def probe(video, ffprobe, run, max_duration_s):
        return {"duration_seconds": 8, "width": 720, "height": 1280}

    def inner(video, *, output_dir, clip_id, video_source, **kwargs):
        assert clip_id == "shorts-" + ID
        assert video_source["acquisition_mode"] == "authorized_download"
        output_dir.mkdir()
        clip = output_dir/"fixture.json"
        clip.write_bytes(b"mock synthetic clip")
        return {"video_sha256": sha256_file(video), "manifest_path": "manifest.json",
                "clip_path": "fixture.json", "clip_sha256": sha256_file(clip),
                "tracking_sha256": "mock", "quality_summary": {"frame_count": 199}}

    monkeypatch.setattr(pipeline, "authorized_download", acquire)
    monkeypatch.setattr(pipeline, "probe_media", probe)
    monkeypatch.setattr(pipeline, "run_local_video", inner)
    out = tmp_path/"out"
    result = pipeline.run_shorts(URL, mode="authorized_download", permission_attested=True, local_video=None,
                                 output_dir=out, legacy_root=legacy, nbacv=nbacv, ffprobe=ffprobe)
    assert result["status"] == "passed" and result["downloaded"] is True
    assert all(x == "passed" for x in result["stages"].values())
    assert json.loads((out/"run_manifest.json").read_text()) == result


def test_actual_i3_run():
    supplied = os.environ.get("VIDEO_I3_RUN")
    if not supplied:
        pytest.skip("Set VIDEO_I3_RUN to actual Phase I3 output")
    root = Path(supplied)
    read = lambda path: json.loads((root/path).read_text(encoding="utf-8-sig"))
    receipt = read("run_manifest.json")
    assert receipt["phase"] == "I3" and receipt["status"] == "passed"
    assert all(v == "passed" for v in receipt["stages"].values())
    source = validate_source_descriptor(receipt["source"])
    inner = read("pipeline/run_manifest.json")
    assert inner["status"] == "passed" and inner["video_source"] == source
    assert inner["video_sha256"] == receipt["video_sha256"] == sha256_file(inner["video"])
    if source["acquisition_mode"] == "authorized_download":
        assert receipt["downloaded"] is True
        assert read("download_metadata.json")["id"] == source["video_id"]
        assert sha256_file(root/"media/source.mp4") == receipt["video_sha256"]
    else:
        assert receipt["downloaded"] is False
    clip = read(receipt["clip_path"])
    tracking = read("pipeline/tracking.json")
    assert clip["clip_id"] == "video-shorts-" + source["video_id"]
    assert clip["provenance"]["video_source"] == source
    assert clip["provenance"]["video_sha256"] == receipt["video_sha256"]
    assert sha256_file(root/receipt["clip_path"]) == receipt["clip_sha256"]
    assert sha256_file(root/"pipeline/tracking.json") == receipt["tracking_sha256"]
    assert clip["quality"]["summary"] == receipt["quality_summary"]
    assert len(clip["frames"]) == len(tracking["frames"]) > 0
    for original, converted in zip(tracking["frames"], clip["frames"], strict=True):
        assert original["frame_index"] == converted["frame_index"]
        assert original["t_ms"] == converted["t_ms"]
        assert original["ball"] is converted["ball"] is None
        assert len(original["players"]) == len(converted["players"])
        for p, q in zip(original["players"], converted["players"], strict=True):
            assert all(p[k] == q[k] for k in ("player_id", "team_id", "x", "y", "break_before"))
