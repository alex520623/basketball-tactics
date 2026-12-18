"""Local upload storage and isolated nbacv preprocessing jobs."""

from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import uuid

from basketball_tactics.llm import ReviewError
from basketball_tactics.video_tracking import MAX_VIDEO_FRAMES, VIDEO_ID, adapt_tracking


MAX_UPLOAD = 128 * 1024 * 1024
MAX_JSON = 32 * 1024 * 1024
FORMATS = {".mp4": "mov", ".mov": "mov", ".mkv": "matroska", ".avi": "avi"}
MEDIA_TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo"}
PROFILES = {"baseline", "yolo11x", "no-stitch", "botsort-reid"}
OUTPUTS = {"tracking": "tracking.json", "qa": "tracking_qa.json", "replay": "replay.json"}
STAGES = ("驗證影片", "偵測球員", "建立軌跡", "校正球場", "分群與球偵測", "匯出及驗證 JSON")


def _json_file(path):
    if path.is_symlink() or path.stat().st_size > MAX_JSON:
        raise ValueError("JSON 檔案不符大小或路徑限制。")
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")), encoding="utf-8")
    temp.replace(path)


class NbacvRunner:
    def __init__(self, tools):
        self.tools = Path(tools).resolve()
        self.upstream = self.tools / "upstream"
        self.python = self.tools / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        self.scripts = Path(__file__).resolve().parents[2] / "tools" / "nbacv" / "custom"
        bin_dirs = sorted((self.tools / "ffmpeg").glob("*/bin"))
        bin_dirs.extend(sorted((self.tools / "ffmpeg-btbn").glob("*/bin")))
        bin_dirs.append(self.tools / "ffmpeg" / "bin")
        ffprobe = "ffprobe.exe" if os.name == "nt" else "ffprobe"
        self.ffprobe = next((str(bin_dir / ffprobe) for bin_dir in bin_dirs if (bin_dir / ffprobe).is_file()), None) or shutil.which("ffprobe")
        self.env = {**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1",
                    "HF_HOME": str(self.tools / "hf-cache"), "HF_HUB_OFFLINE": "1",
                    "YOLO_CONFIG_DIR": str(self.tools / "ultralytics"), "YOLO_OFFLINE": "true"}
        if self.ffprobe:
            self.env["PATH"] = str(Path(self.ffprobe).parent) + os.pathsep + self.env.get("PATH", "")

    def missing(self, profile):
        required = [self.python, self.upstream / "pyproject.toml", self.scripts / "export_tracking_json_v2.py",
                    self.scripts / "observed_recovery.py", self.scripts / "crowded_roles.py",
                    self.upstream / "models/court_yolo11m_pose.pt", self.upstream / "models/wasb_basketball_best.pth.tar",
                    self.upstream / ("yolo11m.pt" if profile == "baseline" else "yolo11x.pt")]
        if profile == "botsort-reid":
            required.append(self.upstream / "yolo11n-cls.pt")
        return [p.name for p in required if not p.is_file()] + ([] if self.ffprobe else ["ffprobe"])

    def probe(self, video):
        try:
            result = subprocess.run([self.ffprobe, "-v", "error", "-protocol_whitelist", "file,pipe",
                                     "-f", FORMATS[video.suffix], "-select_streams", "v:0", "-count_frames",
                                     "-show_entries", "stream=width,height,avg_frame_rate,nb_read_frames:format=duration",
                                     "-of", "json", str(video)],
                                    capture_output=True, check=True, timeout=60, env=self.env)
            metadata = json.loads(result.stdout)
            stream = metadata["streams"][0]
            if (not 2 <= int(stream["nb_read_frames"]) <= MAX_VIDEO_FRAMES
                    or not 0 < float(metadata["format"]["duration"]) <= 60.1
                    or not 0 < Fraction(stream["avg_frame_rate"]) <= 120
                    or not 1 <= stream["width"] <= 4096 or not 1 <= stream["height"] <= 2160):
                raise ValueError("unsupported video dimensions or run length")
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError, ZeroDivisionError):
            raise ValueError("無法解碼影片，或超過 60 秒、3,600 幀或 4096×2160 的支援範圍。") from None

    def __call__(self, directory, job, set_stage):
        video = directory / ("source" + job["extension"])
        self.probe(video)
        profile = job["profile"]
        detector = "yolo11m.pt" if profile == "baseline" else "yolo11x.pt"
        baseline = directory / "pipeline"
        with (directory / "worker.log").open("ab") as log:
            def run(args):
                log.write(("\n" + " ".join(str(value) for value in args[:2]) + "\n").encode("utf-8"))
                log.flush()
                subprocess.run([str(self.python), *map(str, args)], cwd=self.upstream, env=self.env,
                               stdout=log, stderr=subprocess.STDOUT, timeout=1800, check=True)

            set_stage("pipeline")
            run([self.scripts / "run_pipeline.py", video, baseline, detector])
            artifacts = baseline
            if profile in {"no-stitch", "botsort-reid"}:
                set_stage("experiment")
                experiment = "run_tracking_ablation.py" if profile == "no-stitch" else "run_botsort_experiment.py"
                artifacts = directory / "experiment"
                run([self.scripts / experiment, "--video", video, "--source", baseline, "--output", artifacts])
            set_stage("export")
            options = ["--anonymous-teams"] if job["team0"] == "unknown" else []
            run([self.scripts / "export_tracking_json_v2.py", "--input-dir", artifacts, "--video", video,
                 "--output", directory / OUTPUTS["tracking"], "--clip-id", job["id"],
                 "--source-video", job["name"], "--team0-id", "B" if job["team0"] == "B" else "A", "--recover-observed", "--exclude-crowded-outliers", *options])


class VideoJobs:
    def __init__(self, root, runner):
        self.root = Path(root).resolve()
        self.runner = runner
        self.worker = threading.Lock()
        self.state_lock = threading.Lock()
        self.active = None

    def _directory(self, job_id):
        if not VIDEO_ID.fullmatch(job_id):
            raise ReviewError("video_not_found", "找不到影片工作。", 404)
        path = self.root / job_id
        if not path.is_dir() or path.is_symlink() or path.resolve().parent != self.root:
            raise ReviewError("video_not_found", "找不到影片工作。", 404)
        return path

    def _save(self, directory, job):
        with self.state_lock:
            _write_json(directory / "job.json", job)

    def _exclusion_path(self, digest):
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ReviewError("video_metadata_invalid", "影片的來源雜湊無法核對。", 422)
        folder = self.root / "exclusions"
        if folder.is_symlink() or not folder.resolve().is_relative_to(self.root):
            raise ReviewError("video_metadata_invalid", "影片的棄用紀錄路徑無法核對。", 422)
        return folder / f"{digest}.json"

    def _exclusion_reason(self, digest):
        path = self._exclusion_path(digest)
        try:
            record = _json_file(path)
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            raise ReviewError("video_metadata_invalid", "影片的棄用紀錄無法讀取。", 422) from None
        if not isinstance(record, dict) or record.get("reason", "missing") not in (None, "slow_motion"):
            raise ReviewError("video_metadata_invalid", "影片的棄用紀錄格式不符。", 422)
        return record["reason"]

    def set_excluded(self, job_id, excluded):
        job = self.status(job_id)
        if job["state"] != "ready":
            raise ReviewError("video_not_ready", "影片完成處理後才能調整棄用狀態。", 409)
        path = self._exclusion_path(job["video_sha256"])
        reason = "slow_motion" if excluded else None
        try:
            with self.state_lock:
                path.parent.mkdir(parents=True, exist_ok=True)
                _write_json(path, {"reason": reason})
        except OSError:
            raise ReviewError("video_exclusion_write_failed", "無法儲存影片棄用狀態。", 500) from None
        return {"video_sha256": job["video_sha256"], "exclusion_reason": reason}

    def status(self, job_id):
        directory = self._directory(job_id)
        try:
            with self.state_lock:
                job = _json_file(directory / "job.json")
        except (OSError, ValueError):
            raise ReviewError("video_not_found", "找不到影片工作。", 404) from None
        if (not isinstance(job, dict) or job.get("id") != job_id or job.get("state") not in {"running", "ready", "error"}
                or not isinstance(job.get("created_at"), str)):
            raise ReviewError("video_metadata_invalid", "影片工作的本機紀錄無法核對。", 422)
        job["exclusion_reason"] = self._exclusion_reason(job.get("video_sha256"))
        if job["state"] == "running" and self.active != job_id:
            job.update(state="error", message="預覽服務已重啟，請重新上傳以建立新工作。")
        stage = job.get("stage")
        if stage == "pipeline" and job["state"] == "running":
            artifacts = directory / "pipeline"
            step = 1
            for index, filename in enumerate(("detections.json", "tracks.json", "calib.json"), 2):
                if (artifacts / filename).is_file():
                    step = index
            job["message"] = STAGES[step]
        return job

    def catalog(self):
        jobs = []
        for path in self.root.glob("video-*"):
            try:
                jobs.append(self.status(path.name))
            except ReviewError:
                continue
        profiles = {profile: self.runner.missing(profile) for profile in sorted(PROFILES)}
        return {"jobs": sorted(jobs, key=lambda job: job["created_at"], reverse=True),
                "profiles": profiles, "max_bytes": MAX_UPLOAD}

    def start(self, stream, length, name, profile, team0):
        extension = Path(name).suffix.lower()
        if (not re.fullmatch(r"[^<>:/\\|?*\x00-\x1f]{1,180}", name) or extension not in FORMATS
                or profile not in PROFILES or team0 not in {"unknown", "A", "B"}):
            raise ReviewError("video_parameters", "請選擇 MP4、MOV、MKV 或 AVI，以及有效的處理設定。", 400)
        if not 0 < length <= MAX_UPLOAD:
            raise ReviewError("video_size", "影片不可為空，且大小上限為 128 MiB。", 413)
        missing = self.runner.missing(profile)
        if missing:
            raise ReviewError("video_setup", "前處理尚未備妥：" + "、".join(missing), 503)
        if not self.worker.acquire(blocking=False):
            raise ReviewError("video_busy", "另一段影片正在處理，完成後可開始新工作。", 409)
        handed_to_worker = False
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            job_id = "video-" + uuid.uuid4().hex
            directory = self.root / job_id
            directory.mkdir()
            digest = hashlib.sha256()
            remaining = length
            upload = directory / ("source" + extension)
            with upload.open("xb") as output:
                while remaining:
                    chunk = stream.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise ReviewError("video_incomplete", "影片上傳不完整。", 400)
                    output.write(chunk)
                    digest.update(chunk)
                    remaining -= len(chunk)
            sha256 = digest.hexdigest()
            if self._exclusion_reason(sha256):
                upload.unlink()
                directory.rmdir()
                raise ReviewError("video_excluded", "這支影片已標記為慢動作。可從已棄用清單恢復。", 409)
            job = {"id": job_id, "name": name, "extension": extension, "profile": profile, "team0": team0,
                   "state": "running", "stage": "probe", "message": STAGES[0], "video_sha256": sha256,
                   "created_at": datetime.now(timezone.utc).isoformat()}
            self.active = job_id
            self._save(directory, job)
            threading.Thread(target=self._process, args=(directory, dict(job)), daemon=True).start()
            handed_to_worker = True
            return job
        except (OSError, TimeoutError) as exc:
            raise ReviewError("video_upload_failed", "無法完整儲存影片，請檢查磁碟空間或重新上傳。", 400) from exc
        finally:
            if not handed_to_worker:
                self.active = None
                self.worker.release()

    def _process(self, directory, job):
        def set_stage(stage):
            job.update(stage=stage, message={"pipeline": STAGES[1], "experiment": "執行追蹤實驗", "export": STAGES[-1]}[stage])
            self._save(directory, job)

        try:
            self.require_active(job["id"])
            self.runner(directory, job, set_stage)
            export, qa = (_json_file(directory / OUTPUTS[key]) for key in ("tracking", "qa"))
            entry, clip = adapt_tracking(export, qa, job)
            replay = directory / OUTPUTS["replay"]
            _write_json(replay, clip)
            with replay.open("rb") as source:
                replay_digest = hashlib.file_digest(source, "sha256").hexdigest()
            job.update(state="ready", stage="complete", message="回放與 Exporter V2 已就緒。", entry=entry,
                       positions=qa["player_statistics"]["exported_player_positions"],
                       breaks=qa["player_statistics"]["player_breaks"],
                       recovered_positions=qa["player_statistics"].get("recovered_observed_positions", 0),
                       review_available=sum(bool(frame["players"]) for frame in clip["frames"]) >= 2,
                       replay_sha256=replay_digest)
        except ReviewError as exc:
            job.update(state="error", message=str(exc))
        except (ValueError, subprocess.SubprocessError, OSError) as exc:
            message = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError) else "前處理未完成。請核對影片與本機 worker.log。"
            job.update(state="error", message=message)
        except Exception:
            job.update(state="error", message="前處理發生非預期錯誤，請核對本機 worker.log。")
        finally:
            try:
                self._save(directory, job)
            finally:
                self.active = None
                self.worker.release()

    def require_active(self, job_id):
        job = self.status(job_id)
        if job["exclusion_reason"]:
            raise ReviewError("video_excluded", "這支慢動作影片已棄用。", 409)
        return job

    def resource(self, job_id, kind):
        job = self.require_active(job_id)
        if job["state"] != "ready" or kind not in OUTPUTS:
            raise ReviewError("video_not_ready", "影片輸出尚未就緒。", 404)
        path = self._directory(job_id) / OUTPUTS[kind]
        if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_JSON:
            raise ReviewError("video_export_invalid", "無法核對輸出檔案。", 422)
        return path

    def source_media(self, job_id):
        job = self.status(job_id)
        extension = job.get("extension")
        if job["state"] != "ready" or extension not in MEDIA_TYPES:
            raise ReviewError("video_not_ready", "原始影片尚未就緒。", 404)
        path = self._directory(job_id) / ("source" + extension)
        try:
            if not path.is_file() or path.is_symlink() or not 0 < path.stat().st_size <= MAX_UPLOAD:
                raise OSError("Invalid source media")
        except OSError:
            raise ReviewError("video_source_missing", "找不到這個工作的原始影片。", 404) from None
        return path, MEDIA_TYPES[extension]

    def review_source(self, job_id):
        job = self.status(job_id)
        path = self.resource(job_id, "replay")
        try:
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != job["replay_sha256"]:
                raise ValueError("Changed replay")
            return job, json.loads(data)
        except (OSError, ValueError, KeyError):
            raise ReviewError("video_export_invalid", "回放來源已變更，無法送交模型。", 422) from None
