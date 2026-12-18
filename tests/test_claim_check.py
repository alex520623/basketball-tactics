import unittest

from basketball_tactics import claim_check as cc


def packet():
    """A stays at the origin, B starts 2 ft away and leaves to 20 ft, C stands still far away."""
    frames = []
    for f in range(0, 91, 9):
        bx = 2.0 if f <= 45 else 2.0 + (f - 45) * 18.0 / 45
        frames.append({"frame_index": f, "t_ms": f * 40, "xy": [[0.0, 0.0], [bx, 0.0], [30.0, 30.0]], "ball_xy": None})
    return {
        "pattern": "chicago",
        "players": [{"player_id": "1", "first_name": "Al", "last_name": "Ant"},
                    {"player_id": "2", "first_name": "Bo", "last_name": "Bee"},
                    {"player_id": "3", "first_name": "Cy", "last_name": "Cat"}],
        "roles": {"initiator": {"player_id": "1"}, "receiver": {"player_id": "2"}, "screener": {"player_id": "3"}},
        "player_order": ["1", "2", "3"],
        "trajectory": frames,
        "snapshots": [],
        "stages": [{"frame_index": 0}, {"frame_index": 45}, {"frame_index": 90}],
        "measurements": {"gap": {"key": "gap", "start_frame_index": 9, "end_frame_index": 9}},
    }


def verdicts(review):
    return [(row["type"], row["verdict"]) for row in cc.check_review(review, packet())]


def item(text, ids):
    return {"summary": "x", "observations": [{"text": text, "evidence_ids": ids}], "limitations": []}


class ClaimCheckTest(unittest.TestCase):
    def test_near_claim_is_supported_at_a_close_frame_and_contradicted_at_a_far_one(self):
        self.assertIn(("near", "supported"), verdicts(item("Ant 與 Bee 站位接近。", ["f00009"])))
        self.assertIn(("near", "contradicted"), verdicts(item("Ant 與 Cat 站位接近。", ["f00009"])))

    def test_negated_closeness_expects_distance(self):
        self.assertIn(("far", "supported"), verdicts(item("Ant 沒有靠近 Cat。", ["f00045"])))
        self.assertIn(("far", "contradicted"), verdicts(item("Ant 沒有靠近 Bee。", ["f00009"])))

    def test_separation_uses_first_and_last_cited_frames(self):
        self.assertIn(("separate", "supported"), verdicts(item("Bee 與 Ant 拉開。", ["f00045", "f00090"])))
        self.assertIn(("separate", "contradicted"), verdicts(item("Bee 與 Ant 拉開。", ["f00000", "f00036"])))

    def test_movement_needs_displacement(self):
        self.assertIn(("move", "supported"), verdicts(item("Bee 向外移動。", ["f00045", "f00090"])))
        self.assertIn(("move", "contradicted"), verdicts(item("Cat 向外移動。", ["f00045", "f00090"])))

    def test_p_label_before_the_same_name_counts_once_and_alone_maps_by_role(self):
        self.assertEqual(cc.mentions("P2 Bee 與 Ant", packet()), [(3, "2"), (9, "1")])
        self.assertIn(("near", "supported"), verdicts(item("P1 與 P2 站位接近。", ["f00009"])))

    def test_both_id_forms_resolve_to_frames(self):
        self.assertEqual(cc.resolve_ids(["f00045", "m01", "x-play-001-f00090", "x-play-001-m-gap"], packet()), [45, 9, 90, 9])

    def test_program_inserted_distance_is_skipped(self):
        rows = cc.check_review(item("0.36s，Ant 與 Bee 相距 2.00 ft。兩人接近。", ["m01"]), packet())
        self.assertEqual(rows[1]["type"], "program_inserted")

    def test_unobservable_assertions_are_flagged_only_without_hedges(self):
        self.assertIn(("unobservable_assertion", "overclaim"), verdicts(item("Bee 完成傳球給 Ant。", ["f00045"])))
        self.assertNotIn(("unobservable_assertion", "overclaim"), verdicts(item("無法確認 Bee 是否傳球。", ["f00045"])))

    def test_unresolved_players_are_reported_as_unparsed(self):
        self.assertIn(("near", "unparsed"), verdicts(item("Ant 與隊友站位接近。", ["f00009"])))

    def test_sentences_without_players_and_ball_closeness_make_no_relation_claim(self):
        self.assertEqual(verdicts({"observations": [{"text": "兩名球員站位接近。", "evidence_ids": ["f00009"]}]}), [("unchecked", "unchecked")])
        self.assertNotIn("near", [t for t, _ in verdicts(item("Ant 離開後，Cat 成為球接近的對象。", ["f00009"]))])

    def test_movement_subject_is_the_first_player_of_the_clause(self):
        self.assertIn(("move", "supported"), verdicts(item("Bee 在 Cat 的掩護後繞出。", ["f00045", "f00090"])))

    def test_role_noun_before_the_verb_leaves_the_mover_unresolved(self):
        self.assertIn(("move", "unparsed"), verdicts(item("Cat 持球，可能影響接應者繞出的時機。", ["f00045"])))

    def test_baseline_rate_counts_all_pairs_and_players_at_the_same_frames(self):
        p = packet()
        track = cc.Track(p)
        self.assertEqual(cc.baseline_rate("near", [9], p, track), round(1 / 3, 3))
        self.assertEqual(cc.baseline_rate("move", [45, 90], p, track), round(1 / 3, 3))

    def test_no_evidence_hedges_but_off_ball_does_not(self):
        self.assertNotIn(("unobservable_assertion", "overclaim"), verdicts(item("球權轉移至 Bee，但無接應成功證據。", ["f00045"])))
        self.assertIn(("unobservable_assertion", "overclaim"), verdicts(item("Bee 作為無球接應者，隨後完成手遞手傳球。", ["f00045"])))

    def test_conditional_sentences_make_no_claim(self):
        self.assertEqual(verdicts({"observations": [{"text": "若 Cat 向外移動，Ant 與 Cat 會接近。", "evidence_ids": ["f00045"]}]}),
                         [("unchecked", "unchecked")])

    def test_suggestions_are_not_scanned_for_assertions(self):
        review = {"summary": "x", "conditional_suggestions": [{"text": "Bee 完成傳球給 Ant 後再調整。", "condition": "c", "evidence_ids": ["f00045"]}]}
        self.assertNotIn(("unobservable_assertion", "overclaim"), verdicts(review))


if __name__ == "__main__":
    unittest.main()
