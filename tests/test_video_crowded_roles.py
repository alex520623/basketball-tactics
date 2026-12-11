from tools.nbacv.custom.crowded_roles import crowded_outliers


def rows(frames):
    return [(frame, (float(frame), 1.0), 0) for frame in frames]


def team_of_six(extra_frames=range(10), extra_p_ref=0.338, others=0.03):
    accepted = {tid: rows(range(10)) for tid in range(1, 6)}
    accepted[6] = rows(extra_frames)
    teams = {tid: "A" for tid in accepted}
    p_ref = {tid: others for tid in range(1, 6)} | {6: extra_p_ref}
    return accepted, teams, p_ref


def test_excludes_the_track_that_clearly_stands_out_in_crowded_frames():
    accepted, teams, p_ref = team_of_six()
    (tid, evidence), = crowded_outliers(accepted, teams, p_ref)
    assert tid == 6
    assert evidence == {"team_id": "A", "p_ref": 0.338, "next_highest_p_ref": 0.03, "crowded_frames": 10,
                        "present_in_crowded_frames": 10, "excluded_positions": 10}
    assert set(accepted) == set(range(1, 7)), "input must not be mutated"


def test_keeps_everyone_when_the_referee_score_does_not_separate_one_track():
    accepted, teams, p_ref = team_of_six(extra_p_ref=0.2, others=0.1)
    assert crowded_outliers(accepted, teams, p_ref) == []


def test_keeps_a_high_score_track_absent_from_most_crowded_frames():
    accepted, teams, p_ref = team_of_six(extra_frames=range(3))
    accepted[7] = rows(range(3, 10))
    teams[7], p_ref[7] = "A", 0.0
    assert crowded_outliers(accepted, teams, p_ref) == []


def test_never_touches_clusters_with_five_or_fewer_people():
    accepted, teams, p_ref = team_of_six()
    teams[6] = "B"
    assert crowded_outliers(accepted, teams, p_ref) == []


def test_abstains_when_a_track_has_no_referee_score():
    accepted, teams, p_ref = team_of_six()
    p_ref[3] = None
    assert crowded_outliers(accepted, teams, p_ref) == []
