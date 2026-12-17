"""I6 deterministic measurements and controlled LLM review. No real API calls."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import threading

import pytest
from basketball_tactics.llm import GeminiConfig, ReviewError
from basketball_tactics.preview import create_server
from basketball_tactics.video_evidence import build_packet, canonical_bytes, VideoReviewService, export_verified_result
from basketball_tactics.web_import import ImportManager, verify_result


def sample():
    def p(pid,x,break_before=False):
        return dict(player_id=pid,team_id=pid[0],x=x,y=5,break_before=break_before)
    fs=[{"frame_index":i,"t_ms":i*40,"players":v,"ball":None} for i,v in enumerate(
        [[p("A01",1,True),p("B01",3,True)],[p("A01",4)],[],[p("A01",50)],[p("A01",51)]])]
    clip={"schema_version":"0.2.0","clip_id":"video-shorts-fixture0000",
          "provenance":{"source_kind":"video_tracking","video_sha256":"a"*64},
          "coordinate_system":{"unit":"ft","court_length":94,"court_width":50},
          "teams":[{"team_id":"A"},{"team_id":"B"}],"timeline":{"gap_threshold_ms":120},"frames":fs}
    candidate={"frames":5,"player_observations":5,"frames_with_players":4,"empty_player_frames":1,"ball_observed_frames":0}
    quality={"classification":"conservative_candidate_not_accuracy_ground_truth","video_sha256":"a"*64,
             "baseline":{"frames":5,"player_observations":8},"candidate":candidate,
             "screen_accepted_frames":4,"screen_rejected_frames":1,"retained_observation_fraction":.625,
             "candidate_cut_indices":[],"per_frame":[{"frame_index":i,"t_ms":f["t_ms"],"candidate_player_count":len(f["players"])} for i,f in enumerate(fs)]}
    return clip,quality,{"viewer_clip_sha256":"b"*64}


def test_descriptive_evidence_does_not_cross_missing_frames():
    packet=build_packet(*sample())
    assert packet["tactical_gate"]["status"]=="blocked"
    evidence={a["evidence_id"]:a for a in packet["actions"]}
    c=evidence["E-COVERAGE"]["metrics"]
    assert c["frame_count"]==5 and c["frames_with_players"]==4 and c["max_players_observed"]==2
    assert c["frames_with_exactly_five_per_group"]==c["court_ball_observed_frames"]==0
    segs=[a for a in packet["actions"] if a["kind"]=="continuous_segment"]
    assert [a["metrics"]["estimated_path_ft"] for a in segs]==[3.0,1.0]
    assert [(a["range"]["start_frame_index"],a["range"]["end_frame_index"]) for a in segs]==[(0,1),(3,4)]
    assert evidence["E-TEAM-B"]["metrics"]["mean_observed_x_span_ft"] is None
    assert canonical_bytes(packet)==canonical_bytes(build_packet(*sample()))


def test_quality_mismatch_rejected():
    c,q,h=sample();q["candidate"]["player_observations"]=100
    with pytest.raises(ValueError,match="totals"):
        build_packet(c,q,h)


def test_break_disables_interval():
    c,q,h=sample();c["frames"][1]["players"][0]["break_before"]=True
    packet=build_packet(c,q,h)
    segs=[a for a in packet["actions"] if a["kind"]=="continuous_segment"]
    assert len(segs)==1 and segs[0]["range"]["start_frame_index"]==3


def valid_mock(packet,invalid_ref=False):
    v={"clip_id":packet["clip_id"],"summary":"僅能解讀觀測資料",
       "observations":[{"text":"觀測資料不完整。","evidence_ids":["NONEXISTENT" if invalid_ref else "E-COVERAGE"]}],
       "interpretations":[],"conditional_suggestions":[],"limitations":["未驗證座標精度。"]}
    return {"responseId":"test-response","candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(v)}]}}]}


def test_llm_consent_digest_cache_and_reference_gate():
    calls=[]
    def transport(payload,config):
        packet=json.loads(payload["contents"][0]["parts"][0]["text"])
        assert payload["generationConfig"]["responseMimeType"] == "application/json" and "api_key" not in payload
        calls.append(packet)
        return valid_mock(packet)
    service=VideoReviewService(lambda _:sample(),transport=transport,config_loader=lambda:GeminiConfig("mock-key","mock-model"))
    cid=sample()[0]["clip_id"];p,digest=service.packet(cid)
    with pytest.raises(ReviewError) as e:service.analyze(cid,digest,False)
    assert e.value.code=="consent_required" and calls==[]
    with pytest.raises(ReviewError) as e:service.analyze(cid,"0"*64,True)
    assert e.value.code=="stale_evidence" and calls==[]
    result=service.analyze(cid,digest,True)
    assert result["validation"]["semantic_accuracy_verified"] is False and len(calls)==1
    assert result["provider"]=="gemini" and result["clip_id"]==cid
    assert calls[0]["clip_id"]=="clip-local" and "source" not in calls[0] and "source_window" not in calls[0]
    assert service.packet(cid)==(p,digest)
    assert service.analyze(cid,digest,True)["cached"] and len(calls)==1
    bad=VideoReviewService(lambda _:sample(),transport=lambda payload,c:valid_mock(json.loads(payload["contents"][0]["parts"][0]["text"]),True),
                           config_loader=lambda:GeminiConfig("mock-key","mock-model"))
    with pytest.raises(ReviewError) as e:bad.analyze(cid,digest,True)
    assert e.value.code=="citation_invalid"
    no_key=VideoReviewService(lambda _:sample(),transport=transport,config_loader=lambda:GeminiConfig())
    with pytest.raises(ReviewError) as e:no_key.analyze(cid,digest,True)
    assert e.value.code=="not_configured" and len(calls)==1


@pytest.fixture
def seeds():
    roots=[os.environ.get(f"VIDEO_I5C_SEED_{i}") for i in (1,2)]
    if not all(roots):pytest.skip("Set the two real I5B seed result directories")
    return [Path(p) for p in roots]


def test_real_two_exports(tmp_path,seeds):
    expected=[(724,1205,440,7),(531,466,199,6)]
    for i,(root,metrics) in enumerate(zip(seeds,expected)):
        output=tmp_path/f"evidence{i}.json"
        r=export_verified_result(root,output)
        packet=r["packet"];c=packet["actions"][0]["metrics"]
        assert (c["frame_count"],c["player_observations"],c["frames_with_players"],c["max_players_observed"])==metrics
        assert c["frames_with_exactly_five_per_group"]==c["court_ball_observed_frames"]==0
        assert r["input_evidence_sha256"]==hashlib.sha256(canonical_bytes(packet)).hexdigest()
        assert packet["tactical_gate"]["status"]=="blocked"


def test_real_http_evidence_and_mock_review(tmp_path,seeds):
    legacy=tmp_path/"legacy";legacy.mkdir()
    m=ImportManager(tmp_path/"imports",legacy)
    for seed in seeds:m.seed(seed)
    calls=[]
    def fake(payload,config):
        p=json.loads(payload["contents"][0]["parts"][0]["text"]);calls.append(p)
        return valid_mock(p)
    svc=VideoReviewService(m.evidence_documents,transport=fake,config_loader=lambda:GeminiConfig("mock-key","mock"))
    _,entry=verify_result(seeds[0]);cid=entry["clip_id"]
    with create_server(None,port=0,import_manager=m,video_review_service=svc) as srv:
        t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
        def req(method,path,body=None,headers=None):
            c=http.client.HTTPConnection("127.0.0.1",srv.server_port,timeout=8)
            try:
                c.request(method,path,body=body,headers=headers or {})
                r=c.getresponse();return r.status,r.read()
            finally:c.close()
        try:
            assert req("GET","/video-analysis.mjs")[0]==200
            status,body=req("GET","/api/video-analysis/evidence/"+cid)
            assert status==200 and not calls
            body=json.loads(body);assert body["packet"]["source"]["viewer_clip_sha256"]==hashlib.sha256(m.clip_bytes(entry["path"])).hexdigest()
            payload={"clip_id":cid,"input_evidence_sha256":body["input_evidence_sha256"],"consent":True}
            hdr={"Content-Type":"application/json","X-Requested-With":"basketball-tactics"}
            assert req("POST","/api/video-analysis/review",json.dumps(payload),{**hdr,"Origin":"https://example.com"})[0]==403
            assert req("POST","/api/video-analysis/review",json.dumps({**payload,"consent":False}),hdr)[0]==400
            assert not calls
            assert req("POST","/api/video-analysis/review",json.dumps(payload),hdr)[0]==200 and len(calls)==1
            assert req("GET","/api/llm/input/"+cid)[0]==422
            assert req("GET","/api/video-analysis/evidence/video-shorts-E_xample123")[0]==404
            job=next(j for j in m.status()["jobs"] if j["clip_id"]==cid)
            f=m.root/job["job_id"]/"result/screened/quality_report.json"
            f.write_bytes(b"tampered")
            assert req("GET","/api/video-analysis/evidence/"+cid)[0]==422
        finally:
            srv.shutdown();t.join(timeout=5)
