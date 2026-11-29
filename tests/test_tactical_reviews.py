"""Real tracking evidence, stale-review rejection and additive publishing."""

from copy import deepcopy
import json
from pathlib import Path
import shutil
import threading
import http.client

import pytest

from basketball_tactics.preview import create_server
from basketball_tactics.tactical_review import build_packet, digest, encode, validate_review
from scripts.build_tactical_review_collection import build_collection, compile_review

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "outputs/tactical-prototype-20261129"
PREPARED = ROOT / "outputs/tactical-inputs-20261129"
AUTHORED = ROOT / "reports/tactical-reviews-20261129.json"


@pytest.fixture(scope="module")
def cases():
    if not (BASE / "manifest.json").exists() or not (PREPARED / "index.json").exists():
        pytest.skip("Real tactical packet export is absent")
    manifest = json.loads((BASE / "manifest.json").read_text(encoding="utf-8"))
    authored = json.loads(AUTHORED.read_text(encoding="utf-8"))
    rows = []
    for entry in manifest["clips"]:
        if not (PREPARED / f'{entry["clip_id"]}.json').exists():
            continue
        clip = json.loads((BASE / entry["path"]).read_text(encoding="utf-8"))
        tactics = json.loads((BASE / entry["tactics_path"]).read_text(encoding="utf-8"))
        packets = json.loads((PREPARED / f'{entry["clip_id"]}.json').read_text(encoding="utf-8"))
        for candidate, packet in zip(tactics["candidates"], packets["packets"], strict=True):
            review = next(r for r in authored["reviews"] if r["candidate_id"] == candidate["candidate_id"])
            rows.append((clip, candidate, packet, review))
    return rows


def test_real_packets_and_authored_reviews_are_fully_bound(cases):
    assert len(cases) == 9
    for clip, candidate, packet, authored in cases:
        assert build_packet(clip, candidate) == packet
        unhashed = {k: v for k, v in packet.items() if k != "fingerprint"}
        assert digest(encode(unhashed)) == packet["fingerprint"]
        assert all(len(s["players"]) == 10 for s in packet["snapshots"])
        assert len(packet["other_players"]) == 6
        assert all(len(p["role_xy"]) == 4 for p in packet["four_role_trajectory"])
        assert validate_review(compile_review(authored, packet), packet)


@pytest.mark.parametrize("fault", ["fingerprint", "frame", "measurement", "condition", "numeric", "empty_section"])
def test_stale_or_unbound_review_is_rejected(cases, fault):
    _, _, packet, authored = cases[0]
    bad = deepcopy(authored)
    if fault == "fingerprint":
        bad["packet_fingerprint"] = "0" * 64
    elif fault == "frame":
        bad["observations"][0]["frames"] = [999999]
    elif fault == "measurement":
        bad["observations"][0]["measurements"] = ["invented"]
    elif fault == "condition":
        bad["conditional_suggestions"][0]["condition"] = ""
    elif fault == "numeric":
        bad["summary"] = "Guaranteed 99 percent"
    else:
        bad["defensive_response"] = []
    with pytest.raises((ValueError, KeyError)):
        compile_review(bad, packet)


def test_publish_preserves_all_existing_resources_and_never_overwrites(cases, tmp_path):
    destination = tmp_path / "published"
    result = build_collection(BASE, PREPARED, AUTHORED, destination)
    assert result["reviews"] == 9 and result["tactical_review_clips"] == 6
    assert result["assessments"] == {"supported_candidate": 6, "insufficient_evidence": 3}
    assert result["api_called"] is False
    manifest = json.loads((BASE / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["clips"]:
        for field in ("path", "analysis_path", "review_path", "tactics_path"):
            if field in entry:
                assert (BASE / entry[field]).read_bytes() == (destination / entry[field]).read_bytes()
    with pytest.raises(FileExistsError):
        build_collection(BASE, PREPARED, AUTHORED, destination)
    (destination / "untouched.txt").write_text("keep", encoding="utf-8")
    bad = json.loads(AUTHORED.read_text(encoding="utf-8"))
    bad["knowledge_sha256"] = "0" * 64
    reports = tmp_path / "bad.json"
    reports.write_bytes(encode(bad))
    with pytest.raises(ValueError, match="fingerprint"):
        build_collection(BASE, PREPARED, reports, tmp_path / "bad-publish")
    assert not (tmp_path / "bad-publish").exists()
    assert (destination / "untouched.txt").read_text(encoding="utf-8") == "keep"


def test_tampered_prepared_packet_cannot_publish(cases, tmp_path):
    prepared = tmp_path / "prepared"
    shutil.copytree(PREPARED, prepared)
    index = json.loads((prepared / "index.json").read_text(encoding="utf-8"))
    file = prepared / index["clips"][0]["packet_file"]
    data = json.loads(file.read_text(encoding="utf-8"))
    data["packets"][0]["snapshots"][0]["players"][0]["x"] += 1
    file.write_bytes(encode(data))
    # Even a freshly updated transport checksum cannot disguise altered coordinates.
    index["clips"][0]["file_sha256"] = digest(file.read_bytes())
    (prepared / "index.json").write_bytes(encode(index))
    with pytest.raises(ValueError, match="stale"):
        build_collection(BASE, prepared, AUTHORED, tmp_path / "bad-publish")
    assert not (tmp_path / "bad-publish").exists()


def test_real_tactical_review_http_whitelist(cases):
    root = ROOT / "outputs/tactical-reviews-20261129"
    if not root.exists():
        pytest.skip("Published real tactical reviews absent")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    with create_server(root, port=0) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            for entry in [e for e in manifest["clips"] if "tactical_review_path" in e]:
                for field in ("tactical_packet_path", "tactical_review_path"):
                    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                    try:
                        connection.request("GET", "/data/" + entry[field])
                        response = connection.getresponse()
                        assert response.status == 200
                        assert response.read() == (root / entry[field]).read_bytes()
                    finally:
                        connection.close()
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                connection.request("GET", "/data/tactical-reviews/not-listed.json")
                assert connection.getresponse().status == 404
            finally:
                connection.close()
        finally:
            server.shutdown()
            worker.join(timeout=5)
