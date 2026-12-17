from copy import deepcopy
import math
import pytest

from basketball_tactics.video_roster_reconstruction import (
    reconstruct, SLOTS,
)


def p(pid, x, y=20, br=False, team=None):
    return {"player_id":pid,"team_id":team or pid[0],
            "x":x,"y":y,"break_before":br}


def input_data(rows, *, times=None, cuts=(), rejected=()):
    times=times or [i*100 for i in range(len(rows))]
    clip={"schema_version":"0.2.0","clip_id":"video-test",
          "provenance":{"source_kind":"video_tracking","video_start_ms":8000},
          "coordinate_system":{"unit":"ft","court_length":94,"court_width":50,
                               "origin":"top_left","x_direction":"right","y_direction":"down"},
          "teams":[{"team_id":"A"},{"team_id":"B"}],
          "timeline":{"gap_threshold_ms":200},
          "frames":[{"frame_index":i,"t_ms":times[i],"players":v,"ball":None}
                    for i,v in enumerate(rows)]}
    q={"candidate_cut_indices":list(cuts),
       "per_frame":[{"frame_index":i,"t_ms":times[i],"accepted":i not in rejected,
                     "candidate_cut":i in cuts,"candidate_player_count":len(v)}
                    for i,v in enumerate(rows)]}
    return clip,q


def run(rows, **kwargs):
    c,q=input_data(rows,**kwargs)
    old=deepcopy((c,q))
    r=reconstruct(c,q,{"viewer_clip_sha256":"synthetic_test_only"})
    assert (c,q)==old
    assert all(tuple(p["player_id"] for p in f["players"])==SLOTS for f in r["frames"])
    assert all(f["ball"] is None and f["ball_status"]=="unavailable" for f in r["frames"])
    for f in r["frames"]:
        for item in f["players"]:
            x,y=item["x"],item["y"]
            assert ((x is None and y is None) if item["position_source"]=="unanchored"
                    else math.isfinite(x) and math.isfinite(y) and 0<=x<=94 and 0<=y<=50)
    s=r["summary"]
    assert sum(s["position_source_counts"].values())==len(rows)*10
    assert s["assigned_observations"]+s["unassigned_observations"]==s["raw_player_observations"]
    assert s["position_source_counts"]["observed"]==s["assigned_observations"]
    assert r["policy"]["use_for_tactical_evidence"] is False
    return r


def at(result,i,slot="A01"):
    return next(p for p in result["frames"][i]["players"] if p["player_id"]==slot)


def test_user_endpoint_and_linear_rules_use_actual_time():
    r=run([[],[p("A17",20,10,True)],[],[p("A17",24,14,True)],[]],
          times=[0,100,170,300,400])
    assert at(r,0)["position_source"]=="backward_fill"
    assert (at(r,0)["x"],at(r,0)["y"])==(20,10)
    assert at(r,1)["position_source"]=="observed"
    mid=at(r,2)
    assert mid["position_source"]=="linear_interpolation"
    assert mid["x"]==pytest.approx(21.4)
    assert mid["y"]==pytest.approx(11.4)
    assert [a["frame_index"] for a in mid["anchor_refs"]]==[1,3]
    assert at(r,3)["source_break_before"] is True
    assert (at(r,4)["x"],at(r,4)["y"])==(24,14)
    assert at(r,4)["position_source"]=="forward_fill"
    assert at(r,0,"B01")["position_source"]=="unanchored"
    assert r["summary"]["assigned_observations"]==2


def test_five_slots_per_team_disallow_six_simultaneous():
    rows=[[p(f"A{k}",k*10,br=True) for k in range(1,7)] +
          [p(f"B{k}",k*10,30,True) for k in range(1,6)]]
    r=run(rows)
    assert r["summary"]["assigned_observations"]==10
    assert r["summary"]["unassigned_observations"]==1
    assert r["summary"]["fully_positioned_player_frames"]==1
    assert len([x for x in r["tracklet_audit"] if x["slot_id"] is None])==1


def test_cross_id_association_only_after_five_slots_and_clear_fit():
    # Five occupied slots: only A10 is within the short-gap distance/speed.
    rows=[[p("A10",10,br=True),p("A20",30,br=True),p("A30",45,br=True),
           p("A40",60,br=True),p("A50",80,br=True)],
          [p("A10",11),p("A20",30),p("A30",45),p("A40",60),p("A50",80)],
          [p("A99",12,br=True)]]
    r=run(rows)
    audit={a["raw_player_id"]:a for a in r["tracklet_audit"]}
    assert audit["A99"]["slot_id"]==audit["A10"]["slot_id"]
    assert audit["A99"]["assignment_reason"]=="endpoint_link_hypothesis"
    assert not audit["A99"]["admission_links"][0]["same_raw_id"]
    assert r["summary"]["unassigned_observations"]==0


def test_ambiguous_cross_id_not_forced_at_capacity():
    rows=[[p("A10",10,br=True),p("A20",14,br=True),p("A30",45,br=True),
           p("A40",60,br=True),p("A50",80,br=True)],
          [p("A10",10),p("A20",14),p("A30",45),p("A40",60),p("A50",80)],
          [p("A99",12,br=True)]]
    r=run(rows)
    item=next(x for x in r["tracklet_audit"] if x["raw_player_id"]=="A99")
    assert item["slot_id"] is None
    assert item["assignment_reason"]=="ambiguous_links_no_free_slot"


def test_cross_id_potential_match_new_slot_when_capacity_available():
    r=run([[p("A91",20,br=True)],[p("A72",21,br=True)]])
    ids={a["raw_player_id"]:a["slot_id"] for a in r["tracklet_audit"]}
    assert ids["A91"]!=ids["A72"]


def test_cut_never_connects_or_borrows_anchors():
    r=run([[p("A12",20,br=True)],[],[],[p("A12",21,br=True)]],cuts=(2,))
    assert r["summary"]["shot_count"]==2
    assert at(r,1)["position_source"]=="forward_fill"
    assert at(r,1)["x"]==20
    assert at(r,2)["position_source"]=="backward_fill"
    assert at(r,2)["x"]==21
    assert at(r,2)["break_before"] is True
    assert [a["frame_index"] for a in at(r,2)["anchor_refs"]]==[3]
    assert all(s["position_source_counts"]["linear_interpolation"]==0 for s in r["shots"])


def test_rejected_calibration_gap_nearest_anchor_no_linear():
    r=run([[p("A11",20,br=True)],[],[],[p("A11",26,br=True)]],rejected=(1,2))
    assert at(r,1)["position_source"]=="blocked_gap_hold"
    assert at(r,1)["x"]==20
    assert at(r,2)["position_source"]=="blocked_gap_hold"
    assert at(r,2)["x"]==26
    assert at(r,2)["break_before"] is True
    assert at(r,3)["break_before"] is True


def test_large_speed_does_not_link_even_same_raw_id():
    r=run([[p("A66",5,br=True)],[],[p("A66",90,br=True)]])
    items=[a for a in r["tracklet_audit"] if a["raw_player_id"]=="A66"]
    assert len(items)==2 and items[0]["slot_id"]!=items[1]["slot_id"]
    assert r["summary"]["position_source_counts"]["linear_interpolation"]==0


def test_all_empty_still_ten_unanchored_slots():
    r=run([[],[]])
    assert r["summary"]["numeric_player_slots"]==0
    assert r["summary"]["position_source_counts"]["unanchored"]==20
    assert r["summary"]["ball_observed_frames"]==0


def test_long_gap_marked_distinct_from_validated_short():
    r=run([[p("A12",20,br=True)],[],[],[],[],[p("A12",24,br=True)]])
    assert all(at(r,i)["long_gap_hypothesis"] for i in (1,2,3,4))


def test_gap_reset_for_irregular_time_jump():
    r=run([[p("A01",10,br=True)],[p("A01",20,br=True)]],times=[0,400])
    assert r["summary"]["shot_count"]==2


def test_deterministic_with_observation_order():
    rows=[[p("A3",10),p("B3",20),p("A2",30)],[],[p("A3",12,br=True)]]
    x=run(rows)
    y=run([list(reversed(v)) for v in rows])
    assert x==y


@pytest.mark.parametrize("change",["duplicate","out_of_court","bad_ball","bad_time","bad_quality"])
def test_reject_malformed(change):
    c,q=input_data([[p("A1",10,br=True)],[]])
    if change=="duplicate":
        c["frames"][0]["players"].append(p("A1",12))
        q["per_frame"][0]["candidate_player_count"]=2
    if change=="out_of_court":c["frames"][0]["players"][0]["x"]=95
    if change=="bad_ball":c["frames"][0]["ball"]={"x":12,"y":12}
    if change=="bad_time":c["frames"][1]["t_ms"]=0
    if change=="bad_quality":q["per_frame"][0]["accepted"]=False
    with pytest.raises(ValueError):
        reconstruct(c,q,{})
