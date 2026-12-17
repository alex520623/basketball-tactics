"""Loopback-only single-worker web import registry for COURTSIDE.

Only explicit authorized Shorts URLs or uploaded MP4 bytes are accepted. No
browser-supplied filesystem path, shell command, model config or API key.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import threading
import uuid

from basketball_tactics.shorts_source import (source_descriptor, validate_source_descriptor, segment_descriptor,
    is_segment, imported_clip_id, IMPORTED_CLIP_PATTERN, MAX_SOURCE_SECONDS)
from basketball_tactics.video_segment import validate_segment_receipt
from basketball_tactics.video_import import run_import, CLASSIFICATION

MAX_UPLOAD = 1024 * 1024 * 1024
MAX_JSON = 10 * 1024 * 1024
MAX_JOBS = 100
JOB_ID = re.compile(r"[a-f0-9]{32}")
DOWNLOADS = {"tracking.json": "tracking", "quality.json": "quality_report",
             "ball-pixels.json": "ball_image_observations"}
STAGES = ("i3", "scene_scan", "i4a", "publish")


class ImportErrorHTTP(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def read_json(path):
    if path.stat().st_size > MAX_JSON:
        raise ValueError("JSON size exceeds limit")
    return json.loads(path.read_bytes())


def save_json(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8")
    temp.replace(path)


def verified_bytes(root, item, expected):
    if item["path"] != expected:
        raise ValueError("unexpected output path")
    path = (root / expected).resolve(strict=True)
    if not path.is_relative_to(root.resolve()) or not path.is_file() or path.stat().st_size > MAX_JSON:
        raise ValueError("unsafe or oversized JSON")
    raw = path.read_bytes()
    if len(raw) > MAX_JSON or hashlib.sha256(raw).hexdigest() != item["sha256"]:
        raise ValueError("output hash mismatch")
    return raw


def verify_result(root):
    root = Path(root).resolve(strict=True)
    receipt = read_json(root / "import_manifest.json")
    if (receipt["phase"] != "I5B" or receipt["status"] != "passed"
            or receipt["classification"] != CLASSIFICATION or receipt["accuracy_validated"] is not False
            or receipt["clip_specific_i4b_calibration_applied"] is not False
            or receipt["stages"] != dict.fromkeys(STAGES, "passed")):
        raise ValueError("I5B output is not a completed screened import")
    source = validate_source_descriptor(receipt["source"])
    if source["acquisition_mode"] == "fixture":
        raise ValueError("fixture cannot be published as real video")
    cid = imported_clip_id(source)
    expected = {
        "tracking": "screened/candidate_tracking.json",
        "quality_report": "screened/quality_report.json",
        "ball_image_observations": "screened/ball_image_observations.json",
        "viewer_manifest": "screened/export/manifest.json",
        "viewer_clip": f"screened/export/clips/{cid}.json",
        "scene_scan": "scene/scene_scan.json",
    }
    docs = {k: json.loads(verified_bytes(root, receipt["outputs"][k], v)) for k,v in expected.items()}
    manifest = docs["viewer_manifest"]
    clip = docs["viewer_clip"]
    if manifest["schema_version"] != "0.2.0" or len(manifest["clips"]) != 1:
        raise ValueError("invalid viewer manifest")
    entry = manifest["clips"][0]
    if (entry["clip_id"] != cid or entry["path"] != f"clips/{cid}.json"
            or entry["source_kind"] != "video_tracking" or clip["clip_id"] != cid
            or clip["schema_version"] != "0.2.0" or clip["provenance"]["video_source"] != source
            or clip["timeline"]["duration_ms"] != entry["duration_ms"]
            or clip["provenance"]["video_sha256"] != receipt["video_sha256"]
            or clip["provenance"]["source_file_sha256"] != receipt["outputs"]["tracking"]["sha256"]
            or len(clip["frames"]) != entry["frame_count"] or not clip["frames"]
            or len(clip["frames"]) != receipt["summary"]["frames"]
            or docs["quality_report"]["video_sha256"] != receipt["video_sha256"]
            or receipt["summary"]["court_ball_observed_frames"] != 0
            or any(f["ball"] is not None for f in clip["frames"])):
        raise ValueError("viewer identity, provenance or frame mismatch")
    if is_segment(source):
        segment=receipt.get("segment")
        validate_segment_receipt(source,segment,receipt["video_sha256"],len(clip["frames"]))
        if (clip["provenance"]["video_start_ms"]!=segment["first_frame_source_ms"] or
                docs["tracking"]["video_start_ms"]!=segment["first_frame_source_ms"] or
                docs["tracking"]["clip_id"]!=cid.removeprefix("video-") or
                abs(clip["timeline"]["duration_ms"]-(segment["last_frame_source_ms"]-segment["first_frame_source_ms"]))>2):
            raise ValueError("segment time or tracking ID mismatch")
    # Never advertise unsupported analysis routes from imported video data.
    safe_entry = {k: entry[k] for k in ("clip_id", "label", "path", "duration_ms", "frame_count", "source_kind")}
    return receipt, safe_entry


class ImportManager:
    def __init__(self, root, legacy_root, *, max_duration_s=30, runner=run_import, reserved_ids=()):
        self.root = Path(root).resolve()
        self.legacy_root = Path(legacy_root).resolve(strict=True)
        if not self.legacy_root.is_dir() or self.root.is_relative_to(self.legacy_root):
            raise ValueError("import storage must be outside legacy project")
        if not 1 <= max_duration_s <= 180:
            raise ValueError("invalid duration limit")
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_duration_s = max_duration_s
        self.runner = runner
        self.reserved = set(reserved_ids)
        self.lock = threading.RLock()
        self.repair_lock = threading.Lock()
        self.full_roster_lock = threading.Lock()
        self.e6_lock = threading.Lock()
        self.e6_cache = {}
        self.e6_failed = set()
        self.jobs = {}
        self.active = None
        self.entries = {}
        self._recover()

    def _folder(self, jid):
        if not JOB_ID.fullmatch(jid):
            raise ImportErrorHTTP(404, "找不到匯入任務。")
        p = self.root / jid
        if p.is_symlink() or not p.resolve().is_relative_to(self.root):
            raise ImportErrorHTTP(404, "找不到匯入任務。")
        return p

    def _save(self, jid):
        save_json(self._folder(jid) / "job.json", self.jobs[jid])

    def _recover(self):
        for folder in sorted(self.root.iterdir()):
            if not JOB_ID.fullmatch(folder.name) or not folder.is_dir() or folder.is_symlink():
                continue
            try:
                jid = folder.name
                job = read_json(folder/"job.json")
                if job["job_id"] != jid or job["state"] not in ("receiving","running","passed","failed","interrupted"):
                    continue
                if job["state"] in ("receiving","running"):
                    job.update(state="interrupted", error="上次服務停止；請重新匯入。")
                if job["state"] == "passed":
                    try:
                        receipt, entry = verify_result(folder/"result")
                        if entry["clip_id"] in self.reserved or entry["clip_id"] in self.entries:
                            raise ValueError("duplicate clip")
                        if receipt["source"]["video_id"] != job["video_id"] or (is_segment(receipt["source"]) and job.get("expected_clip_id")!=entry["clip_id"]):
                            raise ValueError("job source mismatch")
                        self.entries[entry["clip_id"]] = (jid, entry, receipt)
                    except (OSError, ValueError, KeyError, TypeError):
                        job.update(state="failed", error="已保存結果無法驗證或片段 ID 重複。")
                self.jobs[jid] = job
                if job["state"] != "passed":
                    self._save(jid)
            except (OSError, ValueError, KeyError, TypeError):
                continue

    def _new(self, source, state):
        cid = imported_clip_id(source)
        if cid in self.reserved or cid in self.entries:
            raise ImportErrorHTTP(409, "此片段已在資料庫；請直接選取既有片段。")
        if self.active:
            raise ImportErrorHTTP(409, "另一部影片正在處理，請等候完成。")
        if len(self.jobs) >= MAX_JOBS:
            raise ImportErrorHTTP(409, "本機任務數已達上限，請另設匯入資料夾。")
        jid = uuid.uuid4().hex
        self._folder(jid).mkdir()
        self.jobs[jid] = dict(job_id=jid, video_id=source["video_id"], url=source["canonical_url"],
                              mode=source["acquisition_mode"], state=state,
                              created_at=datetime.now(timezone.utc).isoformat(), error=None)
        if is_segment(source):
            self.jobs[jid].update(expected_clip_id=cid,start_ms=source["start_ms"],end_ms=source["end_ms"],
                                  source_kind=source["kind"])
        self.active = jid
        self._save(jid)
        return jid

    def submit(self, url, permission, *, stream=None, size=None, start_ms=None, end_ms=None):
        mode = "authorized_download" if stream is None else "local_mp4"
        try:
            if start_ms is None and end_ms is None:
                source = source_descriptor(url, mode, permission_attested=permission)
            else:
                source = segment_descriptor(url,mode,permission_attested=permission,start_ms=start_ms,end_ms=end_ms,
                     local_id=uuid.uuid4().hex if stream is not None else None,max_duration_s=self.max_duration_s)
        except (ValueError, TypeError) as exc:
            raise ImportErrorHTTP(400, str(exc)) from None
        if stream is not None and (type(size) is not int or not 0 < size <= MAX_UPLOAD):
            raise ImportErrorHTTP(413, "MP4 檔案必須介於 1 byte 與 1 GiB。")
        if stream is not None and shutil.disk_usage(self.root).free < size + 512*1024*1024:
            raise ImportErrorHTTP(413, "磁碟可用空間不足；請保留來源檔案及至少 512 MiB 處理空間。")
        with self.lock:
            jid = self._new(source, "receiving" if stream is not None else "running")
        local = None
        if stream is not None:
            try:
                local = self._folder(jid)/"source.mp4"
                with local.open("xb") as f:
                    remaining = size
                    while remaining:
                        block = stream.read(min(1024*1024, remaining))
                        if not block:
                            raise ValueError("incomplete upload")
                        f.write(block)
                        remaining -= len(block)
                with self.lock:
                    self.jobs[jid]["state"] = "running"
                    self._save(jid)
            except (OSError, ValueError):
                with self.lock:
                    self.jobs[jid].update(state="failed", error="MP4 上傳未完成。")
                    self.active = None
                    self._save(jid)
                if local:
                    local.unlink(missing_ok=True)
                raise ImportErrorHTTP(400, "MP4 上傳未完成。") from None
        # Non-daemon worker: stopping server does not silently cancel running GPU work.
        thread = threading.Thread(target=self._work, args=(jid, source, local), daemon=False)
        thread.start()
        return jid

    def _work(self, jid, source, local):
        folder = self._folder(jid)
        try:
            self.runner(output_dir=folder/"result", legacy_root=self.legacy_root,
                        url=source["canonical_url"], local_video=local,
                        authorized_download=local is None, permission_attested=True,
                        max_duration_s=self.max_duration_s,
                        **({"segment_source":source} if is_segment(source) else {}))
            receipt, entry = verify_result(folder/"result")
            if receipt["source"] != source:
                raise ValueError("receipt/source mismatch")
            with self.lock:
                self.entries[entry["clip_id"]] = (jid, entry, receipt)
                self.jobs[jid]["state"] = "passed"
        except Exception:
            with self.lock:
                self.jobs[jid].update(state="failed", error="匯入或輸出驗證失敗；請查看本機任務目錄與 I5B receipt。")
        finally:
            with self.lock:
                self.active = None
                self._save(jid)

    def seed(self, source_root):
        """Operator-only CLI option: copy verified result JSON, not raw video or models."""
        source_root = Path(source_root).resolve(strict=True)
        receipt, entry = verify_result(source_root)
        with self.lock:
            if entry["clip_id"] in self.entries:
                return
            if entry["clip_id"] in self.reserved:
                return
            jid = self._new(receipt["source"], "receiving")
            folder = self._folder(jid)/"result"
            folder.mkdir()
            try:
                for value in receipt["outputs"].values():
                    relative = value["path"]
                    # Only the already validated, known I5B outputs are copied.
                    if relative not in {"screened/candidate_tracking.json","screened/quality_report.json",
                                        "screened/ball_image_observations.json","screened/export/manifest.json",
                                        "scene/scene_scan.json", "screened/export/"+entry["path"]}:
                        raise ValueError("unexpected seed output")
                    raw = verified_bytes(source_root,value,relative)
                    dest = folder/relative
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    dest.write_bytes(raw)
                save_json(folder/"import_manifest.json",receipt)
                receipt, entry = verify_result(folder)
                self.entries[entry["clip_id"]] = (jid,entry,receipt)
                self.jobs[jid].update(state="passed",mode="existing_result")
            except Exception:
                self.jobs[jid].update(state="failed",error="既有結果未通過驗證。")
                raise
            finally:
                self.active = None
                self._save(jid)

    def catalog(self):
        with self.lock:
            return [deepcopy(e) for _,e,_ in self.entries.values()]

    def clip_bytes(self, relative):
        if not re.fullmatch(r"clips/"+IMPORTED_CLIP_PATTERN+r"\.json",relative):
            return None
        cid = Path(relative).stem
        with self.lock:
            item = self.entries.get(cid)
        if not item:
            return None
        jid, _, receipt = item
        return verified_bytes(self._folder(jid)/"result",receipt["outputs"]["viewer_clip"],"screened/export/"+relative)

    def evidence_documents(self, cid):
        # Only already-published imports can use the video-analysis pathway.
        with self.lock:
            item=self.entries.get(cid)
        if item is None:
            from basketball_tactics.llm import ReviewError
            raise ReviewError("no_video_evidence","此片段沒有可核對的匯入影片證據。",404)
        jid,entry,receipt=item
        root=self._folder(jid)/"result"
        clip=json.loads(verified_bytes(root,receipt["outputs"]["viewer_clip"],"screened/export/"+entry["path"]))
        quality=json.loads(verified_bytes(root,receipt["outputs"]["quality_report"],"screened/quality_report.json"))
        verified_bytes(root,receipt["outputs"]["tracking"],"screened/candidate_tracking.json")
        hashes={"video_sha256":receipt["video_sha256"],
                "viewer_clip_sha256":receipt["outputs"]["viewer_clip"]["sha256"],
                "tracking_sha256":receipt["outputs"]["tracking"]["sha256"],
                "quality_report_sha256":receipt["outputs"]["quality_report"]["sha256"]}
        if is_segment(receipt["source"]):
            validate_segment_receipt(receipt["source"],receipt["segment"],receipt["video_sha256"],len(clip["frames"]))
            hashes["original_video_sha256"]=receipt["segment"]["original_video_sha256"]
        return clip,quality,hashes

    def repair_document(self, cid):
        """Allowlisted, published local imports only; synchronous read-only CPU work."""
        with self.lock:
            item = self.entries.get(cid)
        if item is None:
            raise ImportErrorHTTP(404,"此片段沒有可核對的匯入影片資料。")
        jid,entry,receipt=item
        if not self.repair_lock.acquire(blocking=False):
            raise ImportErrorHTTP(409,"另一個補值預覽正在計算，請稍後重試。")
        try:
            from basketball_tactics.video_trajectory_repair import build_repair_document
            doc=build_repair_document(self._folder(jid)/"result")
            if (doc["clip_id"]!=entry["clip_id"] or
                    doc["viewer_clip_sha256"]!=receipt["outputs"]["viewer_clip"]["sha256"] or
                    doc["tracking_sha256"]!=receipt["outputs"]["tracking"]["sha256"] or
                    doc["quality_sha256"]!=receipt["outputs"]["quality_report"]["sha256"] or
                    doc["video_sha256"]!=receipt["video_sha256"]):
                raise ValueError("repair identity mismatch")
            raw=json.dumps(doc,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode("utf-8")
            if len(raw)>MAX_JSON:
                raise ValueError("repair document too large")
            return raw
        except Exception:
            raise ImportErrorHTTP(409,"原始 I3 或匯入資料缺失／驗證失敗，無法顯示補值；原始回放仍可使用。") from None
        finally:
            self.repair_lock.release()

    def full_roster_document(self, cid, *, ball_proxy=False, ball_3d=False):
        """Verified full-video imports only; read-only, isolated display result."""
        with self.lock:
            item = self.entries.get(cid)
        if item is None:
            raise ImportErrorHTTP(404,"此片段沒有可核對的匯入影片資料。")
        jid,entry,receipt=item
        if not is_segment(receipt["source"]):
            raise ImportErrorHTTP(404,"完整陣容重建只支援精華影片指定區間。")
        if not self.full_roster_lock.acquire(blocking=False):
            raise ImportErrorHTTP(409,"另一個完整陣容正在計算，請稍後重試。")
        try:
            from basketball_tactics.video_full_roster import build_verified_document, json_bytes
            if ball_proxy:
                from basketball_tactics.video_ball_projection import build_verified_proxy
                doc=build_verified_proxy(self._folder(jid)/"result")
            else:
                doc=build_verified_document(self._folder(jid)/"result")
            if (doc["clip_id"]!=entry["clip_id"] or
                doc["source_hashes"]["viewer_clip_sha256"]!=receipt["outputs"]["viewer_clip"]["sha256"] or
                doc["source_hashes"]["tracking_sha256"]!=receipt["outputs"]["tracking"]["sha256"] or
                doc["source_hashes"]["quality_report_sha256"]!=receipt["outputs"]["quality_report"]["sha256"] or
                doc["source_hashes"]["video_sha256"]!=receipt["video_sha256"] or
                doc["source_hashes"]["original_video_sha256"]!=receipt["segment"]["original_video_sha256"] or
                (ball_proxy and doc["source_hashes"]["ball_image_sha256"]!=receipt["outputs"]["ball_image_observations"]["sha256"])):
                raise ValueError("reconstruction receipt mismatch")
            if ball_3d:
                from basketball_tactics.video_ball_3d import build_3d_or_fallback
                doc=build_3d_or_fallback(doc)
            raw=json_bytes(doc)
            if len(raw)>MAX_JSON:
                raise ImportErrorHTTP(413,"完整陣容資料太大，請選擇較短的精華影片區間。")
            return raw
        except ImportErrorHTTP:
            raise
        except Exception:
            raise ImportErrorHTTP(409,"匯入資料缺失或驗證失敗；原始回放仍可使用。") from None
        finally:
            self.full_roster_lock.release()

    def e6_document(self,cid,*,analysis=False):
        """One computation per source per server. Never overwrite verified input."""
        with self.lock:
            item=self.entries.get(cid)
        if item is None or not is_segment(item[2]["source"]):
            raise ValueError("only verified full video segments")
        jid,entry,receipt=item
        root=self._folder(jid)/"result"
        # Verify the published result bytes before reusing a cached reconstruction.
        current,_=verify_result(root)
        if current!=receipt:raise ValueError("receipt changed")
        with self.e6_lock:
            if cid in self.e6_failed:raise ValueError("E6 unavailable in current session")
            if cid not in self.e6_cache:
                from basketball_tactics.e6.pipeline import build
                try:display,conservative=build(root,self.legacy_root)
                except Exception:
                    self.e6_failed.add(cid)
                    # Local diagnostics only; no provider key or prompts.
                    import traceback
                    traceback.print_exc()
                    raise
                for d in (display,conservative):
                    h=d["source_hashes"]
                    if (d["clip_id"]!=cid or h["video_sha256"]!=receipt["video_sha256"] or
                        h["original_video_sha256"]!=receipt["segment"]["original_video_sha256"] or
                        any(h[k+"_sha256"]!=receipt["outputs"][k]["sha256"] for k in ("viewer_clip","tracking","quality_report")) or
                        h["ball_image_sha256"]!=receipt["outputs"]["ball_image_observations"]["sha256"]):
                        raise ValueError("E6 binding mismatch")
                if len(self.e6_cache)>=3:self.e6_cache.pop(next(iter(self.e6_cache)))
                self.e6_cache[cid]=(display,conservative)
            return deepcopy(self.e6_cache[cid][int(analysis)])

    def tactical_hypothesis_document(self, cid):
        """Recompute verified 10+1 independently of simultaneous viewer loading."""
        with self.lock:
            item=self.entries.get(cid)
        if item is None:
            raise ValueError("unpublished clip")
        jid,entry,receipt=item
        if not is_segment(receipt["source"]):
            raise ValueError("only full-video segments")
        try:
            return self.e6_document(cid,analysis=True)
        except Exception:
            pass # old R5/R4 remains available if locally required data is missing
        root=self._folder(jid)/"result"
        from basketball_tactics.video_full_roster import build_verified_document, json_bytes
        from basketball_tactics.video_ball_projection import build_verified_proxy
        try:
            d=build_verified_proxy(root)
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError):
            d=build_verified_document(root)
        hashes=d["source_hashes"]
        if (d["clip_id"]!=entry["clip_id"] or hashes["video_sha256"]!=receipt["video_sha256"] or
            hashes["original_video_sha256"]!=receipt["segment"]["original_video_sha256"] or
            any(hashes[k+"_sha256"]!=receipt["outputs"][k]["sha256"]
                for k in ("viewer_clip","tracking","quality_report")) or
            (d["kind"]=="video-ball-plane-proxy-1.0.0" and
             hashes["ball_image_sha256"]!=receipt["outputs"]["ball_image_observations"]["sha256"]) or
            len(json_bytes(d))>MAX_JSON):
            raise ValueError("reconstruction binding mismatch")
        return d

    def download(self, jid, name):
        with self.lock:
            entry = next(((e,r) for j,e,r in self.entries.values() if j==jid),None)
        if not entry or name not in DOWNLOADS:
            raise ImportErrorHTTP(404,"找不到已驗證的資料。")
        _,receipt=entry
        key=DOWNLOADS[name]
        expected={"tracking":"screened/candidate_tracking.json","quality_report":"screened/quality_report.json",
                  "ball_image_observations":"screened/ball_image_observations.json"}[key]
        return verified_bytes(self._folder(jid)/"result",receipt["outputs"][key],expected)

    def status(self):
        with self.lock:
            jobs = [deepcopy(j) for j in self.jobs.values()]
            published = {jid:(e,r) for jid,e,r in self.entries.values()}
            active = self.active
        for job in jobs:
            jid = job["job_id"]
            job["stages"] = dict.fromkeys(STAGES,"pending")
            if jid in published:
                entry, r = published[jid]
                job.update(stages=r["stages"],clip_id=entry["clip_id"],summary=r["summary"],
                           downloads={k:f"/api/import/jobs/{jid}/{k}" for k in DOWNLOADS})
                media=r.get("media",{})
                if all(type(media.get(k)) is int and media[k]>0 for k in ("width","height")):
                    job["media_dimensions"]={"width":media["width"],"height":media["height"]}
            else:
                try:
                    result = self._folder(jid)/"result"
                    r = read_json(result/"import_manifest.json")
                    job["stages"] = {k:r["stages"].get(k,"pending") for k in STAGES}
                    i3 = read_json(result/"i3/run_manifest.json")
                    job["i3_stages"] = i3["stages"]
                except (OSError,ValueError,KeyError,TypeError):
                    pass
        return {"enabled":True,"busy":active is not None,"max_duration_s":self.max_duration_s,
                "max_upload_bytes":MAX_UPLOAD,"max_source_duration_s":MAX_SOURCE_SECONDS,"jobs":sorted(jobs,key=lambda j:j["created_at"],reverse=True)}
