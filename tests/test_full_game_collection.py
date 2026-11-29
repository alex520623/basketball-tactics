"""Check the published whole-game collection against its audit and retained files."""

import json
from pathlib import Path

import pytest

from scripts.build_full_game_collection import build_collection

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def full_collection():
    root = ROOT / "outputs/full-game-20261128"
    if not (root / "manifest.json").is_file():
        pytest.skip("Published real whole-game collection is not present")
    return root, json.loads((root / "manifest.json").read_text(encoding="utf-8"))


def test_all_convertible_events_and_audit_are_published(full_collection):
    root, manifest = full_collection
    audit = json.loads((root / "export-report.json").read_text(encoding="utf-8"))
    assert audit["status_counts"] == {"converted": 482, "conflict_rejected": 2, "empty_rejected": 5}
    assert {e["event_id"] for e in audit["events"] if e["status"] == "empty_rejected"} == {"447", "517", "522", "524", "544"}
    assert {e["event_id"] for e in audit["events"] if e["status"] == "conflict_rejected"} == {"215", "216"}
    assert len(manifest["clips"]) == len({e["clip_id"] for e in manifest["clips"]}) == 629
    assert sum(e["frame_count"] for e in manifest["clips"]) == 208418
    assert audit["api_called"] is False
    assert manifest["collection_summary"]["overlapping_source_windows"] is True
    event_ids = set()
    for entry in manifest["clips"]:
        assert entry["path"] == f"clips/{entry['clip_id']}.json"
        clip = json.loads((root / entry["path"]).read_text(encoding="utf-8"))
        assert len(clip["frames"]) == entry["frame_count"]
        assert clip["timeline"]["gap_threshold_ms"] == 120
        event_ids.add(clip["source_event"]["event_id"])
    assert event_ids == {e["event_id"] for e in audit["events"] if e["status"] == "converted"}


def test_existing_clips_annotations_evidence_and_reports_are_unchanged(full_collection):
    root, manifest = full_collection
    base = ROOT / "outputs/s3-local-reviews-20261127"
    original = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    entries = {e["clip_id"]: e for e in manifest["clips"]}
    assert sum("analysis_path" in e for e in entries.values()) == 3
    assert sum("review_path" in e for e in entries.values()) == 3
    for before in original["clips"]:
        after = entries[before["clip_id"]]
        for field in ("path", "analysis_path", "review_path"):
            if field in before:
                assert (root / after[field]).read_bytes() == (base / before[field]).read_bytes()


def test_whole_game_export_refuses_existing_output_before_reading_source(tmp_path):
    marker = tmp_path / "keep.txt"
    marker.write_text("preserve", encoding="utf-8")
    with pytest.raises(FileExistsError):
        build_collection("missing.json", tmp_path, tmp_path)
    assert marker.read_text(encoding="utf-8") == "preserve"
