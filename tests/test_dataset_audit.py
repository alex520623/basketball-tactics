"""Raw audit regression and explicit faults; no dataset download or source edits."""

from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import ijson
import pytest

from scripts.audit_sportvu_dataset import audit_game, inspect_archive, run_audit
from scripts.download_sportvu_archives import inventory

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def raw_sample():
    path = ROOT / "data/raw/0021500476.json"
    if not path.exists():
        pytest.skip("Real local SportVU game is required")
    return path


def test_raw_sample_counts_include_the_two_rejected_conflict_events(raw_sample):
    data = audit_game(raw_sample)
    assert data["metadata_errors"] == [] and data["has_tracking_data"]
    counts = data["counts"]
    assert counts["events"] == 489 and counts["moments_including_event_overlaps"] == 209431
    assert counts["events_with_timestamp_conflicts"] == 2 and counts["adjacent_timestamp_conflicts"] == 38
    assert counts["empty_events"] == 5 and counts["missing_ball_moments"] == 1311
    assert counts["non_ten_player_moments"] == 41 and counts["missing_shot_clock"] == 19855
    assert data["periods_observed"] == [1, 2, 3, 4]
    assert data["unique_period_timestamp_count"] < counts["valid_timestamped_moments"]


def test_real_observation_faults_are_counted_without_repair(raw_sample, tmp_path):
    with raw_sample.open("rb") as stream:
        event = next(e for e in ijson.items(stream, "events.item", use_float=True) if e["eventId"] == "2")
    event = deepcopy(event)
    event["moments"] = event["moments"][:3]
    event["moments"][0][5] = [e for e in event["moments"][0][5] if e[1] != -1]
    event["moments"][1][1] = event["moments"][0][1]
    event["moments"][2][5][0][2] = "invalid coordinate fault"
    path = tmp_path / raw_sample.name
    path.write_text(json.dumps({"gameid": "0021500476", "gamedate": "2015-12-30", "events": [event]}), encoding="utf-8")
    before = path.read_bytes()
    result = audit_game(path)
    assert result["counts"]["missing_ball_moments"] >= 1
    assert result["counts"]["adjacent_timestamp_conflicts"] == 1
    assert result["counts"]["invalid_xy_points"] == 1
    assert path.read_bytes() == before


def test_timestamp_only_moments_do_not_claim_tracking_data(raw_sample, tmp_path):
    with raw_sample.open("rb") as stream:
        event = next(e for e in ijson.items(stream, "events.item", use_float=True) if e["eventId"] == "2")
    event["moments"] = event["moments"][:1]
    event["moments"][0][5] = []
    path = tmp_path / raw_sample.name
    path.write_text(json.dumps({"gameid": "0021500476", "gamedate": "2015-12-30", "events": [event]}), encoding="utf-8")
    result = audit_game(path)
    assert result["counts"]["valid_timestamped_moments"] == 1
    assert result["has_tracking_data"] is False


@pytest.fixture(scope="module")
def archive_input():
    root = ROOT / "data/raw/sportvu-2015-16-archives"
    source_tree = ROOT / ".tools/annotation-audit-20261127/source-tree.json"
    if not root.exists() or not source_tree.exists():
        pytest.skip("Downloaded local archive inventory is required")
    entries = inventory(source_tree)
    return root, next(e for e in entries if e["name"] == "01.14.2016.CHI.at.PHI.7z")


def test_real_empty_archive_is_reported_without_inventing_a_game(archive_input, tmp_path):
    import shutil
    root, entry = archive_input
    (tmp_path / "reports/games").mkdir(parents=True)
    result = inspect_archive(entry, root, tmp_path / "extracted", tmp_path / "reports", shutil.which("tar"))
    assert result["status"] == "empty_archive" and result["members"] == []
    assert "game" not in result


def test_unsafe_archive_member_is_never_extracted(archive_input, tmp_path, monkeypatch):
    root, entry = archive_input
    (tmp_path / "reports/games").mkdir(parents=True)
    monkeypatch.setattr("scripts.audit_sportvu_dataset.subprocess.run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=b"../escape.json\n", stderr=b""))
    result = inspect_archive(entry, root, tmp_path / "extracted", tmp_path / "reports", "test-tar")
    assert result["status"] == "unexpected_archive_members"
    assert not (tmp_path / "extracted").exists()


def test_audit_preserves_existing_directories(tmp_path):
    marker = tmp_path / "keep.txt"
    marker.write_text("preserve", encoding="utf-8")
    with pytest.raises(FileExistsError):
        run_audit([], tmp_path, tmp_path, tmp_path / "reports")
    assert marker.read_text(encoding="utf-8") == "preserve"
