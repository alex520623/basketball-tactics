"""Synthetic geometry is only unit-test evidence, never a real demo or accuracy set."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from basketball_tactics.extended_plays import PATTERNS, recognize_extended_plays
from basketball_tactics.named_plays import recognize_named_plays
from test_named_plays import example


def sequence(pattern):
    def at(knots, t):
        for (a, x), (b, y) in zip(knots, knots[1:]):
            if t <= b:
                ratio = min(1, max(0, (t-a)/(b-a)))
                return np.array(x)*(1-ratio)+np.array(y)*ratio
        return np.array(knots[-1][1], dtype=float)
    fixed = lambda p: [(0,p),(8000,p)]
    if pattern == "chicago":
        tracks = [fixed([30,10]),[(0,[8,10]),(600,[8,10]),(1400,[18,10]),(2300,[27,10]),(3000,[34,10])],fixed([18,10]),fixed([5,5]),fixed([5,45])]
        ball = [(0,0),(2500,0),(2680,1)]
        defense = [[17,14],[39,25],[44,24],[44,34],[44,44]]
    elif pattern == "princeton":
        tracks = [fixed([34,25]),fixed([20,25]),[(0,[30,12]),(1200,[30,12]),(3600,[9,23])],fixed([5,5]),fixed([5,45])]
        ball = [(0,0),(800,0),(1200,1),(3200,1),(3600,2)]
        defense = [[28,13],[39,25],[44,24],[44,34],[44,44]]
    elif pattern == "triangle":
        tracks = [fixed([26,10]),fixed([6,4]),fixed([10,19]),fixed([34,34]),fixed([20,43])]
        ball = [(0,0),(800,0),(1200,1),(2300,1),(2700,2)]
        defense = [[15,14],[39,25],[44,24],[44,34],[44,44]]
    elif pattern == "motion":
        tracks = [[(0,[34,12]),(1000,[34,12]),(3000,[12,24])],[(0,[32,38]),(3000,[32,38]),(4200,[20,27])],[(0,[12,9]),(1000,[12,9]),(3000,[34,12])],fixed([5,5]),fixed([5,45])]
        ball = [(0,0),(800,0),(1200,1),(2600,1),(3000,2)]
        defense = [[15,14],[39,25],[44,24],[44,34],[44,44]]
    elif pattern == "spain_pnr":
        tracks = [[(0,[30,25]),(600,[30,25]),(1400,[23,25]),(2600,[13,19])],[(0,[23,25]),(1400,[23,25]),(2600,[13,25])],[(0,[20,18]),(1800,[20,25])],fixed([5,5]),fixed([5,45])]
        ball = [(0,0),(8000,0)]
        defense = [[23,28],[23,22],[44,24],[44,34],[44,44]]
    elif pattern == "flex":
        tracks = [[(0,[32,10]),(1200,[32,10]),(2400,[18,25])],[(0,[8,10]),(600,[8,10]),(2200,[8,40])],[(0,[8,25]),(2200,[8,25]),(4600,[25,25])],fixed([30,40]),fixed([5,45])]
        ball = [(0,0),(900,0),(1200,3),(4400,3),(4800,2)]
        defense = [[8,28],[18,28],[44,24],[44,34],[44,44]]
    else:
        raise ValueError(pattern)
    frames = []
    for i, t in enumerate(range(0,8001,40)):
        points = [at(track,t) for track in tracks]+[np.array(p,dtype=float) for p in defense]
        if pattern == "spain_pnr":
            points[6] = at([(0,[23,22]),(1400,[23,22]),(1900,[19,25])],t)
        knots = [(time,at(tracks[player],t)) for time,player in ball]
        b = at(knots,t)
        frames.append({"frame_index":i,"t_ms":t,"source_timestamp_ms":100000+t,"period":1,
            "players":[{"player_id":str(j),"team_id":"A" if j<5 else "B","x":float(p[0]),"y":float(p[1]),"break_before":i==0} for j,p in enumerate(points)],
            "ball":{"x":float(b[0]),"y":float(b[1]),"break_before":i==0}})
    return {"schema_version":"0.2.0","clip_id":"synthetic-unit-fixture","coordinate_system":{"unit":"ft","court_length":94,"court_width":50},
            "players":[{"player_id":str(j)} for j in range(10)],"frames":frames,"provenance":{"source_file_sha256":"a"*64}}


@pytest.mark.parametrize("pattern",["flex","chicago","spain_pnr","princeton","triangle","motion"])
def test_action_chain_has_five_roles_source_stages_and_reflection(pattern):
    clip = sequence(pattern)
    original = deepcopy(clip)
    result = recognize_extended_plays(clip,"b"*64)
    found = [c for c in result["candidates"] if c["pattern"]==pattern]
    assert found, f"Missing controlled {pattern} chain"
    assert clip == original
    assert "elevator" not in result["definitions"]
    for candidate in found:
        assert len(candidate["roles"]) == 5
        assert len({r["player_id"] for r in candidate["roles"].values()}) == 5
        for e in candidate["evidence_frames"]:
            assert e["source_timestamp_ms"] == clip["frames"][e["frame_index"]]["source_timestamp_ms"]
        for m in candidate["measurements"]:
            assert candidate["range"]["start_frame_index"] <= m["start_frame_index"] <= m["end_frame_index"] <= candidate["range"]["end_frame_index"]
    reflected = deepcopy(clip)
    for f in reflected["frames"]:
        f["players"].reverse()
        for p in f["players"]+[f["ball"]]:p["x"],p["y"]=94-p["x"],50-p["y"]
    matches = [c for c in recognize_extended_plays(reflected,"b"*64)["candidates"] if c["pattern"]==pattern]
    assert [c["anchor"]["t_ms"] for c in matches] == [c["anchor"]["t_ms"] for c in found]
    assert all(c["direction"]["basket_side"]=="right" for c in matches)


@pytest.mark.parametrize("pattern",["flex","chicago","spain_pnr","princeton","triangle","motion"])
def test_frozen_setup_and_unobserved_ball_dont_create_extended_names(pattern):
    clip = sequence(pattern)
    first = deepcopy(clip["frames"][0])
    for f in clip["frames"]:
        f["players"]=deepcopy(first["players"])
        for p in f["players"]:p["break_before"]=False
        f["ball"]=deepcopy(first["ball"]);f["ball"]["break_before"]=False
    assert recognize_extended_plays(clip,"b"*64)["candidates"] == []
    clip = sequence(pattern)
    for f in clip["frames"]: f["ball"]=None
    assert recognize_extended_plays(clip,"b"*64)["candidates"] == []


@pytest.mark.parametrize("pattern",["chicago","princeton","triangle","motion","flex"])
@pytest.mark.parametrize("fault",["break","gap","missing_player","period"])
def test_extended_sequence_cannot_bridge_tracking_fault(pattern,fault):
    clip=sequence(pattern);cut=50
    if fault=="break":clip["frames"][cut]["players"][0]["break_before"]=True
    if fault=="missing_player":clip["frames"][cut]["players"].pop()
    if fault=="gap":
        for f in clip["frames"][cut:]:f["t_ms"]+=400
    if fault=="period":
        for f in clip["frames"][cut:]:f["period"]=2
    for c in recognize_extended_plays(clip,"b"*64)["candidates"]:
        assert not c["range"]["start_frame_index"]<cut<=c["range"]["end_frame_index"]


def test_elevator_disabled_in_new_version_and_legacy_is_unchanged():
    clip=example("elevator")
    assert any(c["pattern"]=="elevator" for c in recognize_named_plays(clip,"b"*64)["candidates"])
    new=recognize_extended_plays(clip,"b"*64)
    assert not any(c["pattern"]=="elevator" for c in new["candidates"])
    assert set(new["definitions"]) == set(PATTERNS)
    assert new["method"]["config"]["disabled_patterns"]==["elevator"]


def test_external_names_never_override_tracking():
    clip=sequence("chicago")
    expected=recognize_extended_plays(clip,"b"*64)
    clip["research_annotations"]={"label":"Triangle"}
    assert recognize_extended_plays(clip,"b"*64)==expected


@pytest.mark.parametrize("pattern",["flex","chicago","spain_pnr","princeton","triangle","motion"])
def test_a_missing_defining_action_does_not_name_the_full_chain(pattern):
    clip=sequence(pattern)
    for f in clip["frames"]:
        t=f["t_ms"]
        if pattern=="flex":
            f["players"][0].update(x=32.,y=10.)  # remove the subsequent down-screen
        if pattern=="chicago":
            receiver=f["players"][1]
            if t<=1400:receiver.update(y=30.)
            elif t<2300:receiver.update(y=30.-20.*(t-1400)/900)
        if pattern=="spain_pnr":
            f["players"][2].update(x=5.,y=45.)  # remove third-player screening cue
        if pattern=="princeton" and t>=3000:
            f["ball"].update(x=20.,y=25.)  # back cut without reception
        if pattern=="triangle" and t>=2200:
            f["ball"].update(x=6.,y=4.)  # no post entry
        if pattern=="motion" and t>=3000:
            f["players"][1].update(x=32.,y=38.)  # no second cut
    assert not any(c["pattern"]==pattern for c in recognize_extended_plays(clip,"b"*64)["candidates"])
