"""Offline acceptance: image-only smoothing and consent-gated mock tactical review."""
from copy import deepcopy
import hashlib
import http.client
import json
import os
from pathlib import Path
import threading

import pytest

from basketball_tactics.video_ball_image_track import build_image_track, build_verified_image_track
from basketball_tactics.video_ball_projection import build_verified_proxy
from basketball_tactics.video_evidence import build_packet, VideoReviewService, canonical_bytes, MAX_PACKET_BYTES
from basketball_tactics.video_hypothesis import SCOPE, augment_packet
from basketball_tactics.llm import GeminiConfig, ReviewError
from basketball_tactics.web_import import ImportManager, verify_result
from basketball_tactics.preview import create_server


def tiny_pixel_fixture():
    times=[0,40,80,120,160,200,240,280,320,360]
    frames=[{"frame_index":i,"t_ms":t,"shot_id":1 if i<6 else 2} for i,t in enumerate(times)]
    rows=[]
    for i,x,y in [(0,100,200),(1,105,194),(3,115,184),(4,120,180),(7,200,300),(9,210,310)]:
        rows.append({"frame_index":i,"t_ms":times[i],"image_xy_px":[x,y],
                     "detector_confidence":.82,"status":"rejected",
                     "rejection_reason":"projection_outside_court"})
    return {"kind":"video-ball-plane-proxy-1.0.0","policy":{"accuracy_validated":False},
            "clip_id":"fixture","source_hashes":{},"frames":frames,"ball_image_audit":rows,
            "shots":[{"start_frame_index":0,"end_frame_index":5},{"start_frame_index":6,"end_frame_index":9}]}


def test_image_trajectory_retains_rejected_court_candidates_and_no_cross_cut():
    p=tiny_pixel_fixture();before=deepcopy(p)
    d=build_image_track(p,1920,1080)
    assert p==before
    assert d["summary"]["r5_outside_court_anchors_retained_in_image"]==6
    assert d["frames"][2]["position_source"]=="rts_between_measurements"
    assert d["frames"][5]["filtered_image_xy_px"] is None
    assert d["frames"][6]["filtered_image_xy_px"] is None
    assert d["frames"][7]["break_before"] is True
    assert d["frames"][7]["chain_id"]!=d["frames"][4]["chain_id"]
    assert d["policy"]["use_for_tactical_evidence"] is False
    assert d["policy"]["court_projection"]=="not_performed"


def test_good_actual_segment_and_mock_llm(tmp_path,monkeypatch):
    root=Path(os.environ["VIDEO_I10R7_SEGMENT"])
    out=Path(os.environ["VIDEO_I10R7_ARTIFACT_DIR"])
    receipt,entry=verify_result(root)
    before=(root/"import_manifest.json").read_bytes()
    d=build_verified_image_track(root)
    assert d["summary"]["raw_pixel_observations"]==receipt["summary"]["ball_pixel_observations"]
    assert all(row["filtered_image_xy_px"] is None or
               0<=row["filtered_image_xy_px"][0]<d["image_width"] and
               0<=row["filtered_image_xy_px"][1]<d["image_height"] for row in d["frames"])
    if entry["clip_id"]=="video-segment-y-rbAhT_o--jQ-8000-14000":
        assert d["r5_sha256"]=="e84b520b0b1fd803d96a792560a02bd9ee4df22dc6999ed7128b1cbae9cc1e16"
        assert d["summary"]["r5_outside_court_total"]==35
        # This measures selection, not correctness; log outcome, do not force recall.
    (out/"segment_ball_image_rts.json").write_text(json.dumps(d,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    legacy=tmp_path/"legacy";legacy.mkdir()
    def forbidden(**kw):raise AssertionError("No GPU/download")
    m=ImportManager(tmp_path/"jobs",legacy,runner=forbidden)
    m.seed(root)
    cid=entry["clip_id"]
    c,q,h=m.evidence_documents(cid)
    baseline=build_packet(c,q,h)
    proxy=build_verified_proxy(root)
    assert augment_packet(baseline,proxy)["scope"]==SCOPE
    calls=[]
    def fake(payload,config):
        remote=json.loads(payload["contents"][0]["parts"][0]["text"])
        assert remote["scope"]==SCOPE
        assert remote["clip_id"]=="clip-local" and "source" not in remote and "source_window" not in remote
        assert "H-*" in payload["systemInstruction"]["parts"][0]["text"]
        h_id=next(a["evidence_id"] for a in remote["actions"] if a["kind"]=="reconstructed_window")
        calls.append(remote)
        return {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(
            {"clip_id":"clip-local","summary":"攻方弧頂組織，弱側拉開。觀測完整度不足。",
             "observations":[{"text":"守方側翼站位緊密。","evidence_ids":["E-COVERAGE"]}],
             "interpretations":[{"text":"球側協防向高位收縮，弱側球員保持接應。","evidence_ids":[h_id]}],
             "conditional_suggestions":[],"limitations":["補全未驗證"]},ensure_ascii=False)}]}}]}
    service=VideoReviewService(m.evidence_documents,hypothesis_loader=m.tactical_hypothesis_document,
        transport=fake,config_loader=lambda:GeminiConfig("mock-key"))
    packet,digest=service.packet(cid)
    assert packet["scope"]==SCOPE and packet["tactical_gate"]["status"]=="hypothesis_only"
    assert packet["actions"][:len(baseline["actions"])]==baseline["actions"]
    assert packet["source"]["reconstruction_sha256"]==d["r5_sha256"]
    assert len(canonical_bytes(packet))<=MAX_PACKET_BYTES
    assert not calls
    with pytest.raises(ReviewError):service.analyze(cid,digest,False)
    with pytest.raises(ReviewError):service.analyze(cid,"0"*64,True)
    assert not calls
    def send_http(server,method,path,body=None,headers=None):
        conn=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=180)
        try:
            conn.request(method,path,body=body,headers=headers or {})
            res=conn.getresponse();return res.status,json.loads(res.read())
        finally:conn.close()
    with create_server(None,port=0,import_manager=m,video_review_service=service) as srv:
        thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
        try:
            status,body=send_http(srv,"GET","/api/video-analysis/evidence/"+cid)
            assert status==200 and body["packet"]==packet and body["input_evidence_sha256"]==digest and not calls
            payload=json.dumps({"clip_id":cid,"input_evidence_sha256":digest,"consent":True})
            status,review=send_http(srv,"POST","/api/video-analysis/review",payload,
                {"Content-Type":"application/json","X-Requested-With":"basketball-tactics"})
            assert status==200 and len(calls)==1 and review["interpretation_scope"]=="hypothesis_only"
            assert review["validation"]["semantic_accuracy_verified"] is False
            assert service.analyze(cid,digest,True)["cached"] and len(calls)==1
        finally:
            srv.shutdown();thread.join(timeout=5)
    (out/"segment_hypothesis_packet.json").write_text(json.dumps(body,ensure_ascii=False),encoding="utf-8")
    # This result is fake, not a real tactical output. Never send key or actual prompts.
    (out/"mock_review.json").write_text(json.dumps(review,ensure_ascii=False),encoding="utf-8")
    (out/"segment_raw_viewer.json").write_bytes(m.clip_bytes(entry["path"]))
    assert m.evidence_documents(cid)==(c,q,h)
    assert (root/"import_manifest.json").read_bytes()==before
    def unavailable(_):raise FileNotFoundError("mock missing reconstruction")
    svc=VideoReviewService(m.evidence_documents,hypothesis_loader=unavailable,
        transport=fake,config_loader=lambda:GeminiConfig("mock-key"))
    fallback,_=svc.packet(cid)
    assert fallback["tactical_gate"]["status"]=="blocked"
    assert fallback["actions"]==baseline["actions"]
    assert len(calls)==1
