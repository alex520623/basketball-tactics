import math

import pytest

from basketball_tactics.video_trajectory_repair import (
    benchmark, predict_window, propose, positions_ok,
)


def example(missing=(), cut=(), rejected=(), segment_change=None, invalid=()):
    times=[round(i*1000/30) for i in range(30)]
    points={i:{"x":20+times[i]/1000*10,"y":20.0,"team_id":"A",
               "break_before":i==0 or i-1 in missing or i in cut}
            for i in range(len(times)) if i not in missing and i not in rejected}
    seg={i:int(segment_change is not None and i>=segment_change) for i in points}
    raw={i:(0,seg[i]) for i in points}
    raw.update({i:(0,0) for i in invalid})
    xy={i:[p["x"],p["y"]] for i,p in points.items()}
    return {"A01":points},times,[i not in rejected for i in range(len(times))],set(cut),{"A01":seg},{"A01":raw},{"A01":xy}


def test_irregular_time_linear_exact_and_causal_kalman():
    times=[0,30,70,110,180,220,270]
    pts=[[10+i*.01,20.] for i in times]
    masked=pts[:3]+[None,None]+pts[5:]
    pred=predict_window(times,masked,2,5)
    for got,expected in zip(pred["linear"],pts[3:5]):
        assert got==pytest.approx(expected)
    different=masked[:5]+[[60.,20.],[61.,20.]]
    second=predict_window(times,different,2,5)
    assert second["kalman"]==pred["kalman"]
    assert second["kalman_rts"]!=pred["kalman_rts"]
    assert all(math.isfinite(v) for p in pred["kalman_rts"] for v in p)
    with pytest.raises(ValueError):
        predict_window(times,pts,2,5)


def test_pseudo_masks_same_targets_and_no_overlap():
    tracks,times,accepted,cuts,segs,raw,xy=example()
    results=benchmark(tracks,times,accepted,cuts,segs,xy)
    for h,row in results.items():
        assert row["target_count"]>0
        targets=set()
        for w in row["windows"]:
            assert w["endpoint_span_ms"]<=int(h)
            hidden=set(range(w["left_frame"]+1,w["right_frame"]))
            assert not targets&hidden
            targets |= hidden
        assert len(targets)==row["target_count"]
        for scores in row["scores"].values():
            assert scores["baseline"]["predicted"]==0
            assert scores["baseline"]["rmse_euclidean_ft"] is None
            assert scores["linear"]["predicted"]==row["target_count"]
            assert scores["linear"]["rmse_euclidean_ft"]<1e-9
            assert scores["kalman"]["predicted"]==row["target_count"]
            assert scores["kalman_rts"]["predicted"]==row["target_count"]


def test_no_masks_for_short_clip():
    tracks,times,accepted,cuts,segs,raw,xy=example()
    tracks["A01"]={i:tracks["A01"][i] for i in range(3)}
    output=benchmark(tracks,times,accepted,cuts,segs,xy)
    assert all(r["target_count"]==0 and r["scores"]["raw_projected"]["linear"]["coverage"] is None
               for r in output.values())


def test_bracketed_gap_candidate_not_mutation():
    tracks,times,accepted,cuts,segs,raw,xy=example(missing=(8,9))
    import copy
    original=copy.deepcopy(tracks)
    r=propose(tracks,times,accepted,cuts,segs,raw)
    assert tracks==original
    assert r["internal_gaps"]==r["tested_gaps"]==1
    assert r["candidate_gap_count_by_horizon"]["120"]==1
    assert [p["frame_index"] for p in r["gaps"][0]["methods"]["linear"]["points"]]==[8,9]
    assert all(p["observation_status"]=="imputed_hypothesis" for p in r["gaps"][0]["methods"]["linear"]["points"])


@pytest.mark.parametrize(("kwargs","reason"),[
    ({"missing":tuple(range(8,23))},"long_gap"),
    ({"missing":(8,9),"cut":(9,)},"screen_or_cut"),
    ({"missing":(8,9),"rejected":(9,)},"screen_or_cut"),
    ({"missing":(8,9),"segment_change":9},"upstream_segment_or_team_change"),
    ({"missing":(8,9),"invalid":(9,)},"discarded_projection_or_segment_change"),
    ({"missing":(1,2)},"insufficient_context"),
])
def test_reject_unsafe_gaps(kwargs,reason):
    tracks,times,accepted,cuts,segs,raw,xy=example(**kwargs)
    result=propose(tracks,times,accepted,cuts,segs,raw)
    assert result["tested_gaps"]==0
    assert result["rejected_gap_counts"][reason]==1


def test_no_boundary_extrapolation_and_speed_guard():
    tracks,times,accepted,cuts,segs,raw,xy=example(missing=(0,1,29))
    assert propose(tracks,times,accepted,cuts,segs,raw)["internal_gaps"]==0
    assert not positions_ok([0,33],[[10,10],[20,10]])
    assert not positions_ok([0,33],[[93,10],[95,10]])
    assert positions_ok([0,100],[[10,10],[11,10]])
