"""Loopback-only viewer for an existing export; never serve the project root."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import shutil
import sys
from urllib.parse import urlsplit

from basketball_tactics.llm import ReviewError, ReviewService
from basketball_tactics.providers import Settings, call, list_models
from basketball_tactics.web_import import ImportManager, ImportErrorHTTP, MAX_UPLOAD
from basketball_tactics.video_evidence import VideoReviewService
from basketball_tactics.shorts_source import IMPORTED_CLIP_PATTERN


def create_server(data_dir: Path | str | None, port: int = 8000, *, env_file=None,
                  review_service=None, import_manager=None, video_review_service=None) -> ThreadingHTTPServer:
    if data_dir is None:
        if import_manager is None:
            raise ValueError("data-dir required without web import")
        root = import_manager.root
        manifest_path = None
        manifest = {"schema_version":"0.2.0","dataset":{"source_kind":"video_tracking",
                    "name":"Local imported video"},"clips":[]}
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
              "/workstation.mjs": (assets / "workstation.mjs", "text/javascript; charset=utf-8"),
              "/video-import.mjs": (assets / "video-import.mjs", "text/javascript; charset=utf-8"),
              "/video-analysis.mjs": (assets / "video-analysis.mjs", "text/javascript; charset=utf-8"),
              "/video-tactical-local.mjs": (assets / "video-tactical-local.mjs", "text/javascript; charset=utf-8"),
              "/video-repair.mjs": (assets / "video-repair.mjs", "text/javascript; charset=utf-8"),
              "/video-full-roster.mjs": (assets / "video-full-roster.mjs", "text/javascript; charset=utf-8")}
    if manifest_path is not None:
        routes["/data/manifest.json"] = manifest_path, "application/json; charset=utf-8"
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
                                             ("named_review_path", "named-reviews", entry.get("named_packet_path"))):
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
    if import_manager is not None:
        if any(e["clip_id"] in ids for e in import_manager.catalog()):
            raise ValueError("Imported clip collides with base export")
        import_manager.reserved.update(ids)
    settings=Settings()
    service = review_service or ReviewService(root, manifest, config_loader=settings.get, transport=call)

    video_service = video_review_service or (
        VideoReviewService(import_manager.evidence_documents, config_loader=settings.get, transport=call,
                           hypothesis_loader=import_manager.tactical_hypothesis_document)
        if import_manager is not None else None)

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

        def _length(self, maximum):
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or self.headers.get("Transfer-Encoding") is not None:
                raise ImportErrorHTTP(400, "Invalid request framing")
            try:
                size = int(lengths[0])
            except ValueError:
                raise ImportErrorHTTP(400, "Invalid request length") from None
            if not 0 < size <= maximum:
                raise ImportErrorHTTP(413, "Request exceeds size limit")
            return size

        def _import_post(self, route):
            if import_manager is None:
                self._json(404, {"error":{"message":"Web import disabled"}})
                return
            if not self._same_origin():
                self._json(403, {"error":{"message":"Same-origin import request required"}})
                return
            try:
                content_type = self.headers.get("Content-Type","").split(";")[0].strip().lower()
                self.connection.settimeout(30)
                if route == "/api/import/jobs":
                    if content_type != "application/json":
                        raise ImportErrorHTTP(415,"JSON request required")
                    length = self._length(4096)
                    body = json.loads(self.rfile.read(length))
                    if not isinstance(body,dict) or set(body) not in ({"url","permission"},{"url","permission","start_ms","end_ms"}):
                        raise ImportErrorHTTP(400,"Expected URL, explicit permission and optional range")
                    if "start_ms" in body:
                        if type(body["start_ms"]) is not int or type(body["end_ms"]) is not int:
                            raise ImportErrorHTTP(400,"Integer range in milliseconds required")
                        jid = import_manager.submit(body["url"],body["permission"],start_ms=body["start_ms"],end_ms=body["end_ms"])
                    else:
                        jid = import_manager.submit(body["url"],body["permission"])
                elif route == "/api/import/local":
                    if content_type not in ("video/mp4","application/octet-stream"):
                        raise ImportErrorHTTP(415,"MP4 upload required")
                    length = self._length(MAX_UPLOAD)
                    url = self.headers.get("X-Shorts-URL","")
                    permission = self.headers.get("X-Import-Permission") == "true"
                    start,end = self.headers.get("X-Range-Start-Ms"),self.headers.get("X-Range-End-Ms")
                    if start is not None or end is not None:
                        if not all(isinstance(x,str) and re.fullmatch(r"[0-9]{1,7}",x) for x in (start,end)):
                            raise ImportErrorHTTP(400,"Integer range headers required")
                        jid = import_manager.submit(None,permission,stream=self.rfile,size=length,start_ms=int(start),end_ms=int(end))
                    else:
                        jid = import_manager.submit(url,permission,stream=self.rfile,size=length)
                else:
                    raise ImportErrorHTTP(404,"Unknown import route")
                self._json(202,{"job_id":jid})
            except ImportErrorHTTP as exc:
                self._json(exc.status,{"error":{"message":str(exc)}})
            except (ValueError,TypeError,OSError):
                self._json(400,{"error":{"message":"Invalid or incomplete import request"}})

        def _json_bytes(self, raw, head_only=False, filename=None):
            self.send_response(200)
            self.send_header("Content-Type","application/json; charset=utf-8")
            self.send_header("Content-Length",str(len(raw)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            if filename:
                self.send_header("Content-Disposition",f'attachment; filename="{filename}"')
            self.end_headers()
            if not head_only:
                try:
                    self.wfile.write(raw)
                except (BrokenPipeError,ConnectionResetError):
                    pass

        def _video_review_post(self):
            if video_service is None:
                self._json(404,{"error":{"message":"Video analysis disabled"}})
                return
            if not self._same_origin():
                self._json(403,{"error":{"message":"Same-origin review request required"}})
                return
            try:
                if self.headers.get("Content-Type","").split(";")[0].strip().lower() != "application/json":
                    raise ImportErrorHTTP(415,"JSON request required")
                self.connection.settimeout(10)
                body=json.loads(self.rfile.read(self._length(2048)))
                if (not isinstance(body,dict) or set(body) not in ({"clip_id","input_evidence_sha256","consent"},{"clip_id","input_evidence_sha256","consent","revision"})
                    or not isinstance(body["clip_id"],str) or not re.fullmatch(IMPORTED_CLIP_PATTERN,body["clip_id"])
                    or not isinstance(body["input_evidence_sha256"],str)
                    or not re.fullmatch(r"[a-f0-9]{64}",body["input_evidence_sha256"])
                    or body["consent"] is not True):
                    raise ImportErrorHTTP(400,"Clip ID, evidence SHA and explicit consent required")
                self._json(200,video_service.analyze(body["clip_id"],body["input_evidence_sha256"],body["consent"],body["revision"]) if "revision" in body else video_service.analyze(body["clip_id"],body["input_evidence_sha256"],body["consent"]))
            except ImportErrorHTTP as e:
                self._json(e.status,{"error":{"message":str(e)}})
            except ReviewError as e:
                self._json(e.status,{"error":{"code":e.code,"message":str(e)}})
            except (OSError,ValueError,TypeError,KeyError):
                self._json(400,{"error":{"message":"Invalid or incomplete review request"}})
            except Exception:
                self._json(500,{"error":{"message":"Video review failed; no unverified result was published"}})

        def do_POST(self):
            if not self._host_allowed():
                self._json(403, {"error": {"code": "host_rejected", "message": "Loopback host required"}})
                return
            route = urlsplit(self.path).path
            if route in ("/api/llm/config", "/api/llm/models"):
                if not self._same_origin():
                    self._json(403,{"error":{"message":"Same-origin settings required"}})
                    return
                try:
                    if self.headers.get("Content-Type","").split(";")[0].strip().lower()!="application/json":
                        raise ImportErrorHTTP(415,"JSON required")
                    self.connection.settimeout(10)
                    body=json.loads(self.rfile.read(self._length(4096)))
                    self._json(200,list_models(body) if route == "/api/llm/models" else settings.set(body))
                except (ImportErrorHTTP,ReviewError) as e:
                    self._json(e.status,{"error":{"message":str(e)}})
                except (ValueError,TypeError,OSError):
                    self._json(400,{"error":{"message":"Invalid settings"}})
                return
            if route == "/api/video-analysis/ask":
                if video_service is None or not self._same_origin():
                    self._json(403,{"error":{"message":"Same-origin video Q&A required"}})
                    return
                try:
                    if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
                        raise ImportErrorHTTP(415,"JSON required")
                    self.connection.settimeout(10)
                    body=json.loads(self.rfile.read(self._length(180000)))
                    self._json(200,video_service.ask(body))
                except (ImportErrorHTTP,ReviewError) as e:
                    self._json(e.status,{"error":{"message":str(e)}})
                except (ValueError,TypeError,OSError,KeyError):
                    self._json(400,{"error":{"message":"Invalid Q&A request"}})
                except Exception:
                    self._json(500,{"error":{"message":"Q&A failed; no automatic retry"}})
                return
            if route == "/api/video-analysis/review":
                self._video_review_post()
                return
            if route.startswith("/api/import/"):
                self._import_post(route)
                return
            if route != "/api/llm/analyze":
                self._json(404, {"error": {"code": "not_found", "message": "Unknown API route"}})
                return
            if (self.headers.get("Origin") not in (None, f"http://{self.headers.get('Host')}") or
                    self.headers.get("Sec-Fetch-Site") == "cross-site" or
                    self.headers.get("X-Requested-With") != "basketball-tactics"):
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
                if not 0 < length <= 1024:
                    self._json(413, {"error": {"code": "request_too_large", "message": "Request must contain only a clip ID and consent"}})
                    return
                self.connection.settimeout(10)
                body = json.loads(self.rfile.read(length))
                if (not isinstance(body, dict) or set(body) not in ({"clip_id", "consent"},{"clip_id","consent","revision"}) or body.get("consent") is not True or not isinstance(body["clip_id"], str)
                        or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", body["clip_id"])):
                    raise ValueError("Invalid clip ID request")
            except (ValueError, UnicodeError, TimeoutError, OSError):
                self._json(400, {"error": {"code": "invalid_request", "message": "Only a valid clip_id and consent=true are accepted"}})
                return
            try:
                self._json(200, service.analyze(body["clip_id"],body["revision"]) if "revision" in body else service.analyze(body["clip_id"]))
            except ReviewError as exc:
                self._json(exc.status, {"error": {"code": exc.code, "message": str(exc)}})
            except Exception:
                self._json(500, {"error": {"code": "internal_error", "message": "本機分析服務發生錯誤；沒有顯示未驗證結果。"}})

        def _respond(self, head_only):
            if not self._host_allowed():
                self.send_error(403, "Loopback host required")
                return
            route = urlsplit(self.path).path
            if route.startswith("/api/video-e6/"):
                matched=re.fullmatch(r"/api/video-e6/("+IMPORTED_CLIP_PATTERN+r")",route)
                if not matched or import_manager is None or not self._same_origin():
                    self._json(404,{"error":{"message":"E6 unavailable"}},head_only)
                    return
                try:
                    self._json(200,import_manager.e6_document(matched[1]),head_only)
                except Exception:
                    self._json(409,{"error":{"message":"E6 重建不可用；保留既有回放。"}},head_only)
                return
            if route.startswith(("/api/video-full-roster/", "/api/video-ball-proxy/", "/api/video-ball-3d/")):
                three=route.startswith("/api/video-ball-3d/")
                proxy=three or route.startswith("/api/video-ball-proxy/")
                matched=re.fullmatch(r"/api/(?:video-full-roster|video-ball-proxy|video-ball-3d)/("+IMPORTED_CLIP_PATTERN+r")",route)
                if not matched or import_manager is None:
                    self._json(404,{"error":{"message":"Full roster unavailable"}},head_only)
                    return
                if not self._same_origin():
                    self._json(403,{"error":{"message":"Same-origin request required"}},head_only)
                    return
                try:
                    self._json_bytes(import_manager.full_roster_document(matched[1],ball_proxy=proxy,ball_3d=three),head_only)
                except ImportErrorHTTP as e:
                    self._json(e.status,{"error":{"message":str(e)}},head_only)
                return
            if route.startswith("/api/video-repair/"):
                matched=re.fullmatch(r"/api/video-repair/("+IMPORTED_CLIP_PATTERN+r")",route)
                if not matched or import_manager is None:
                    self._json(404,{"error":{"message":"Video repair unavailable"}},head_only)
                    return
                if not self._same_origin():
                    self._json(403,{"error":{"message":"Same-origin repair request required"}},head_only)
                    return
                try:
                    self._json_bytes(import_manager.repair_document(matched[1]),head_only)
                except ImportErrorHTTP as e:
                    self._json(e.status,{"error":{"message":str(e)}},head_only)
                return
            if route.startswith("/api/video-analysis/"):
                matched=re.fullmatch(r"/api/video-analysis/evidence/("+IMPORTED_CLIP_PATTERN+r")",route)
                if not matched or video_service is None:
                    self._json(404,{"error":{"message":"Video evidence unavailable"}},head_only)
                    return
                try:
                    packet,digest=video_service.packet(matched[1])
                    self._json(200,{"packet":packet,"input_evidence_sha256":digest,"llm":video_service.status()},head_only)
                except ReviewError as e:
                    self._json(e.status,{"error":{"code":e.code,"message":str(e)}},head_only)
                except Exception:
                    self._json(500,{"error":{"message":"Unable to verify local video evidence"}},head_only)
                return
            if route == "/api/import/jobs":
                self._json(200,import_manager.status() if import_manager else {"enabled":False},head_only)
                return
            if route.startswith("/api/import/"):
                match = re.fullmatch(r"/api/import/jobs/([a-f0-9]{32})/(tracking\.json|quality\.json|ball-pixels\.json)",route)
                if not match or import_manager is None:
                    self._json(404,{"error":{"message":"Unknown import resource"}},head_only)
                    return
                try:
                    self._json_bytes(import_manager.download(*match.groups()),head_only,match[2])
                except ImportErrorHTTP as exc:
                    self._json(exc.status,{"error":{"message":str(exc)}},head_only)
                except (OSError,ValueError,KeyError,TypeError):
                    self._json(409,{"error":{"message":"Result verification failed"}},head_only)
                return
            if import_manager is not None and route == "/data/manifest.json":
                self._json(200,{**manifest,"web_import_enabled":True,
                               "clips":manifest["clips"]+import_manager.catalog()},head_only)
                return
            if import_manager is not None and route.startswith("/data/clips/") and route not in routes:
                try:
                    raw = import_manager.clip_bytes(route.removeprefix("/data/"))
                    if raw is not None:
                        self._json_bytes(raw,head_only)
                        return
                except (OSError,ValueError,KeyError,TypeError):
                    self._json(409,{"error":{"message":"Result verification failed"}},head_only)
                    return
            if route.startswith("/api/llm/"):
                try:
                    if route == "/api/llm/config":
                        from basketball_tactics.providers import public_status
                        self._json(200,public_status(settings.get()),head_only)
                    elif route == "/api/llm/status":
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
            if route not in routes:
                self.send_error(404, "Preview resource not found")
                return
            path, content_type = routes[route]
            try:
                # Re-resolve on each request so a changed symlink cannot expose another folder.
                resolved = path.resolve(strict=True)
                boundary = root if route.startswith("/data/") else assets.resolve()
                if not resolved.is_relative_to(boundary):
                    self.send_error(403, "Resource outside preview directory")
                    return
                with resolved.open("rb") as stream:
                    self.send_response(200)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(resolved.stat().st_size))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    if not head_only:
                        shutil.copyfileobj(stream, self.wfile, length=64 * 1024)
            except FileNotFoundError:
                self.send_error(404, "Preview resource missing")
            except (BrokenPipeError, ConnectionResetError):
                pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Open an existing S1 export in a local browser viewer")
    parser.add_argument("--data-dir", type=Path, help="Existing SportVU/viewer export; optional with web import")
    parser.add_argument("--import-dir", type=Path, help="Enable local web imports in this dedicated storage directory")
    parser.add_argument("--legacy-root", type=Path, help="Existing nbacv project with its separate Windows venv")
    parser.add_argument("--seed-import", type=Path, action="append", default=[],
                        help="Copy a previously verified I5B result into the persistent local library")
    parser.add_argument("--max-duration-s", type=int, default=30)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--env-file", type=Path, default=Path(__file__).resolve().parents[2] / ".env",
                        help="Legacy compatibility option; interactive provider settings are memory-only")
    args = parser.parse_args(argv)
    try:
        manager = None
        base = args.data_dir
        if args.import_dir is not None:
            if args.legacy_root is None:
                raise ValueError("--legacy-root required with --import-dir")
            reserved = [] if base is None else [e["clip_id"] for e in json.loads((base/"manifest.json").read_text(encoding="utf-8"))["clips"]]
            if base is not None and (args.import_dir.resolve().is_relative_to(base.resolve())
                                     or base.resolve().is_relative_to(args.import_dir.resolve())):
                raise ValueError("import storage and base export must be separate")
            manager = ImportManager(args.import_dir,args.legacy_root,max_duration_s=args.max_duration_s,reserved_ids=reserved)
            for seed in args.seed_import:
                manager.seed(seed)
        else:
            if args.seed_import or args.legacy_root:
                raise ValueError("--seed-import/--legacy-root require --import-dir")
            base = base or Path("outputs/s1-event-2")
        with create_server(base, args.port, env_file=args.env_file, import_manager=manager) as server:
            print(f"Local preview: http://127.0.0.1:{server.server_port}/", flush=True)
            print("Only allowlisted local viewer, import and LLM routes are served. Press Ctrl+C to stop.", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"Preview failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
