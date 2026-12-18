"""Loopback-only viewer for an existing export; never serve the project root."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import shutil
import sys
from urllib.parse import parse_qs, urlsplit

from basketball_tactics.annotations import AnnotationError, AnnotationStore
from basketball_tactics.coach import CoachService
from basketball_tactics.llm import ReviewError, ReviewService
from basketball_tactics.local_llm import LocalReviewService
from basketball_tactics.video_jobs import MAX_UPLOAD, NbacvRunner, VideoJobs


def video_byte_range(value, size):
    """Read one HTTP byte range without expanding it beyond the source file."""
    match = re.fullmatch(r"bytes=(\d{0,12})-(\d{0,12})", value, re.ASCII)
    if not match or not any(match.groups()) or size <= 0:
        raise ValueError("Invalid media range")
    first, last = match.groups()
    if not first:
        if int(last) == 0:
            raise ValueError("Empty media range")
        return max(0, size - int(last)), size - 1
    start, end = int(first), min(size - 1, int(last)) if last else size - 1
    if start > end:
        raise ValueError("Unsatisfiable media range")
    return start, end


def create_server(data_dir: Path | str | None, port: int = 8000, *, env_file=None, review_service=None,
                  local_review_service=None, video_jobs=None, annotation_store=None,
                  coach_service=None) -> ThreadingHTTPServer:
    if data_dir is None:
        if video_jobs is None:
            raise ValueError("Video-only mode requires a video service")
        root = video_jobs.root
        manifest_path = None
        manifest = {"schema_version": "0.2.0", "source_mode": "video", "clips": []}
    else:
        root = Path(data_dir).resolve(strict=True)
        if not root.is_dir():
            raise ValueError("data-dir must be an existing Backend export directory")
        manifest_path = root / "manifest.json"
        if manifest_path.is_symlink():
            raise ValueError("Manifest must be a regular file within data-dir")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("schema_version") != "0.2.0" or not isinstance(manifest.get("clips"), list) or not manifest["clips"]:
            raise ValueError("Export must have a nonempty JSON 0.2.0 manifest")
    assets = Path(__file__).resolve().parents[2] / "frontend"
    routes = {"/": (assets / "index.html", "text/html; charset=utf-8"),
              "/styles.css": (assets / "styles.css", "text/css; charset=utf-8"),
              "/app.mjs": (assets / "app.mjs", "text/javascript; charset=utf-8"),
              "/model.mjs": (assets / "model.mjs", "text/javascript; charset=utf-8"),
              "/workbench.mjs": (assets / "workbench.mjs", "text/javascript; charset=utf-8"),
              "/named-llm.mjs": (assets / "named-llm.mjs", "text/javascript; charset=utf-8"),
              "/manual-review.mjs": (assets / "manual-review.mjs", "text/javascript; charset=utf-8"),
              "/video.mjs": (assets / "video.mjs", "text/javascript; charset=utf-8"),
              "/workstation.mjs": (assets / "workstation.mjs", "text/javascript; charset=utf-8"),
              "/pass-options.mjs": (assets / "pass-options.mjs", "text/javascript; charset=utf-8"),
              "/annotations.mjs": (assets / "annotations.mjs", "text/javascript; charset=utf-8"),
              "/prediction.mjs": (assets / "prediction.mjs", "text/javascript; charset=utf-8"),
              "/learn.mjs": (assets / "learn.mjs", "text/javascript; charset=utf-8"),
              "/catalog.mjs": (assets / "catalog.mjs", "text/javascript; charset=utf-8"),
              "/pass-decision.mjs": (assets / "pass-decision.mjs", "text/javascript; charset=utf-8"),
              "/tactics-board.mjs": (assets / "tactics-board.mjs", "text/javascript; charset=utf-8"),
              "/coach.mjs": (assets / "coach.mjs", "text/javascript; charset=utf-8")}
    if manifest_path is not None:
        routes["/data/manifest.json"] = (manifest_path, "application/json; charset=utf-8")
    ids, paths = set(), set()
    for entry in manifest["clips"]:
        cid, relative = entry.get("clip_id"), entry.get("path")
        if (not isinstance(cid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", cid) or cid in ids
                or not isinstance(relative, str) or not re.fullmatch(r"clips/[A-Za-z0-9_-]+\.json", relative)
                or relative in paths):
            raise ValueError("Manifest contains duplicate IDs or unsafe clip paths")
        ids.add(cid)
        paths.add(relative)
        path = (root / relative).resolve(strict=True)
        if not path.is_relative_to(root):
            raise ValueError("Clip resolves outside data-dir")
        routes["/data/" + relative] = path, "application/json; charset=utf-8"
        analysis_relative = entry.get("analysis_path")
        if analysis_relative is not None:
            if analysis_relative != f"analysis/{cid}.json":
                raise ValueError("Manifest contains an unsafe analysis path")
            analysis_path = (root / analysis_relative).resolve(strict=True)
            if not analysis_path.is_relative_to(root):
                raise ValueError("Analysis resolves outside data-dir")
            routes["/data/" + analysis_relative] = analysis_path, "application/json; charset=utf-8"
        review_relative = entry.get("review_path")
        if review_relative is not None:
            if analysis_relative is None or review_relative != f"reviews/{cid}.json":
                raise ValueError("Manifest contains an unsafe review path or review without analysis")
            review_path = (root / review_relative).resolve(strict=True)
            if not review_path.is_relative_to(root):
                raise ValueError("Review resolves outside data-dir")
            routes["/data/" + review_relative] = review_path, "application/json; charset=utf-8"
        tactics_relative = entry.get("tactics_path")
        if tactics_relative is not None:
            if tactics_relative != f"tactics/{cid}.json":
                raise ValueError("Manifest contains an unsafe tactics path")
            tactics_path = (root / tactics_relative).resolve(strict=True)
            if not tactics_path.is_relative_to(root):
                raise ValueError("Tactics file resolves outside data-dir")
            routes["/data/" + tactics_relative] = tactics_path, "application/json; charset=utf-8"
        packet_relative = entry.get("tactical_packet_path")
        for field, folder, prerequisite in (("tactical_packet_path", "tactical-packets", tactics_relative),
                                             ("tactical_review_path", "tactical-reviews", packet_relative)):
            relative_resource = entry.get(field)
            if relative_resource is None:
                continue
            if not prerequisite or relative_resource != f"{folder}/{cid}.json":
                raise ValueError("Unsafe tactical review resource or missing prerequisite")
            resource = (root / relative_resource).resolve(strict=True)
            if not resource.is_relative_to(root):
                raise ValueError("Tactical review resource resolves outside data-dir")
            routes["/data/" + relative_resource] = resource, "application/json; charset=utf-8"
        named_relative = entry.get("named_play_path")
        if named_relative is not None:
            if named_relative != f"named-plays/{cid}.json":
                raise ValueError("Manifest contains an unsafe named-play path")
            named_path = (root / named_relative).resolve(strict=True)
            if not named_path.is_relative_to(root):
                raise ValueError("Named-play file resolves outside data-dir")
            routes["/data/" + named_relative] = named_path, "application/json; charset=utf-8"
        for field, folder, prerequisite in (("named_packet_path", "named-packets", named_relative),
                                             ("named_review_path", "named-reviews", entry.get("named_packet_path")),
                                             ("outcome_path", "outcomes", named_relative)):
            relative_resource = entry.get(field)
            if relative_resource is None:
                continue
            if not prerequisite or relative_resource != f"{folder}/{cid}.json":
                raise ValueError("Unsafe named-action review resource or missing prerequisite")
            resource = (root / relative_resource).resolve(strict=True)
            if not resource.is_relative_to(root):
                raise ValueError("Named-action review resource resolves outside data-dir")
            routes["/data/" + relative_resource] = resource, "application/json; charset=utf-8"
    for path, _ in routes.values():
        if not path.is_file() or path.stat().st_size > 10 * 1024 * 1024:
            raise ValueError(f"Preview file missing or exceeds the 10 MiB limit: {path.name}")
    service = review_service or ReviewService(root, manifest, env_file=env_file or assets.parent / ".env")
    local_service = local_review_service or LocalReviewService(root, manifest)
    # Gemini settings come from the same local .env; the key stays in this process.
    coach = coach_service or CoachService(local_service, env_file=env_file or assets.parent / ".env")
    local_service.cloud = coach
    frame_counts = {e["clip_id"]: e["frame_count"] for e in manifest["clips"]
                    if isinstance(e.get("clip_id"), str) and type(e.get("frame_count")) is int and e.get("named_play_path")}

    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self._respond(head_only=True)

        def do_GET(self):
            self._respond(head_only=False)

        def _json(self, status, value, head_only=False):
            body = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if not head_only:
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def _host_allowed(self):
            return self.headers.get("Host") in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}

        def _same_origin(self):
            return (self.headers.get("Origin") in (None, f"http://{self.headers.get('Host')}")
                    and self.headers.get("Sec-Fetch-Site") != "cross-site"
                    and self.headers.get("X-Requested-With") == "basketball-tactics")

        def _video_post(self, url):
            if not self._same_origin():
                raise ReviewError("origin_rejected", "僅接受本機工作區送出的影片或分析請求。", 403)
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,10}", lengths[0]) or self.headers.get("Transfer-Encoding") is not None:
                raise ReviewError("invalid_request", "請提供有效的請求長度。", 400)
            length = int(lengths[0])
            self.connection.settimeout(30)
            content_type = self.headers.get("Content-Type", "").split(";")[0].lower().strip()
            if url.path == "/api/video/jobs":
                if content_type != "application/octet-stream":
                    raise ReviewError("invalid_content_type", "請以影片二進位檔案上傳。", 415)
                if length <= 0 or length > MAX_UPLOAD:
                    raise ReviewError("video_size", "影片不可為空，且大小上限為 128 MiB。", 413)
                params = parse_qs(url.query, strict_parsing=True, max_num_fields=3, keep_blank_values=True)
                if set(params) != {"name", "profile", "team0"} or any(len(values) != 1 for values in params.values()):
                    raise ValueError("Invalid upload parameters")
                job = video_jobs.start(self.rfile, length, params["name"][0], params["profile"][0], params["team0"][0])
                self._json(202, job)
                return
            match = re.fullmatch(r"/api/video/jobs/(video-[0-9a-f]{32})/(analyze|exclude)", url.path)
            if not match:
                raise ReviewError("not_found", "找不到影片工作端點。", 404)
            if content_type != "application/json" or not 0 < length <= 16384:
                raise ReviewError("invalid_request", "請提供長度有效的 JSON 問題。", 400)
            body = json.loads(self.rfile.read(length))
            if match[2] == "exclude":
                if not isinstance(body, dict) or set(body) != {"excluded"} or type(body["excluded"]) is not bool:
                    raise ValueError("Invalid exclusion request")
                self._json(200, video_jobs.set_excluded(match[1], body["excluded"]))
                return
            if not isinstance(body, dict) or set(body) != {"question"} or not isinstance(body["question"], str) or len(body["question"]) > 2000:
                raise ValueError("Invalid video question")
            job, clip = video_jobs.review_source(match[1])
            result = local_service.analyze_video(job, clip, body["question"])
            video_jobs.require_active(match[1])
            self._json(200, result)

        def _annotation_post(self, route):
            if annotation_store is None:
                self._json(404, {"error": {"code": "annotations_disabled", "message": "標註功能未啟用。"}})
                return
            try:
                if not self._same_origin():
                    raise ReviewError("origin_rejected", "僅接受本機工作區送出的標註。", 403)
                if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                    raise ReviewError("invalid_content_type", "請以 JSON 送出標註。", 415)
                lengths = self.headers.get_all("Content-Length", [])
                if (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,6}", lengths[0])
                        or self.headers.get("Transfer-Encoding") is not None or not 0 < int(lengths[0]) <= 16384):
                    raise ReviewError("invalid_request", "標註內容長度不符。", 400)
                self.connection.settimeout(10)
                body = json.loads(self.rfile.read(int(lengths[0])))
                add = annotation_store.add_annotation if route == "/api/annotations" else annotation_store.add_prediction
                self._json(201, add(body, frame_counts))
            except ReviewError as exc:
                self._json(exc.status, {"error": {"code": exc.code, "message": str(exc)}})
            except AnnotationError as exc:
                self._json(400, {"error": {"code": "invalid_annotation", "message": str(exc)}})
            except (ValueError, UnicodeError, TimeoutError, OSError):
                self._json(400, {"error": {"code": "invalid_request", "message": "標註格式不符，未儲存。"}})

        def _coach_post(self):
            try:
                if not self._same_origin():
                    raise ReviewError("origin_rejected", "僅接受本機工作區送出的問題。", 403)
                if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                    raise ReviewError("invalid_content_type", "請以 JSON 送出問題。", 415)
                lengths = self.headers.get_all("Content-Length", [])
                if (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,6}", lengths[0])
                        or self.headers.get("Transfer-Encoding") is not None or not 0 < int(lengths[0]) <= 16384):
                    raise ReviewError("invalid_request", "問題內容長度不符。", 400)
                self.connection.settimeout(10)
                body = json.loads(self.rfile.read(int(lengths[0])))
                fields = {"provider", "clip_id", "candidate_id", "mode", "frame_index", "question", "selected_player_id",
                          "choice_player_id", "positions", "history"}
                ident = r"[A-Za-z0-9_-]{1,160}"
                if (not isinstance(body, dict) or set(body) != fields
                        or not all(isinstance(body[k], str) and re.fullmatch(ident, body[k]) for k in ("clip_id", "candidate_id"))
                        or not isinstance(body["question"], str) or not isinstance(body["mode"], str) or not isinstance(body["provider"], str)
                        or type(body["frame_index"]) is not int
                        or not all(body[k] is None or isinstance(body[k], str) and re.fullmatch(ident, body[k]) for k in ("selected_player_id", "choice_player_id"))):
                    raise ValueError("Invalid coach request")
                self._json(200, coach.ask(body))
            except ReviewError as exc:
                self._json(exc.status, {"error": {"code": exc.code, "message": str(exc)}})
            except (ValueError, UnicodeError, TimeoutError, OSError):
                self._json(400, {"error": {"code": "invalid_request", "message": "問題的請求格式不符。"}})
            except Exception:
                self._json(500, {"error": {"code": "internal_error", "message": "AI 服務發生錯誤；沒有顯示未驗證結果。"}})

        def do_POST(self):
            if not self._host_allowed():
                self._json(403, {"error": {"code": "host_rejected", "message": "Loopback host required"}})
                return
            url = urlsplit(self.path)
            if video_jobs is not None and url.path.startswith("/api/video/"):
                try:
                    self._video_post(url)
                except ReviewError as exc:
                    self._json(exc.status, {"error": {"code": exc.code, "message": str(exc)}})
                except (ValueError, UnicodeError, TimeoutError):
                    self._json(400, {"error": {"code": "invalid_request", "message": "影片或問題的請求格式不符。"}})
                return
            if url.path in ("/api/annotations", "/api/predictions"):
                self._annotation_post(url.path)
                return
            if url.path == "/api/coach/ask":
                self._coach_post()
                return
            facts_only = url.path == "/api/local-llm/facts"
            local = facts_only or url.path == "/api/local-llm/analyze"
            if not local and url.path != "/api/llm/analyze":
                self._json(404, {"error": {"code": "not_found", "message": "Unknown API route"}})
                return
            if not self._same_origin():
                self._json(403, {"error": {"code": "origin_rejected", "message": "Same-origin analysis request required"}})
                return
            if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                self._json(415, {"error": {"code": "invalid_content_type", "message": "JSON request required"}})
                return
            try:
                lengths = self.headers.get_all("Content-Length", [])
                if len(lengths) != 1 or self.headers.get("Transfer-Encoding") is not None:
                    raise ValueError("Invalid request framing")
                length = int(lengths[0])
                if not 0 < length <= (16 * 1024 if local else 1024):
                    self._json(413, {"error": {"code": "request_too_large", "message": "Analysis request exceeds size limit"}})
                    return
                self.connection.settimeout(10)
                body = json.loads(self.rfile.read(length))
                expected = {"clip_id", "candidate_id", "question", "request_id"} if local else {"clip_id"}
                provider = body.pop("provider", "ollama") if isinstance(body, dict) and url.path == "/api/local-llm/analyze" else "ollama"
                # cache_only: return a stored answer or 404, never call a model (used when a clip opens).
                cache_only = body.pop("cache_only", False) if isinstance(body, dict) and url.path == "/api/local-llm/analyze" else False
                if (provider not in ("ollama", "gemini") or cache_only not in (True, False) or not isinstance(body, dict) or set(body) != expected or not isinstance(body["clip_id"], str)
                        or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", body["clip_id"])):
                    raise ValueError("Invalid clip ID request")
                if local and (not isinstance(body["candidate_id"], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", body["candidate_id"])
                              or not isinstance(body["question"], str) or len(body["question"]) > 2000
                              or not isinstance(body["request_id"], str) or not re.fullmatch(r"[a-f0-9]{64}", body["request_id"])):
                    raise ValueError("Invalid local analysis request")
            except (ValueError, UnicodeError, TimeoutError, OSError):
                self._json(400, {"error": {"code": "invalid_request", "message": "Only valid IDs and a bounded question are accepted"}})
                return
            try:
                if local:
                    result = local_service.facts(**body) if facts_only else local_service.analyze(**body, provider=provider, cache_only=cache_only)
                else:
                    result = service.analyze(body["clip_id"])
                self._json(200, result)
            except ReviewError as exc:
                if exc.code == "not_cached":
                    # No stored answer is a normal outcome of the lookup, not an error.
                    self.send_response(204)
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return
                self._json(exc.status, {"error": {"code": exc.code, "message": str(exc)}})
            except Exception:
                self._json(500, {"error": {"code": "internal_error", "message": "本機分析服務發生錯誤；沒有顯示未驗證結果。"}})

        def _respond(self, head_only):
            if not self._host_allowed():
                self.send_error(403, "Loopback host required")
                return
            route = urlsplit(self.path).path
            if route == "/data/manifest.json" and manifest_path is None:
                self._json(200, manifest, head_only)
                return
            if route == "/api/coach/status":
                self._json(200, coach.status(), head_only)
                return
            if route == "/api/local-llm/status":
                self._json(200, local_service.status(), head_only)
                return
            if route == "/api/annotations":
                if annotation_store is None:
                    self._json(404, {"error": {"code": "annotations_disabled", "message": "標註功能未啟用。"}}, head_only)
                    return
                try:
                    self._json(200, annotation_store.read(), head_only)
                except (AnnotationError, ValueError, OSError):
                    self._json(500, {"error": {"code": "annotations_unreadable", "message": "標註檔無法讀取；未覆寫原檔。"}}, head_only)
                return
            if route.startswith("/api/llm/"):
                try:
                    if route == "/api/llm/status":
                        self._json(200, service.status(), head_only)
                    elif route.startswith("/api/llm/input/"):
                        cid = route.removeprefix("/api/llm/input/")
                        packet, digest = service.packet(cid)
                        self._json(200, {"packet": packet, "input_evidence_sha256": digest}, head_only)
                    else:
                        self._json(404, {"error": {"code": "not_found", "message": "Unknown API route"}}, head_only)
                except ReviewError as exc:
                    self._json(exc.status, {"error": {"code": exc.code, "message": str(exc)}}, head_only)
                except Exception:
                    self._json(500, {"error": {"code": "internal_error", "message": "無法讀取本機 LLM 設定或證據。"}}, head_only)
                return
            if route == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            if video_jobs is not None:
                try:
                    if route == "/api/video/jobs":
                        self._json(200, video_jobs.catalog(), head_only)
                        return
                    job_route = re.fullmatch(r"/api/video/jobs/(video-[0-9a-f]{32})(?:/(tracking|qa|source))?", route)
                    replay_route = re.fullmatch(r"/data/clips/(video-[0-9a-f]{32})\.json", route)
                    if job_route and not job_route[2]:
                        self._json(200, video_jobs.status(job_route[1]), head_only)
                        return
                    if job_route and job_route[2] == "source":
                        path, content_type = video_jobs.source_media(job_route[1])
                        self._file(path, content_type, video_jobs.root, head_only, media=True)
                        return
                    if job_route or (replay_route and route not in routes):
                        path = video_jobs.resource(job_route[1], job_route[2]) if job_route else video_jobs.resource(replay_route[1], "replay")
                        self._file(path, "application/json; charset=utf-8", video_jobs.root, head_only)
                        return
                except ReviewError as exc:
                    self._json(exc.status, {"error": {"code": exc.code, "message": str(exc)}}, head_only)
                    return
            if route not in routes:
                self.send_error(404, "Preview resource not found")
                return
            path, content_type = routes[route]
            boundary = root if route.startswith("/data/") else assets.resolve()
            self._file(path, content_type, boundary, head_only)

        def _file(self, path, content_type, boundary, head_only, *, media=False):
            try:
                # Re-resolve on each request so a changed symlink cannot expose another folder.
                resolved = path.resolve(strict=True)
                if not resolved.is_relative_to(boundary):
                    self.send_error(403, "Resource outside preview directory")
                    return
                with resolved.open("rb") as stream:
                    size = resolved.stat().st_size
                    range_header = self.headers.get("Range") if media else None
                    start, end = 0, size - 1
                    if range_header is not None:
                        try:
                            start, end = video_byte_range(range_header, size)
                        except ValueError:
                            self.send_response(416)
                            self.send_header("Content-Range", f"bytes */{size}")
                            self.send_header("Content-Length", "0")
                            self.end_headers()
                            return
                    remaining = end - start + 1
                    self.send_response(206 if range_header is not None else 200)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(remaining))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    if media:
                        self.send_header("Accept-Ranges", "bytes")
                        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                    if range_header is not None:
                        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                    self.end_headers()
                    if not head_only:
                        if range_header is None:
                            shutil.copyfileobj(stream, self.wfile, length=64 * 1024)
                        else:
                            stream.seek(start)
                            while remaining:
                                data = stream.read(min(remaining, 64 * 1024))
                                if not data:
                                    break
                                self.wfile.write(data)
                                remaining -= len(data)
            except FileNotFoundError:
                self.send_error(404, "Preview resource missing")
            except (BrokenPipeError, ConnectionResetError):
                pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Open an existing S1 export in a local browser viewer")
    parser.add_argument("--data-dir", type=Path, default=Path("outputs/s1-event-2"))
    parser.add_argument("--video-only", action="store_true", help="Start without a preexisting SportVU export")
    parser.add_argument("--port", type=int, default=8000)
    project = Path(__file__).resolve().parents[2]
    parser.add_argument("--video-tools", type=Path, default=project / ".tools" / "nbacv")
    parser.add_argument("--video-dir", type=Path, default=project / "outputs" / "video-jobs")
    parser.add_argument("--annotations", type=Path, default=project / "outputs" / "annotations" / "annotations-v1.json",
                        help="Local JSON file for confirmations and prediction answers (append-only)")
    parser.add_argument("--env-file", type=Path, default=Path(__file__).resolve().parents[2] / ".env",
                        help="Local LLM settings (GEMINI_API_KEY, GEMINI_MODEL, LLM_PROVIDER, OpenAI); never exposed by HTTP")
    args = parser.parse_args(argv)
    try:
        jobs = VideoJobs(args.video_dir, NbacvRunner(args.video_tools))
        with create_server(None if args.video_only else args.data_dir, args.port, env_file=args.env_file, video_jobs=jobs,
                           annotation_store=AnnotationStore(args.annotations)) as server:
            print(f"Local preview: http://127.0.0.1:{server.server_port}/", flush=True)
            print("Only viewer assets, this export and explicit LLM review routes are served. Press Ctrl+C to stop.", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Preview failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
