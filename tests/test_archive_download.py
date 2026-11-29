"""Transport faults use explicit test bytes; no network or dataset download."""

import hashlib
import io
from pathlib import Path
from urllib.error import HTTPError

import pytest

from scripts.download_sportvu_archives import acquire, download_all, inventory, verify


def entry_for(data):
    return {"name": "test.7z", "path": "test.7z", "size": len(data),
            "git_blob_sha": hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()}


def test_reviewed_inventory_count_and_size():
    path = Path(__file__).resolve().parents[1] / ".tools/annotation-audit-20261127/source-tree.json"
    if not path.exists():
        pytest.skip("Pinned local source tree is not present")
    entries = inventory(path)
    assert len(entries) == 636 and sum(e["size"] for e in entries) == 3793503906


def test_reuse_checks_git_hash_and_never_overwrites(tmp_path):
    data = b"explicit transport test fixture, not a real game"
    entry = entry_for(data)
    cache = tmp_path / "cache" / entry["name"]
    cache.parent.mkdir()
    cache.write_bytes(data)
    root = tmp_path / "download"
    (root / ".partial").mkdir(parents=True)
    assert acquire(entry, root, cache)["action"] == "copied_verified_local_archive"
    assert acquire(entry, root)["action"] == "verified_existing"
    assert (root / entry["name"]).read_bytes() == data
    (root / entry["name"]).write_bytes(b"x" * len(data))
    with pytest.raises(ValueError, match="hash mismatch"):
        acquire(entry, root)
    assert (root / entry["name"]).read_bytes() == b"x" * len(data)


def test_short_response_is_not_published_or_retried(tmp_path, monkeypatch):
    expected = b"complete test bytes"
    entry = entry_for(expected)
    calls = []
    def response(*args, **kwargs):
        calls.append(1)
        stream = io.BytesIO(expected[:-1])
        stream.headers = {}
        return stream
    monkeypatch.setattr("scripts.download_sportvu_archives.request.urlopen", response)
    (tmp_path / ".partial").mkdir()
    with pytest.raises(ValueError, match="unexpected size"):
        acquire(entry, tmp_path)
    assert len(calls) == 1 and not (tmp_path / entry["name"]).exists()
    assert len(list((tmp_path / ".partial").iterdir())) == 1


def test_first_http_error_stops_scheduling_and_preserves_receipt(tmp_path, monkeypatch):
    calls = []
    def forbidden(*args, **kwargs):
        calls.append(1)
        raise HTTPError("https://example.invalid/test", 429, "test rate limit", {"Retry-After": "60"}, None)
    monkeypatch.setattr("scripts.download_sportvu_archives.request.urlopen", forbidden)
    first = entry_for(b"test data")
    entries = [dict(first, name=f"test{i}.7z") for i in range(3)]
    result = download_all(entries, tmp_path, workers=1)
    assert len(calls) == 1 and not result["complete"] and result["failures"][0]["http_status"] == 429
    assert Path(result["receipts"]).is_file() and Path(result["summary_path"]).is_file()


def test_invalid_length_never_overwrites_file_appearing_during_download(tmp_path, monkeypatch):
    data = b"explicit test bytes"
    entry = entry_for(data)
    (tmp_path / ".partial").mkdir()
    def response(*args, **kwargs):
        (tmp_path / entry["name"]).write_bytes(b"preserve this independently created file")
        stream = io.BytesIO(data)
        stream.headers = {"Content-Length": str(len(data))}
        return stream
    monkeypatch.setattr("scripts.download_sportvu_archives.request.urlopen", response)
    with pytest.raises(FileExistsError):
        acquire(entry, tmp_path)
    assert (tmp_path / entry["name"]).read_bytes() == b"preserve this independently created file"
