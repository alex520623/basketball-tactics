"""Alignment regression against the actual published CSVs and raw SportVU game."""

from copy import deepcopy
import os
from pathlib import Path

import pytest

from basketball_tactics.backend import convert_event
from basketball_tactics.sportvu import read_event
from scripts.build_research_collection import (
    SAMPLE_SHA, SEQUENCES, align_annotations, integer_text, load_sequences,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def research_data():
    raw = Path(os.environ.get("SPORTVU_SAMPLE", ROOT / "data/raw/0021500476.json"))
    archive = Path(os.environ.get("SPORTVU_ANNOTATION_ZIP", ROOT / ".tools/annotation-audit-20261127/pone.0281467.s031.zip"))
    if not raw.is_file() or not archive.is_file():
        if os.environ.get("SPORTVU_ANNOTATION_ZIP"):
            pytest.fail("Explicit research annotation archive or real sample is missing")
        pytest.skip("Published S1 CSV archive and real SportVU game are required")
    sequences = load_sequences(archive)
    return [(convert_event(read_event(raw, event_id, SAMPLE_SHA), gap_threshold_ms=120)[0], sequences[member], member)
            for event_id, member in SEQUENCES]


@pytest.mark.parametrize("sequence,expected_rows", [(0, 98), (1, 94), (2, 86)])
def test_research_labels_align_without_changing_tracking(research_data, sequence, expected_rows):
    clip, rows, member = research_data[sequence]
    before = deepcopy(clip)
    data = align_annotations(clip, rows, member)
    assert clip == before
    assert len(data["samples"]) == expected_rows
    assert data["alignment"]["max_abs_error_ms"] == 1
    for sample, row in zip(data["samples"], rows):
        frame = clip["frames"][sample["frame_index"]]
        assert sample["source_timestamp_ms"] == frame["source_timestamp_ms"]
        assert sample["event_label"] == row["EVENT"]
        assert abs(frame["source_timestamp_ms"] % 100_000_000 - integer_text(row["Unnamed: 0"])) <= 1
        ids = {p["player_id"] for p in frame["players"]}
        assert sample["ball_handler_id"] in ids
        assert all(a["player_id"] in ids for a in sample["player_actions"])


def test_annotation_game_and_times_must_match(research_data):
    clip, rows, member = research_data[0]
    with pytest.raises(ValueError, match="another game"):
        align_annotations(clip, rows, member.replace("0021500476", "0021500001"))
    with pytest.raises(ValueError, match="unique, ordered"):
        align_annotations(clip, [rows[0], rows[0]], member)
    wrong_time = {**rows[0], "Unnamed: 0": "1.0"}
    with pytest.raises(ValueError, match="within 1 ms"):
        align_annotations(clip, [wrong_time], member)


def test_unknown_annotated_player_is_rejected(research_data):
    clip, rows, member = research_data[0]
    with pytest.raises(ValueError, match="absent"):
        align_annotations(clip, [{**rows[0], "999999999.0": "DRIVE"}], member)
    with pytest.raises(ValueError, match="absent"):
        align_annotations(clip, [{**rows[0], "BALL_HANDLER": "999999999.0"}], member)


def test_changed_archive_is_rejected(tmp_path):
    archive = tmp_path / "not-the-published-archive.zip"
    archive.write_bytes(b"not the pinned research annotations")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_sequences(archive)


@pytest.mark.parametrize("value", ["1.5", "NaN"])
def test_fractional_and_nonfinite_csv_ids_or_times_are_rejected(value):
    with pytest.raises(ValueError):
        integer_text(value)
