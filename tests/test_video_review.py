"""I4B1 review evidence unit and real-run checks (OpenCV is not needed for tests)."""
import json
import os
from pathlib import Path

import pytest

from scripts.export_i4b_review import audit_raw, select_evidence, sha, court_segments


def test_audit_matches_raw_and_smoothed_without_inventing_data():
    tracks={"tracks":[{"track_id":4,"role":"team_0",
        "court_trajectory_cm":[[0,100,100],[1,-1,100],[2,80,120],[3,20,20]],
        "court_trajectory_smoothed_cm":[[0,110,100,0,0],[1,-2,100,0,0],
                                          [2,-1,120,0,0],[3,21,21,1,0]]},
        {"track_id":8,"role":"referee","court_trajectory_cm":[[0,10,10]],
         "court_trajectory_smoothed_cm":[[0,10,10,0,0]]}]}
    cal={str(i):{"H":[[1,0,0],[0,1,0],[0,0,1]]} for i in range(4)}
    counts,frames,points=audit_raw(tracks,cal,4)
    assert counts=={"smoothed_in":1,"raw_in_smoothed_in":1,"smoothed_out":2,
                    "raw_out_smoothed_out":1,"raw_in_smoothed_out":1}
    assert frames[1]["smoothed_out"]==1 and frames[3]=={}
    assert [p[0] for p in points[0]]==[4]


def test_review_selection_keeps_near_misses_and_rejected_frames():
    n=60
    per=[{} for _ in range(n)]
    per[21]={"smoothed_out":9}
    rows=[{"accepted":i!=32,"original_player_count":1} for i in range(n)]
    scan={"histogram_threshold":.45,"gray_difference_threshold":.18,
          "frame_pair_scores":[{"frame_index":i,"histogram_distance":.44 if i==47 else .05,
                              "mean_abs_gray_difference":.36 if i==47 else .02,"candidate":False}
                             for i in range(1,n)]}
    samples,pairs=select_evidence(n,per,rows,scan)
    assert {0,21,32,59}.issubset({s["frame_index"] for s in samples})
    assert pairs[0]["frame_index"]==47 and not pairs[0]["candidate"]
    assert pairs[0]["joint_threshold_ratio"]<1
    assert len({s["frame_index"] for s in samples})==len(samples)
    assert all(abs(a["frame_index"]-b["frame_index"])>=5
               for i,a in enumerate(pairs) for b in pairs[i+1:])


def test_template_segments_within_court():
    segs=list(court_segments())
    assert len(segs)==440
    assert all(0<=x<=2865 and 0<=y<=1524 for s in segs for x,y in s)


def test_actual_i4b1_review():
    supplied=os.environ.get("VIDEO_I4B1_REVIEW")
    if not supplied:
        pytest.skip("Set VIDEO_I4B1_REVIEW to the locally generated review directory")
    root=Path(supplied)
    read=lambda p:json.loads(Path(p).read_text(encoding="utf-8-sig"))
    r=read(root/"review_manifest.json")
    i3=read(Path(os.environ["VIDEO_I3_RUN"])/"run_manifest.json")
    i4=read(Path(os.environ["VIDEO_I4A_RUN"])/"run_manifest.json")
    assert r["phase"]=="I4B1" and r["status"]=="passed"
    assert r["classification"]=="visual_review_evidence_not_ground_truth"
    assert r["video_sha256"]==i3["video_sha256"]==i4["video_sha256"]
    assert r["source_i3_tracking_sha256"]==i3["tracking_sha256"]
    assert r["source_i4a_report_sha256"]==i4["report_sha256"]
    assert r["source_i4a_clip_sha256"]==i4["clip_sha256"]
    assert r["source_scene_sha256"]==i4["scene_scan_sha256"]
    assert r["frame_count"]==i3["quality_summary"]["frame_count"]
    assert r["raw_vs_smoothed_counts"]["smoothed_in"]==i3["quality_summary"]["player_observations"]
    expected=set()
    for item in r["samples"]:
        assert 0<=item["frame_index"]<r["frame_count"]
        expected.update([item["original_image"],item["comparison_image"]])
    for item in r["near_cut_pairs"]:
        assert 0<item["frame_index"]<r["frame_count"]
        expected.add(item["review_image"])
    assert set(r["files_sha256"])==expected
    assert len(expected)==2*len(r["samples"])+len(r["near_cut_pairs"])
    for name,h in r["files_sha256"].items():
        path=(root/name).resolve()
        assert path.is_relative_to(root.resolve()) and sha(path)==h
        assert path.read_bytes().startswith(b"\xff\xd8")
