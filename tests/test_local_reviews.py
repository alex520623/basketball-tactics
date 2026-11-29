"""Saved conversation reviews use real evidence, with no provider transport."""

from copy import deepcopy
import json
from pathlib import Path
import runpy
import threading

import pytest

from basketball_tactics.llm import ReviewError
from basketball_tactics.preview import create_server
from test_preview import request

ROOT = Path(__file__).resolve().parents[1]
build_collection = runpy.run_path(str(ROOT / "scripts/build_local_review_collection.py"))["build_collection"]


@pytest.fixture(scope="module")
def inputs():
    base = ROOT / "outputs/s2-evidence-20261127"
    if not (base / "manifest.json").exists():
        pytest.skip("Real local S2 collection is required")
    return base, ROOT / "reports/s3-local-reviews-20261127.json"


def test_publish_preserves_all_input_files_and_never_calls_api(inputs, tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Publishing a saved report must never call a model API")
    monkeypatch.setattr("basketball_tactics.llm.openai_request", forbidden)
    base, reports = inputs
    output = tmp_path / "saved"
    receipt = build_collection(base, reports, output)
    assert receipt["saved_reviews"] == 3 and receipt["api_called"] is False
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["clips"]) == 15
    for entry in manifest["clips"]:
        for field in ("path", "analysis_path"):
            if field in entry:
                assert (output / entry[field]).read_bytes() == (base / entry[field]).read_bytes()
    original = (output / "manifest.json").read_bytes()
    with pytest.raises(FileExistsError):
        build_collection(base, reports, output)
    assert (output / "manifest.json").read_bytes() == original
    with create_server(output, port=0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for entry in manifest["clips"][:3]:
                route = "/data/" + entry["review_path"]
                status, _, body = request(server, route)
                assert status == 200 and json.loads(body)["clip_id"] == entry["clip_id"]
                assert request(server, route, "HEAD")[2] == b""
            assert request(server, "/data/reviews/not-listed.json")[0] == 404
            assert request(server, "/reports/s3-local-reviews-20261127.json")[0] == 404
        finally:
            server.shutdown()
            thread.join(timeout=5)


@pytest.mark.parametrize("fault", ["clip_hash", "evidence_hash", "citation", "provenance"])
def test_invalid_or_stale_reports_do_not_publish(inputs, tmp_path, fault):
    base, source = inputs
    value = json.loads(source.read_text(encoding="utf-8"))
    report = value["reports"][0]
    if fault == "clip_hash":
        report["source"]["input_clip_sha256"] = "0" * 64
    elif fault == "evidence_hash":
        report["source"]["input_evidence_sha256"] = "0" * 64
    elif fault == "citation":
        report["review"]["observations"][0]["evidence_ids"] = ["invented"]
    else:
        report["provenance"]["api_called"] = True
    invalid = tmp_path / "fault.json"
    invalid.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises((ValueError, ReviewError)):
        build_collection(base, invalid, tmp_path / "unpublished")
    assert not (tmp_path / "unpublished").exists()


def test_preview_rejects_unlisted_review_paths(inputs, tmp_path):
    base, _ = inputs
    manifest = deepcopy(json.loads((base / "manifest.json").read_text(encoding="utf-8")))
    entry = manifest["clips"][0]
    for relative in ("../private.json", "reviews/other.json"):
        entry["review_path"] = relative
        (tmp_path / "clips").mkdir(exist_ok=True)
        (tmp_path / "analysis").mkdir(exist_ok=True)
        for field in ("path", "analysis_path"):
            (tmp_path / entry[field]).write_bytes((base / entry[field]).read_bytes())
        (tmp_path / "manifest.json").write_text(json.dumps({**manifest, "clips": [entry]}), encoding="utf-8")
        with pytest.raises(ValueError, match="unsafe review"):
            create_server(tmp_path, port=0)
