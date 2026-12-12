import pytest

from tools.nbacv.custom.observed_recovery import recover_observations


FIRST = [290, 300, 310, 360]
MIDDLE = [292, 300, 314, 360]
LAST = [300, 300, 320, 360]
IDENTITY = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]


def feet(x, y):
    return (round(x / 30.48, 3), round(y / 30.48, 3)) if 0 <= x <= 2865 and 0 <= y <= 1524 else None


def case(*, tracked=True, status=1, people=None, source="fit", after_segment=0):
    track = {"track_id": 1, "court_trajectory_cm": [[1, 303, 360]] if tracked else [],
             "court_trajectory_smoothed_cm": [[1, -1 if status == 0 else 400, 360, status, 0]]}
    accepted = {1: [(0, feet(300, 360), 0), (2, feet(310, 360), after_segment)]}
    raw = [{"track_id": 1, "frames": [0, 1, 2] if tracked else [0, 2],
            "boxes": [FIRST, MIDDLE, LAST] if tracked else [FIRST, LAST]}]
    detections = [{"persons": []}, {"persons": [MIDDLE + [.9]] if people is None else people}, {"persons": []}]
    calibration = {"1": {"H": IDENTITY, "source": source}}
    return [ [track], accepted, {1: "A"}, raw, detections, [0, 33, 67], calibration, feet ]


@pytest.mark.parametrize(("tracked", "status", "expected"), [(True, 0, "accepted_raw_edge"),
    (True, 1, "matched_raw_detection"), (False, 1, "unique_unassigned_detection")])
def test_recovers_the_observed_point_instead_of_the_smoothed_or_interpolated_location(tracked, status, expected):
    recovery, = recover_observations(*case(tracked=tracked, status=status))[1]
    assert (recovery.frame, recovery.xy, recovery.detection_index, recovery.method) == (1, feet(303, 360), 0, expected)


@pytest.mark.parametrize("input_case", [dict(tracked=False, people=[]),
    dict(tracked=False, people=[MIDDLE + [.9], [296, 300, 315, 360, .9]]),
    dict(tracked=False, people=[MIDDLE + [.39]]), dict(source="propagated"), dict(after_segment=1)])
def test_leaves_gaps_without_unique_and_consistent_observation(input_case):
    assert not recover_observations(*case(**input_case))


def test_rejects_detection_already_used_by_another_track():
    arguments = case(tracked=False)
    arguments[3].append({"track_id": 2, "frames": [1], "boxes": [MIDDLE]})
    assert not recover_observations(*arguments)


def test_does_not_add_recovered_points_to_a_full_team():
    arguments = case()
    for tid in range(2, 7):
        arguments[1][tid] = [(1, feet(tid * 100, 700), 0)]
        arguments[2][tid] = "A"
    assert not recover_observations(*arguments)
