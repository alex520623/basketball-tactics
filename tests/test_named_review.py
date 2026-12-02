"""Named-action review binding checks against real local tracking, never demo fixtures."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from basketball_tactics.named_review import packet_container, prompt_for, validate_named_review
from basketball_tactics.tactical_review import digest, encode
from scripts.prepare_named_reviews import prepare, publish

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "outputs/multi-game-patterns-20261129/collection"
PREPARED = ROOT / "outputs/named-llm-inputs-20261130-v2"
PUBLISHED = ROOT / "outputs/named-llm-reviews-20261130"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def real():
    if not (PUBLISHED / "manifest.json").exists():
        pytest.skip("Real local named-action evidence unavailable")
    manifest = read(PUBLISHED / "manifest.json")
    entry = next(e for e in manifest["clips"] if e.get("named_review_path"))
    return entry, read(PUBLISHED / entry["path"]), read(PUBLISHED / entry["named_play_path"])


def test_all_packets_reproduce_source_and_keep_original_bytes(real):
    manifest = read(PUBLISHED / "manifest.json")
    total, reviews, resources = 0, 0, 0
    fields = ["path", "analysis_path", "review_path", "tactics_path", "tactical_packet_path", "tactical_review_path", "named_play_path"]
    for e in manifest["clips"]:
        for field in fields:
            if field in e:
                assert (BASE/e[field]).read_bytes() == (PUBLISHED/e[field]).read_bytes()
                resources += 1
        if "named_packet_path" not in e:
            continue
        raw = (PUBLISHED/e["path"]).read_bytes()
        named = (PUBLISHED/e["named_play_path"]).read_bytes()
        packet = read(PUBLISHED/e["named_packet_path"])
        assert packet == packet_container(json.loads(raw), json.loads(named), digest(raw), digest(named))
        for p in packet["packets"]:
            original = deepcopy(p); fingerprint = original.pop("fingerprint")
            assert fingerprint == digest(encode(original))
            assert len(p["player_order"]) == 10
            assert len(p["trajectory"]) <= 40 and p["sampling"]["interpolation"] is False
            assert all(len(row["xy"]) == 10 for row in p["trajectory"])
            total += 1
        if "named_review_path" in e:
            review = read(PUBLISHED/e["named_review_path"])
            assert review["source"]["input_packets_sha256"] == digest((PUBLISHED/e["named_packet_path"]).read_bytes())
            for row in review["reviews"]:
                p = next(p for p in packet["packets"] if p["candidate_id"] == row["candidate_id"])
                validate_named_review(row["review"], p)
                reviews += 1
    assert (total, reviews, resources) == (20, 6, 1343)


@pytest.mark.parametrize("fault", ["synthetic", "measurement", "discontinuity", "role"])
def test_rejects_changed_source_or_invalid_evidence(real, fault):
    entry, clip, named = deepcopy(real)
    c = named["candidates"][0]
    if fault == "synthetic":
        clip["provenance"]["is_synthetic"] = True
    elif fault == "measurement":
        c["measurements"][0]["value"] += 1
    elif fault == "discontinuity":
        clip["frames"][c["range"]["start_frame_index"]+1]["ball"]["break_before"] = True
    else:
        c["roles"][next(iter(c["roles"]))]["player_name"] = "Unknown"
    with pytest.raises(ValueError):
        packet_container(clip, named, named["source"]["input_clip_sha256"], "a"*64)


def test_review_rejects_foreign_citations_and_unconditional_advice(real):
    entry, _, _ = real
    p = read(PUBLISHED/entry["named_packet_path"])["packets"][0]
    r = read(PUBLISHED/entry["named_review_path"])["reviews"][0]["review"]
    bad = deepcopy(r); bad["observations"][0]["evidence_ids"] = ["foreign-frame"]
    with pytest.raises(ValueError):
        validate_named_review(bad, p)
    bad = deepcopy(r); bad["conditional_suggestions"][0]["condition"] = ""
    with pytest.raises(ValueError):
        validate_named_review(bad, p)
    value = prompt_for(p, "弱側提前接應的取捨？")
    assert "弱側提前接應的取捨？" in value and p["fingerprint"] in value
    with pytest.raises(ValueError):
        prompt_for(p, "長"*2001)


def test_publish_refuses_existing_target_or_stale_manifest(real, tmp_path):
    authored = ROOT/"reports/named-reviews-20261130.json"
    with pytest.raises(FileExistsError):
        prepare(BASE, PREPARED)
    with pytest.raises(FileExistsError):
        publish(BASE, PREPARED, authored, PUBLISHED)
    stale = tmp_path/"stale"; stale.mkdir()
    index = read(PREPARED/"index.json"); index["base_manifest_sha256"] = "0"*64
    (stale/"index.json").write_text(json.dumps(index), encoding="utf-8")
    target = tmp_path/"output"
    with pytest.raises(ValueError, match="provenance or source"):
        publish(BASE, stale, authored, target)
    assert not target.exists()


def test_new_http_resources_are_explicitly_whitelisted(real):
    from basketball_tactics.preview import create_server
    from tests.test_preview import request
    import threading
    entry, _, _ = real
    with create_server(PUBLISHED, port=0) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True); worker.start()
        try:
            for route in ["/named-llm.mjs", "/data/"+entry["named_packet_path"], "/data/"+entry["named_review_path"]]:
                status, headers, body = request(server, route)
                assert status == 200 and body and headers["Cache-Control"] == "no-store"
                assert request(server, route, method="HEAD")[2] == b""
            for route in ["/data/named-packets/unlisted.json", "/data/named-reviews/../manifest.json", "/data/prompts/private.txt"]:
                assert request(server, route)[0] == 404
        finally:
            server.shutdown(); worker.join(timeout=5)
