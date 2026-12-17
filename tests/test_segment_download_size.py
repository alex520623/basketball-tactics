"""I8R1 download format/size policy tests; subprocesses are mocked, no network."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from basketball_tactics import shorts_pipeline as p
from basketball_tactics.shorts_source import segment_descriptor

VID="E_xample123"
URL="https://www.youtube.com/watch?v="+VID
M=1024*1024


def fmt(fid, h, **kwargs):
    return {"format_id":fid,"ext":"mp4","vcodec":"avc1.640028","height":h,
            "width":h*16//9,"fps":30,**kwargs}


def src():
    return segment_descriptor(URL,"authorized_download",permission_attested=True,start_ms=8000,end_ms=14000)


def test_candidates_size_policy_and_order():
    # A 552s highlight may need >200 MiB at native HD. 1 GiB stays bounded.
    data={"formats":[fmt("oversize",1080,filesize=1025*M),
                     fmt("approx_bad",1080,filesize_approx=901*M),
                     fmt("1080known",1080,filesize=380*M),
                     fmt("720known",720,filesize=250*M),
                     fmt("480estimated",480,tbr=1200),
                     fmt("1080unknown",1080),
                     fmt("vp9",1080,ext="webm",vcodec="vp9",filesize=300*M),
                     fmt("av1",1080,vcodec="av01.0.08M.08",filesize=420*M),
                     fmt("too_low",360,filesize=30*M),
                     fmt("drm",1080,has_drm=True,filesize=90*M),
                     fmt("bad/selector",1080,filesize=90*M)]}
    result=p.segment_download_candidates(data,552)
    assert [r["format_id"] for r in result]==["vp9","1080known","av1","1080unknown","720known","480estimated"]
    assert result[-1]["size_basis"]=="estimated_bitrate" and result[-1]["estimated_bytes"]==82_800_000
    assert result[0]["ext"]=="webm" and result[0]["height"]==1080
    assert [r["format_id"] for r in p.bounded_quality_attempts(result)]==["vp9","720known","480estimated"]
    assert p.segment_download_candidates({"formats":None},552)==[]
    assert p.MAX_SEGMENT_SOURCE_BYTES==1024*M and p.MAX_BYTES==200*M


def test_incomplete_then_success(tmp_path,monkeypatch):
    calls=[]
    # Same failure as I8B: process exited zero, stdout is empty, only .part.
    def mock_run(command,**kwargs):
        fid=command[command.index("--format")+1]
        output=Path(command[command.index("--output")+1].replace("%(ext)s","mp4"))
        calls.append(fid)
        assert command[command.index("--max-filesize")+1]==str(p.MAX_SEGMENT_SOURCE_BYTES)
        if len(calls)==1:
            output.with_suffix(".mp4.part").write_bytes(b"unconfirmed partial")
            return SimpleNamespace(returncode=0,stdout=b"")
        output.write_bytes(b"completed test artifact")
        return SimpleNamespace(returncode=0,stdout=(VID+"\n").encode())
    monkeypatch.setattr(p.subprocess,"run",mock_run)
    result=p._download_segment_source(src(),tmp_path,["yt-dlp"],{"formats":[
        fmt("137",1080,filesize=180*M),fmt("136",720,filesize=120*M)]},552,1200,30)
    assert calls==["137","136"]
    assert result==tmp_path/"media/source.mp4" and result.read_bytes()==b"completed test artifact"
    diagnostic=json.loads((tmp_path/"download_attempts.json").read_bytes())
    assert diagnostic["status"]=="passed" and diagnostic["selected_format"]["format_id"]=="136"
    first=diagnostic["attempts"][0]
    assert first["status"]=="retryable_incomplete" and first["partial_bytes"]>0
    assert first["stdout_empty"] and not first["stdout_id_confirmed"]
    assert not list((tmp_path/"download_attempts/attempt_1").glob("*.part"))


def test_wrong_id_fails_closed(tmp_path,monkeypatch):
    calls=[]
    def mock_run(command,**kwargs):
        output=Path(command[command.index("--output")+1].replace("%(ext)s","mp4"))
        output.write_bytes(b"not source verified")
        calls.append(command)
        return SimpleNamespace(returncode=0,stdout=b"other_video")
    monkeypatch.setattr(p.subprocess,"run",mock_run)
    with pytest.raises(RuntimeError,match="confirm"):
        p._download_segment_source(src(),tmp_path,["yt-dlp"],{"formats":[
            fmt("137",1080,filesize=180*M),fmt("136",720,filesize=120*M)]},552,1200,30)
    assert len(calls)==1 and not (tmp_path/"media/source.mp4").exists()
    assert json.loads((tmp_path/"download_attempts.json").read_bytes())["status"]=="failed_unconfirmed_or_downloader_error"


def test_bounded_fallback_and_no_publication(tmp_path,monkeypatch):
    calls=[]
    def mock_run(command,**kwargs):
        output=Path(command[command.index("--output")+1].replace("%(ext)s","mp4"))
        calls.append(command)
        output.with_suffix(".mp4.part").write_bytes(b"part")
        return SimpleNamespace(returncode=0,stdout=b"")
    monkeypatch.setattr(p.subprocess,"run",mock_run)
    data={"formats":[fmt(str(i),1080,filesize=(100+i)*M) for i in range(4)]}
    with pytest.raises(RuntimeError,match="bounded"):
        p._download_segment_source(src(),tmp_path,["yt-dlp"],data,552,1200,30)
    assert len(calls)==3 and not (tmp_path/"media/source.mp4").exists()
    assert json.loads((tmp_path/"download_attempts.json").read_bytes())["status"]=="failed_size_or_incomplete"


def test_oversize_rejected_before_transfer(tmp_path,monkeypatch):
    def forbidden(*args,**kwargs):
        pytest.fail("oversize format must not be downloaded")
    monkeypatch.setattr(p.subprocess,"run",forbidden)
    with pytest.raises(ValueError,match="size budget"):
        p._download_segment_source(src(),tmp_path,["yt-dlp"],
            {"formats":[fmt("137",1080,filesize=1025*M)]},552,1200,30)
    assert json.loads((tmp_path/"download_attempts.json").read_bytes())["status"]=="failed_no_suitable_format"


def test_webm_native_source_download_mock(tmp_path,monkeypatch):
    def fake(command, **kwargs):
        output=Path(command[command.index("--output")+1].replace("%(ext)s","webm"))
        assert command[command.index("--format")+1]=="248"
        output.write_bytes(b"mock verified original")
        return SimpleNamespace(returncode=0,stdout=(VID+"\n").encode())
    monkeypatch.setattr(p.subprocess,"run",fake)
    data={"formats":[fmt("248",1080,ext="webm",vcodec="vp9",filesize=300*M),
                     fmt("135",480,filesize=55*M)]}
    result=p._download_segment_source(src(),tmp_path,["yt-dlp"],data,552,1200,30)
    assert result==tmp_path/"media/source.webm"
    log=json.loads((tmp_path/"download_attempts.json").read_bytes())
    assert log["selected_format"]["height"]==1080 and log["selected_below_720p"] is False


def test_webm_container_probe_is_authorized_source_only(tmp_path,monkeypatch):
    video=tmp_path/"source.webm"; video.write_bytes(b"fixture")
    monkeypatch.setattr(p,"run_json",lambda *a,**k:{
        "streams":[{"codec_type":"video","codec_name":"vp9","width":1920,"height":1080,"duration":"N/A","avg_frame_rate":"30/1"}],
        "format":{"format_name":"matroska,webm","duration":"552.3"}})
    with pytest.raises(ValueError,match="expected"):
        p.probe_media(video,"ffprobe",tmp_path,1200)
    media=p.probe_media(video,"ffprobe",tmp_path,1200,max_bytes=p.MAX_SEGMENT_SOURCE_BYTES,allow_webm=True)
    assert media["height"]==1080 and media["duration_seconds"]==552.3
    assert media["avg_frame_rate"]=="30/1"
    with pytest.raises(ValueError,match="exceeds"):
        p.probe_media(video,"ffprobe",tmp_path,180,max_bytes=p.MAX_SEGMENT_SOURCE_BYTES,allow_webm=True)
