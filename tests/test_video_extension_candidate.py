import json,os
from pathlib import Path
import pytest
from basketball_tactics.video_extension_candidate import make_sparse,validate_intervals
from basketball_tactics.video_pipeline import sha256_file


def test_recovery_no_mixing_and_unique_detections():
    old={"frames":[{"frame_index":i,"t_ms":i*40,"ball":None,"players":[]} for i in range(4)]}
    rows=[{"frame_index":i,"player_id":"A01","team_id":"A","new_ft":[x,5],
           "detector_index":1,"source_segment":s,"prior_break_before":False}
          for i,x,s in [(0,2,1),(1,2.1,1),(2,6,1),(3,6.1,2)]]
    after=make_sparse(old,rows,{0,1,2,3})
    assert [f["players"][0]["break_before"] for f in after["frames"]]==[True,False,True,True]
    assert all(not f["players"] for f in old["frames"])
    extra={**rows[0],"player_id":"B01","team_id":"B"}
    with pytest.raises(ValueError):make_sparse(old,rows+[extra],{0,1,2,3})


def test_interval_stops_after_failed_checkpoint():
    rr={"eligible_frames":list(range(164,314)),"checkpoints":[]}
    for start,target,attempt,passed in [(195,164,True,True),(164,115,True,False),(164,55,False,False),
                                       (164,0,False,False),(274,313,True,True)]:
        rr["checkpoints"].append({"start_frame":start,"checkpoint_frame":target,"attempted":attempt,"reached":passed,
            "passed":passed,"candidate_line_error":{"mean_px":2,"max_px":4},"prior_line_error":{"mean_px":9}})
    assert validate_intervals(rr)==set(range(164,314))


def test_actual_i4b4_candidate():
    supplied=os.environ.get("VIDEO_I4B4_RUN")
    if not supplied:pytest.skip("Set VIDEO_I4B4_RUN to candidate directory")
    root=Path(supplied);motion=Path(os.environ["VIDEO_I4B4_MOTION"]);i4b2=Path(os.environ["VIDEO_I4B2_RUN"])
    read=lambda p:json.loads(Path(p).read_text(encoding="utf-8-sig"))
    rec=read(root/"run_manifest.json");report=read(motion/"extension_report.json")
    rows=read(motion/"recovered_points.json")["rows"];old=read(i4b2/"tracking.json")
    assert rec["production_adopted"] is False and rec["extension_report_sha256"]==sha256_file(motion/"extension_report.json")
    assert rec["points_sha256"]==sha256_file(motion/"recovered_points.json")
    eligible=validate_intervals(report)
    assert set(range(195,275))<=eligible<=set(range(314))
    assert len(rows)==rec["summary"]["player_observations"]
    for name,key,subset in [("tracking.json","tracking_sha256",rows),("conservative_tracking.json","conservative_tracking_sha256",
                              [p for p in rows if p["classification"]=="retained_i4b2"])]:
        path=root/name
        assert sha256_file(path)==rec[key]
        doc=read(path);assert doc==make_sparse(old,subset,eligible)
        assert len(doc["frames"])==384 and all(f["t_ms"]==g["t_ms"] for f,g in zip(doc["frames"],old["frames"],strict=True))
        assert all(f["ball"] is None and (i in eligible or not f["players"]) for i,f in enumerate(doc["frames"]))
    if rows:
        assert rec["status"]=="candidate_created" and sha256_file(root/rec["clip_path"])==rec["clip_sha256"]
    else:
        assert rec["status"]=="completed_no_eligible_observations" and not (root/"export").exists()
