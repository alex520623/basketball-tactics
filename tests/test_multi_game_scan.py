"""Batch orchestration invariants; small metadata fixtures are never demo games."""
from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path

import pytest

from scripts.scan_more_games import distinct_candidates, publish_collection, select_games


def inventory():
    pairs = [("AAA", "BBB"), ("AAA", "CCC"), ("DDD", "EEE"), ("FFF", "GGG"),
             ("HHH", "III"), ("AAA", "BBB"), ("JJJ", "KKK"), ("LLL", "MMM")]
    return [{"archive": f"11.01.2015.{a}.at.{b}.7z", "status": "tracking_json_audited",
             "game": {"game_id": f"{n+1:010d}", "game_date": f"2015-11-{n+1:02d}", "has_tracking_data": True}}
            for n, (a, b) in enumerate(pairs)]


def test_sampling_is_deterministic_excludes_old_games_and_ignores_outcomes():
    rows = inventory()
    snapshot = deepcopy(rows)
    chosen = select_games(rows, {"0000000001"}, 3)
    assert len(chosen) == 3
    assert len({r["game"]["game_id"] for r in chosen}) == 3
    assert "0000000001" not in {r["game"]["game_id"] for r in chosen}
    assert rows == snapshot
    for row in rows:
        row["invented_tactical_outcome"] = ["Horns", "Flex", "Motion"]
    assert [r["game"] for r in select_games(rows, {"0000000001"}, 3)] == [r["game"] for r in chosen]
    assert [r["game"] for r in select_games(list(reversed(rows)), {"0000000001"}, 3)] == [r["game"] for r in chosen]


def test_empty_and_ambiguous_sources_cannot_enter_sample():
    rows = inventory()
    rows[0]["game"]["has_tracking_data"] = False
    assert all(r["game"]["game_id"] != "0000000001" for r in select_games(rows, set(), 3))
    with pytest.raises(ValueError, match="exceeds"):
        select_games(rows, set(), 20)
    with pytest.raises(ValueError, match="ambiguous"):
        select_games(rows+[deepcopy(rows[1])], set(), 3)


def test_dedup_uses_game_pattern_player_identity_and_original_time():
    candidate = {"pattern": "chicago", "roles": {str(j): {"player_id": str(j)} for j in range(5)},
                 "anchor": {"source_timestamp_ms": 100000}}
    later = deepcopy(candidate);later["anchor"]["source_timestamp_ms"] += 400
    different = deepcopy(later);different["pattern"] = "flex"
    data = {"candidates": [candidate, later, different]}
    original = deepcopy(data)
    used = defaultdict(list)
    assert distinct_candidates(data, "game-A", used) == [candidate, different]
    assert distinct_candidates(data, "game-B", used) == [candidate, different]
    assert data == original


def test_publish_preserves_real_bytes_and_refuses_overwrite(tmp_path):
    original = Path(__file__).resolve().parents[1]/"outputs/named-plays-expanded-20261129-v2"
    if not original.exists():
        pytest.skip("Existing real named-play collection unavailable")
    manifest = json.loads((original/"manifest.json").read_text(encoding="utf-8"))
    entry = next(e for e in manifest["clips"] if not e["named_play_names"])
    entry = {key: entry[key] for key in ("clip_id", "path", "named_play_path", "named_play_names", "label", "frame_count", "duration_ms")}
    base = tmp_path/"base"
    for field in ("path", "named_play_path"):
        (base/entry[field]).parent.mkdir(parents=True, exist_ok=True)
        (base/entry[field]).write_bytes((original/entry[field]).read_bytes())
    (base/"manifest.json").write_text(json.dumps({"schema_version": "0.2.0", "clips": [entry]}), encoding="utf-8")
    target = tmp_path/"collection"
    result = publish_collection(base, target, [])
    assert result["original_resources_preserved"] == 2
    for field in ("path", "named_play_path"):
        assert (target/entry[field]).read_bytes() == (base/entry[field]).read_bytes()
    with pytest.raises(FileExistsError):
        publish_collection(base, target, [])
