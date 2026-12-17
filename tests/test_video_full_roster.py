from copy import deepcopy
import hashlib
import http.client
import json
import os
from pathlib import Path
import threading

import pytest

from basketball_tactics.video_roster_reconstruction import reconstruct, SLOTS
from basketball_tactics.video_full_roster import complete_reconstruction, build_verified_document, json_bytes
from basketball_tactics.web_import import ImportManager, verify_result
from basketball_tactics.preview import create_server


def base(cuts=()):
    rows=[[{"player_id":"A01","team_id":"A","x":20,"y":20,"break_before":True}],
          [],
          [{"player_id":"A01","team_id":"A","x":24,"y":24,"break_before":True}]]
    frames=[{"frame_index":i,"t_ms":100*i,"players":p,"ball":None} for i,p in enumerate(rows)]
    clip={"schema_version":"0.2.0","clip_id":"video-segment-y-E_xample123-0-300",
          "provenance":{"source_kind":"video_tracking","video_start_ms":0},
          "coordinate_system":{"unit":"ft","court_length":94,"court_width":50,
                               "origin":"top_left","x_direction":"right","y_direction":"down"},
          "teams":[{"team_id":"A"},{"team_id":"B"}],"timeline":{"gap_threshold_ms":200},"frames":frames}
    q={"candidate_cut_indices":list(cuts),"per_frame":[{"frame_index":i,"t_ms":100*i,"accepted":True,
       "candidate_cut":i in cuts,"candidate_player_count":len(p)} for i,p in enumerate(rows)]}
    return reconstruct(clip,q,{})


def test_numeric_completion_preserves_every_anchored_point():
    r=base()
    before=deepcopy(r)
    d=complete_reconstruction(r)
    assert r==before
    assert d["base_reconstruction_sha256"]==hashlib.sha256(json_bytes(r)).hexdigest()
    assert d["policy"]["use_for_tactical_evidence"] is False
    assert d["summary"]["fully_positioned_10plus1_frames"]==3
    assert d["summary"]["position_source_counts"]["hypothetical_unanchored"]==27
    assert d["summary"]["ball_observed_frames"]==0
    assert d["summary"]["numeric_ball_frames"]==3
    for f,old in zip(d["frames"],r["frames"]):
        assert tuple(p["player_id"] for p in f["players"])==SLOTS
        assert len({(p["x"],p["y"]) for p in f["players"] if p["position_source"]=="hypothetical_unanchored"})==9
        assert all(0<=p["x"]<=94 and 0<=p["y"]<=50 for p in f["players"])
        assert f["players"][0]==old["players"][0]
        assert f["ball"]=={"x":47.0,"y":25.0,"z":None,"break_before":True,
                           "position_source":"hypothetical_ball","anchor_refs":[]}
    # Static unanchored placeholders, with no claimed movement or anchors.
    for j in range(1,10):
        assert len({(f["players"][j]["x"],f["players"][j]["y"]) for f in d["frames"]})==1
        assert all(f["players"][j]["anchor_refs"]==[] and f["players"][j]["break_before"]
                   for f in d["frames"])
    assert complete_reconstruction(r)==d


def test_zero_observation_shot_completes_without_cross_cut_identity():
    r=base(cuts=(1,2))
    d=complete_reconstruction(r)
    f=d["frames"][1]
    assert f["shot_id"]==2
    assert all(p["position_source"]=="hypothetical_unanchored" for p in f["players"])
    assert len({(p["x"],p["y"]) for p in f["players"]})==10
    assert all(p["anchor_refs"]==[] for p in f["players"])


def test_bad_base_scope_and_inconsistent_counts_rejected():
    r=base()
    r["policy"]["use_for_tactical_evidence"]=True
    with pytest.raises(ValueError):
        complete_reconstruction(r)
    r=base()
    r["summary"]["position_source_counts"]["unanchored"]+=1
    with pytest.raises(ValueError):
        complete_reconstruction(r)


def request(server,path,headers=None):
    c=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=30)
    try:
        c.request("GET",path,headers=headers or {})
        res=c.getresponse()
        return res.status,res.read()
    finally:
        c.close()


def test_full_segment_route_is_read_only(tmp_path):
    source=os.environ.get("VIDEO_I10R34_SEGMENT")
    assert source,"runner must supply accepted local full-video segment"
    root=Path(source)
    receipt,entry=verify_result(root)
    expected=build_verified_document(root)
    expected_raw=json_bytes(expected)
    legacy=tmp_path/"legacy";legacy.mkdir()
    def forbidden(**kwargs):pytest.fail("unexpected inference/import")
    manager=ImportManager(tmp_path/"jobs",legacy,runner=forbidden)
    manager.seed(root)
    server=create_server(None,port=0,import_manager=manager)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        cid=entry["clip_id"]
        route="/api/video-full-roster/"+cid
        head={"X-Requested-With":"basketball-tactics"}
        assert request(server,"/video-full-roster.mjs")[0]==200
        assert request(server,route)[0]==403
        assert request(server,route,{**head,"Origin":"https://example.invalid"})[0]==403
        assert request(server,"/api/video-full-roster/unknown",head)[0]==404
        clip_path="/data/"+entry["path"]
        before=request(server,clip_path)
        assert before[0]==200
        evidence_before=manager.evidence_documents(cid)
        code,raw=request(server,route,head)
        assert code==200,raw[:300]
        assert raw==expected_raw
        doc=json.loads(raw)
        assert doc["summary"]["fully_positioned_10plus1_frames"]==len(doc["frames"])
        assert doc["summary"]["ball_observed_frames"]==0
        assert request(server,clip_path)==before
        assert manager.evidence_documents(cid)==evidence_before
        # Tampering with the copied quality file blocks completion, not source.
        jid=manager.status()["jobs"][0]["job_id"]
        bad=manager.root/jid/"result"/receipt["outputs"]["quality_report"]["path"]
        bad.write_bytes(b"{}")
        assert request(server,route,head)[0]==409
        assert request(server,clip_path)==before
    finally:
        server.shutdown();server.server_close();thread.join(timeout=5)
