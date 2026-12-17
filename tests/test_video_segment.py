"""I8: source ranges, CPU extraction, compatibility, and loopback request validation."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from basketball_tactics.shorts_source import (normalize_youtube_url, segment_descriptor,
    validate_source_descriptor, raw_clip_id, imported_clip_id, IMPORTED_CLIP_PATTERN)
from basketball_tactics.video_segment import trim_command, extract_segment, validate_segment_receipt
from basketball_tactics.shorts_pipeline import probe_media
from basketball_tactics.video_adapter import make_export
from basketball_tactics.video_pipeline import sha256_file
from test_web_import import make_manager, wait_finished, request, web_server, real_seeds
import re

URL="https://www.youtube.com/watch?v=E_xample123"
LOCAL="a"*32


def segment(start=8000,end=18000):
    return segment_descriptor(URL,"authorized_download",permission_attested=True,start_ms=start,end_ms=end)


def test_range_url_and_ids():
    assert normalize_youtube_url("https://youtu.be/E_xample123?si=foo")[0]==URL
    assert normalize_youtube_url(URL+"&list=anything")[0]==URL
    assert normalize_youtube_url("https://www.youtube.com/shorts/E_xample123")[0]==URL
    s=segment()
    assert validate_source_descriptor(s)==s
    assert imported_clip_id(s)!=imported_clip_id(segment(9000,18000))
    assert re.fullmatch(IMPORTED_CLIP_PATTERN,imported_clip_id(s))
    local=segment_descriptor(None,"local_mp4",permission_attested=True,start_ms=0,end_ms=8000,local_id=LOCAL)
    assert local["canonical_url"] is None and validate_source_descriptor(local)==local
    assert re.fullmatch(IMPORTED_CLIP_PATTERN,imported_clip_id(local))


@pytest.mark.parametrize("url",["http://youtube.com/watch?v=E_xample123","https://youtube.com.evil.test/watch?v=E_xample123",
    "https://youtube.com/watch?v=E_xample123&v=12345678901","https://youtube.com/playlist?list=foo",
    "https://youtube.com:443/watch?v=E_xample123"])
def test_url_rejections(url):
    with pytest.raises(ValueError):
        normalize_youtube_url(url)


@pytest.mark.parametrize("start,end",[(True,10000),(-1,10000),(10000,10000),(15000,8000),
    (0,999),(0,31000),(0.5,10000),(0,1200001)])
def test_range_rejections(start,end):
    with pytest.raises(ValueError):
        segment_descriptor(URL,"authorized_download",permission_attested=True,start_ms=start,end_ms=end,max_duration_s=30)


def test_trim_command_is_precise_reencode():
    args=trim_command("ffmpeg","source.mp4","segment.mp4",segment())
    assert "trim=start=8.000:end=18.000" in args[args.index("-vf")+1]
    assert "showinfo" in args[args.index("-vf")+1]
    assert args[args.index("-c:v")+1]=="libx264"
    assert args[-1]=="segment.mp4"


def test_cpu_real_trim_exact_25fps(tmp_path):
    # This is generated test media, not real basketball video. Never runs CV/GPU.
    ffmpeg,ffprobe=shutil.which("ffmpeg"),shutil.which("ffprobe")
    assert ffmpeg and ffprobe, "I8 requires both ffmpeg and ffprobe on PATH"
    src=tmp_path/"source.mp4"
    subprocess.run([ffmpeg,"-hide_banner","-loglevel","error","-nostdin","-n","-f","lavfi",
                    "-i","testsrc2=size=320x180:rate=25","-t","22","-c:v","libx264",
                    "-pix_fmt","yuv420p",str(src)],check=True,timeout=120)
    probe_dir=tmp_path/"probe";probe_dir.mkdir()
    original=probe_media(src,ffprobe,probe_dir,1200)
    out=tmp_path/"segment.mp4"
    r=extract_segment(src,out,segment(),original_media=original,log=tmp_path/"trim.log",timeout_s=120)
    assert r["first_frame_source_ms"]==8000 and r["last_frame_source_ms"]==17960
    assert r["selected_frame_count"]==250
    assert r["original_video_sha256"]==sha256_file(src) and r["segment_video_sha256"]==sha256_file(out)
    validate_segment_receipt(segment(),r,sha256_file(out),250)
    frames=subprocess.check_output([ffprobe,"-v","error","-select_streams","v:0","-show_frames",
      "-show_entries","frame=best_effort_timestamp_time","-of","json",str(out)],timeout=60)
    ts=[float(f["best_effort_timestamp_time"]) for f in json.loads(frames)["frames"]]
    assert len(ts)==250 and ts[0]==0 and abs(ts[-1]-9.96)<1e-4
    with pytest.raises(ValueError,match="exceeds"):
        extract_segment(src,tmp_path/"bad.mp4",segment(19000,25000),original_media=original,
                        log=tmp_path/"bad.log",timeout_s=30)


def test_segment_export_keeps_source_timestamp():
    src=segment()
    data={"clip_id":raw_clip_id(src),"source_video":"source.mp4","video_start_ms":8000,
          "coordinate_system":{"unit":"ft","court_length":94,"court_width":50,"origin":"top_left","x_direction":"right","y_direction":"down"},
          "teams":[{"team_id":"A","name":"A"},{"team_id":"B","name":"B"}],
          "frames":[{"frame_index":i,"t_ms":i*40,"players":[{"player_id":"A01","team_id":"A","x":15,"y":20,"break_before":i==0}],"ball":None} for i in range(2)]}
    manifest,clip=make_export(data,source_name="tracking.json",source_sha256="a"*64,
                               video_sha256="b"*64,video_source=src)
    assert manifest["clips"][0]["clip_id"]==imported_clip_id(src)
    assert [f["source_timestamp_ms"] for f in clip["frames"]]==[8000,8040]
    assert [f["t_ms"] for f in clip["frames"]]==[0,40]
    assert clip["provenance"]["video_source"]==src


def test_range_api_and_local_no_url(tmp_path,web_server):
    calls=[]
    def stop(**kw):
        calls.append(kw)
        raise RuntimeError("fixture intentionally stops before video processing")
    m=make_manager(tmp_path,stop);server=web_server(m)
    headers={"Content-Type":"application/json","X-Requested-With":"basketball-tactics"}
    assert request(server,"/api/import/jobs","POST",json.dumps({"url":URL,"permission":True,"start_ms":0,"end_ms":31000}),headers)[0]==400
    assert request(server,"/api/import/jobs","POST",json.dumps({"url":URL,"permission":True,"start_ms":8000,"end_ms":18000}),headers)[0]==202
    assert wait_finished(m)["state"]=="failed"
    assert calls[0]["segment_source"]==segment()
    local_headers={"Content-Type":"video/mp4","X-Requested-With":"basketball-tactics","X-Import-Permission":"true",
       "X-Range-Start-Ms":"8000","X-Range-End-Ms":"18000"}
    assert request(server,"/api/import/local","POST",b"fixture",local_headers)[0]==202
    assert wait_finished(m)["state"]=="failed"
    assert calls[1]["url"] is None and calls[1]["segment_source"]["kind"]=="local_video_segment"
    assert calls[1]["local_video"].name=="source.mp4"
    assert calls[1]["local_video"].read_bytes()==b"fixture"
    assert request(server,"/api/import/local","POST",b"fixture",{**local_headers,"X-Range-End-Ms":"0"})[0]==400


def test_segment_publication_and_restart(tmp_path,web_server,real_seeds):
    """A labelled mock segment is built from existing real JSON only; no new CV claim."""
    from basketball_tactics.web_import import verify_result, ImportManager
    old,entry=verify_result(real_seeds[0])
    s=segment(8000,32200);cid=imported_clip_id(s)
    root=tmp_path/"mock_segment_result";root.mkdir()
    # Rebind a copy to a synthetic time-offset descriptor just for API mechanics.
    receipt=json.loads(json.dumps(old))
    receipt["source"]=s
    receipt["segment"]={"start_ms":8000,"end_ms":32200,"first_frame_source_ms":8000,
        "last_frame_source_ms":8000+entry["duration_ms"],"selected_frame_count":entry["frame_count"],
        "original_video_sha256":"d"*64,"segment_video_sha256":old["video_sha256"],
        "original_media":{"duration_seconds":40},"method":"ffmpeg_decode_trim_reencode_pts_reset"}
    receipt["outputs"]["viewer_clip"]["path"]=f"screened/export/clips/{cid}.json"
    for key in ("tracking","viewer_manifest","viewer_clip","quality_report","ball_image_observations","scene_scan"):
        original=real_seeds[0]/old["outputs"][key]["path"]
        dest=root/receipt["outputs"][key]["path"];dest.parent.mkdir(parents=True,exist_ok=True)
        if key=="tracking":
            data=json.loads(original.read_bytes());data["clip_id"]=raw_clip_id(s);data["video_start_ms"]=8000
            dest.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
        elif key=="viewer_manifest":
            data=json.loads(original.read_bytes());data["clips"][0].update(clip_id=cid,path=f"clips/{cid}.json")
            dest.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
        elif key=="viewer_clip":
            data=json.loads(original.read_bytes());data["clip_id"]=cid
            data["provenance"].update(source_clip_id=raw_clip_id(s),video_start_ms=8000,video_source=s,
                                      source_file_sha256=receipt["outputs"]["tracking"]["sha256"])
            data["timeline"]["source_timestamp_origin_ms"]=8000
            for f in data["frames"]:f["source_timestamp_ms"]+=8000
            dest.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
        else:shutil.copyfile(original,dest)
        receipt["outputs"][key]["sha256"]=sha256_file(dest)
    (root/"import_manifest.json").write_text(json.dumps(receipt),encoding="utf-8")
    verified,e=verify_result(root)
    assert e["clip_id"]==cid
    def fake(**kw):
        assert kw["segment_source"]==s
        shutil.copytree(root,kw["output_dir"])
    m=make_manager(tmp_path,fake);server=web_server(m)
    headers={"Content-Type":"application/json","X-Requested-With":"basketball-tactics"}
    assert request(server,"/api/import/jobs","POST",json.dumps({"url":URL,"permission":True,"start_ms":8000,"end_ms":32200}),headers)[0]==202
    assert wait_finished(m)["state"]=="passed"
    assert request(server,"/data/"+e["path"])[0]==200
    status,_,raw=request(server,"/api/video-analysis/evidence/"+cid)
    assert status==200
    body=json.loads(raw);assert body["packet"]["source_window"]["requested_start_ms"]==8000
    assert body["packet"]["source"]["original_video_sha256"]=="d"*64
    second=ImportManager(m.root,m.legacy_root)
    assert second.catalog()[0]["clip_id"]==cid
    assert request(server,"/api/import/jobs","POST",json.dumps({"url":URL,"permission":True,"start_ms":8000,"end_ms":32200}),headers)[0]==409


def test_cpu_webm_hd_trim_preserves_resolution(tmp_path):
    ffmpeg,ffprobe=shutil.which("ffmpeg"),shutil.which("ffprobe")
    assert ffmpeg and ffprobe, "FFmpeg and ffprobe required"
    encoders=subprocess.check_output([ffmpeg,"-hide_banner","-encoders"],stderr=subprocess.STDOUT,text=True)
    if "libvpx-vp9" not in encoders:
        pytest.skip("local FFmpeg lacks VP9 encoder; actual decoder/YouTube import remains to be verified")
    source=tmp_path/"source.webm"
    subprocess.run([ffmpeg,"-hide_banner","-loglevel","error","-y","-f","lavfi","-i",
                    "testsrc2=size=1280x720:rate=25","-t","2","-an","-c:v","libvpx-vp9",
                    "-deadline","realtime","-cpu-used","8","-b:v","1M",str(source)],check=True,timeout=120)
    probe_dir=tmp_path/"probe";probe_dir.mkdir()
    original=probe_media(source,ffprobe,probe_dir,1200,max_bytes=1024*1024*1024,allow_webm=True)
    assert (original["width"],original["height"])==(1280,720)
    out=tmp_path/"segment.mp4"; desc=segment(400,1600)
    r=extract_segment(source,out,desc,original_media=original,log=tmp_path/"trim.log",timeout_s=120)
    out_probe=tmp_path/"out_probe"; out_probe.mkdir()
    final=probe_media(out,ffprobe,out_probe,2)
    assert (final["width"],final["height"],final["codec"])==(1280,720,"h264")
    assert r["first_frame_source_ms"]==400 and r["selected_frame_count"]==30
    validate_segment_receipt(desc,r,sha256_file(out),30)
