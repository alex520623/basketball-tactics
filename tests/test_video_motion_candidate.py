import json
import os
from pathlib import Path

import pytest

from basketball_tactics.video_motion_candidate import construct_candidate,project_xy
from basketball_tactics.video_pipeline import sha256_file


def test_sparse_reprojection_does_not_mix_old_coordinates():
    before={"frames":[{"frame_index":i,"t_ms":i*40,"ball":None,
                       "players":[{"player_id":"A01","team_id":"A","x":11,"y":4,"break_before":i==0}]}
                      for i in range(5)]}
    rows=[{"frame_index":i,"player_id":"A01","team_id":"A","old_smoothed_ft":[11,4],
           "new_ft":[i+0.4,3],"break_before_original":False} for i in (1,2,4)]
    candidate=construct_candidate(before,rows,{1,2,4})
    assert [len(f["players"]) for f in candidate["frames"]]==[0,1,1,0,1]
    assert [candidate["frames"][i]["players"][0]["break_before"] for i in (1,2,4)]==[True,False,True]
    assert candidate["frames"][1]["players"][0]["x"]==1.4 and before["frames"][1]["players"][0]["x"]==11
    assert [f["t_ms"] for f in candidate["frames"]]==[0,40,80,120,160]
    with pytest.raises(ValueError):construct_candidate(before,rows,{1,2})


def test_projection_preserves_homogeneous_scaling():
    H=[[2,0,6],[0,2,4],[0,0,2]]
    assert project_xy(H,5,8)==(8,10)
    assert project_xy([[10*x for x in r] for r in H],5,8)==(8,10)
    with pytest.raises(ValueError):project_xy([[0,0,0],[0,0,0],[0,0,0]],5,8)


def test_actual_i4b3_motion():
    supplied=os.environ.get("VIDEO_I4B3_RUN")
    if not supplied:pytest.skip("Set VIDEO_I4B3_RUN to candidate directory")
    root=Path(supplied)
    motion=Path(os.environ["VIDEO_I4B3_MOTION"])
    i4b2=Path(os.environ["VIDEO_I4B2_RUN"])
    read=lambda p:json.loads(Path(p).read_text(encoding="utf-8-sig"))
    report=read(motion/"propagation_report.json")
    rec=read(root/"run_manifest.json")
    old=read(i4b2/"tracking.json")
    new=read(root/"tracking.json")
    rows=read(motion/"reprojected_points.json")["rows"]
    assert report["status"]=="completed" and rec["production_adopted"] is False
    assert rec["propagation_report_sha256"]==sha256_file(motion/"propagation_report.json")
    assert rec["tracking_sha256"]==sha256_file(root/"tracking.json")
    assert rec["points_sha256"]==sha256_file(motion/"reprojected_points.json")
    assert rec["source_i4b2_tracking_sha256"]==sha256_file(i4b2/"tracking.json")
    assert len(old["frames"])==len(new["frames"])==384
    assert all(f["t_ms"]==g["t_ms"] and f["frame_index"]==g["frame_index"] for f,g in zip(old["frames"],new["frames"],strict=True))
    assert new==construct_candidate(old,rows,set(report["eligible_frames"]))
    assert len(rows)==rec["summary"]["player_observations"]
    assert not any(f["players"] for i,f in enumerate(new["frames"]) if i not in set(report["eligible_frames"]))
    assert all(f["ball"] is None for f in new["frames"])
    if rows:
        assert rec["status"]=="candidate_created"
        clip_path=root/rec["clip_path"]
        assert sha256_file(clip_path)==rec["clip_sha256"]
        clip=read(clip_path)
        assert clip["quality"]["motion_experiment"]["production_adopted"] is False
    else:
        assert rec["status"]=="completed_no_eligible_observations" and not (root/"export").exists()
