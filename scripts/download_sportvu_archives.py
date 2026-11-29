"""Download the pinned SportVU archives, verify Git blob hashes, and never overwrite files."""

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from urllib import error, request
from uuid import uuid4

COMMIT = "f7d4cf2c7e607029abfd5715a0d4073bedae328e"
PREFIX = "data/2016.NBA.Raw.SportVU.Game.Logs/"
BASE_URL = f"https://raw.githubusercontent.com/linouk23/NBA-Player-Movements/{COMMIT}/"


def inventory(path):
    tree = json.loads(Path(path).read_text(encoding="utf-8"))
    if tree.get("sha") != COMMIT or tree.get("truncated") is not False:
        raise ValueError("A complete inventory for the pinned source commit is required")
    entries, names = [], set()
    for item in tree["tree"]:
        if not item["path"].startswith(PREFIX) or not item["path"].endswith(".7z"):
            continue
        name = item["path"][len(PREFIX):]
        if (item.get("type") != "blob" or not re.fullmatch(r"[A-Za-z0-9._-]+\.7z", name)
                or name.casefold() in names or not re.fullmatch(r"[a-f0-9]{40}", item["sha"])
                or type(item.get("size")) is not int or item["size"] < 0):
            raise ValueError("Unsafe, duplicate or invalid archive inventory entry")
        names.add(name.casefold())
        entries.append({"name": name, "path": item["path"], "size": item["size"], "git_blob_sha": item["sha"]})
    if len(entries) != 636 or sum(e["size"] for e in entries) != 3793503906:
        raise ValueError("Archive inventory differs from the reviewed pinned dataset")
    return entries


def verify(path, entry):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != entry["size"]:
        raise ValueError(f"Archive is missing, a symlink, or has an unexpected size: {path.name}")
    blob, sha256 = hashlib.sha1(f"blob {entry['size']}\0".encode("ascii")), hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            blob.update(chunk)
            sha256.update(chunk)
    if blob.hexdigest() != entry["git_blob_sha"]:
        raise ValueError(f"Git blob hash mismatch; file preserved: {path.name}")
    return sha256.hexdigest()


def acquire(entry, destination, reuse=None):
    target = destination / entry["name"]
    if target.exists() or target.is_symlink():
        return {**entry, "action": "verified_existing", "sha256": verify(target, entry)}
    partial = destination / ".partial" / f"{entry['name']}.{uuid4().hex}.part"
    if reuse is not None:
        verify(reuse, entry)
        with reuse.open("rb") as src, partial.open("xb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
        action = "copied_verified_local_archive"
    else:
        req = request.Request(BASE_URL + entry["path"], headers={"User-Agent": "basketball-tactics-local-download/1.0"})
        # One request per attempt. Errors leave partial bytes intact for inspection.
        with request.urlopen(req, timeout=60) as response, partial.open("xb") as dst:
            length = response.headers.get("Content-Length")
            if length is not None and int(length) != entry["size"]:
                raise ValueError(f"Source Content-Length differs from inventory: {entry['name']}")
            count = 0
            for chunk in iter(lambda: response.read(1024 * 1024), b""):
                count += len(chunk)
                if count > entry["size"]:
                    raise ValueError(f"Response exceeds expected size: {entry['name']}")
                dst.write(chunk)
        action = "downloaded"
    digest = verify(partial, entry)
    # Windows rename fails if the final name exists. POSIX rename would overwrite,
    # so use a no-clobber hard link there and remove only our temporary link.
    if os.name == "nt":
        os.rename(partial, target)
    else:
        os.link(partial, target)
        partial.unlink()
    return {**entry, "action": action, "sha256": digest}


def download_all(entries, destination, reuse_archive=None, workers=4):
    root = Path(destination).resolve()
    root.mkdir(parents=True, exist_ok=True)
    for folder in (".partial", "receipts"):
        path = root / folder
        if path.is_symlink():
            raise ValueError("Download metadata folders must not be symlinks")
        path.mkdir(exist_ok=True)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    receipts = root / "receipts" / f"download-{run_id}.jsonl"
    summary_path = root / "receipts" / f"summary-{run_id}.json"
    with (root / "receipts" / f"inventory-{run_id}.json").open("x", encoding="utf-8") as stream:
        json.dump({"source_commit": COMMIT, "entries": entries}, stream, indent=2)
    reuse = Path(reuse_archive).resolve(strict=True) if reuse_archive else None
    records, failures, total_bytes = [], [], 0
    iterator = iter(entries)
    with receipts.open("x", encoding="utf-8", buffering=1) as log, ThreadPoolExecutor(max_workers=workers) as pool:
        def submit(entry):
            cached = reuse if reuse is not None and reuse.name == entry["name"] else None
            return pool.submit(acquire, entry, root, cached)
        pending = {submit(entry): entry for entry in [next(iterator, None) for _ in range(workers)] if entry is not None}
        while pending:
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                entry = pending.pop(future)
                try:
                    record = future.result()
                    records.append(record)
                    total_bytes += entry["size"]
                    log.write(json.dumps({"status": "verified", **record}, ensure_ascii=False) + "\n")
                except Exception as exc:
                    failure = {"name": entry["name"], "error_type": type(exc).__name__, "message": str(exc)}
                    if isinstance(exc, error.HTTPError):
                        failure.update(http_status=exc.code, retry_after=exc.headers.get("Retry-After"))
                    failures.append(failure)
                    log.write(json.dumps({"status": "failed", **failure}, ensure_ascii=False) + "\n")
                    print(json.dumps({"stopped_scheduling": True, **failure}), flush=True)
                if not failures:
                    next_entry = next(iterator, None)
                    if next_entry is not None:
                        pending[submit(next_entry)] = next_entry
            if len(records) % 20 < len(done) or not pending:
                print(json.dumps({"verified": len(records), "total": len(entries), "verified_bytes": total_bytes,
                                  "failed": len(failures)}), flush=True)
    result = {"source_commit": COMMIT, "archive_count": len(entries), "verified_count": len(records),
              "verified_bytes": total_bytes, "expected_bytes": sum(e["size"] for e in entries),
              "complete": len(records) == len(entries) and not failures, "failures": failures,
              "source_size_anomalies": [e for e in entries if e["size"] < 100_000],
              "downloaded_count": sum(r["action"] == "downloaded" for r in records),
              "reused_count": sum(r["action"] != "downloaded" for r in records),
              "receipts": str(receipts), "destination": str(root), "summary_path": str(summary_path),
              "validation_scope": "Source byte size and Git blob SHA-1 verified; SHA-256 recorded. Archive/game usability not evaluated."}
    with summary_path.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--reuse-archive", type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=4)
    args = parser.parse_args()
    result = download_all(inventory(args.inventory), args.destination, args.reuse_archive, args.workers)
    raise SystemExit(0 if result["complete"] else 1)
