"""I10R6: exercise real loopback API without media downloads, GPU or LLM."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import threading

from basketball_tactics.preview import create_server
from basketball_tactics.web_import import ImportManager, verify_result
from basketball_tactics.video_ball_projection import build_verified_proxy
from basketball_tactics.video_full_roster import build_verified_document, json_bytes


def request(server, path, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=180)
    try:
        c.request("GET", path, headers=headers or {})
        r = c.getresponse()
        return r.status, r.read()
    finally:
        c.close()


def test_real_segment_proxy_route_and_fallback(tmp_path, monkeypatch):
    root = Path(os.environ["VIDEO_I10R5_SEGMENT"])
    artifacts = Path(os.environ["VIDEO_I10R6_ARTIFACT_DIR"])
    receipt, entry = verify_result(root)
    expected = build_verified_proxy(root)
    baseline = build_verified_document(root)
    before_manifest = (root / "import_manifest.json").read_bytes()
    legacy = tmp_path / "legacy"
    legacy.mkdir()

    def forbidden(**kwargs):
        raise AssertionError("Unexpected inference or new import")
    manager = ImportManager(tmp_path / "jobs", legacy, runner=forbidden)
    manager.seed(root)
    server = create_server(None, port=0, import_manager=manager)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        cid = entry["clip_id"]
        head = {"X-Requested-With": "basketball-tactics"}
        route = "/api/video-ball-proxy/" + cid
        old_route = "/api/video-full-roster/" + cid
        raw_route = "/data/" + entry["path"]
        before = request(server, raw_route)
        assert before[0] == 200
        evidence_before = manager.evidence_documents(cid)
        assert request(server, route)[0] == 403
        assert request(server, route, {**head, "Origin": "https://example.invalid"})[0] == 403
        assert request(server, "/api/video-ball-proxy/unknown", head)[0] == 404
        assert request(server, old_route, head) == (200, json_bytes(baseline))
        code, raw = request(server, route, head)
        assert code == 200, raw[:500]
        assert raw == json_bytes(expected)
        d = json.loads(raw)
        assert d["base_full_roster_sha256"] == hashlib.sha256(json_bytes(baseline)).hexdigest()
        assert d["source_hashes"]["viewer_clip_sha256"] == hashlib.sha256(before[1]).hexdigest()
        assert d["policy"]["use_for_tactical_evidence"] is False
        assert d["summary"]["fully_positioned_10plus1_frames"] == len(d["frames"])
        assert d["summary"]["ball_observed_frames"] == 0
        assert all(f["players"] == g["players"] for f, g in zip(d["frames"], baseline["frames"], strict=True))
        assert request(server, raw_route) == before
        assert manager.evidence_documents(cid) == evidence_before
        assert (root / "import_manifest.json").read_bytes() == before_manifest

        # Explicitly prove the already reviewed R5 data has not changed.
        if cid == "video-segment-y-rbAhT_o--jQ-8000-14000":
            assert hashlib.sha256(raw).hexdigest() == "e84b520b0b1fd803d96a792560a02bd9ee4df22dc6999ed7128b1cbae9cc1e16"
            assert d["ball_diagnostics"]["selected_proxy_anchors"] == 56
        (artifacts / "segment_proxy_api.json").write_bytes(raw)
        (artifacts / "segment_baseline_api.json").write_bytes(json_bytes(baseline))
        (artifacts / "segment_raw_viewer.json").write_bytes(before[1])

        # Missing I3/calibration files must not stop raw/R4 playback.
        import basketball_tactics.video_ball_projection as mod
        def missing(*args, **kwargs):
            raise FileNotFoundError("Test: raw calibration unavailable")
        monkeypatch.setattr(mod, "build_verified_proxy", missing)
        assert request(server, route, head)[0] == 409
        assert request(server, old_route, head) == (200, json_bytes(baseline))
        assert request(server, raw_route) == before
        assert manager.evidence_documents(cid) == evidence_before
        assert request(server, "/video-full-roster.mjs")[0] == 200
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
