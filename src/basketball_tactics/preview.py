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


def create_server(data_dir: Path | str, port: int = 8000, *, env_file=None, review_service=None) -> ThreadingHTTPServer:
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
              "/data/manifest.json": (manifest_path, "application/json; charset=utf-8")}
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
    service = review_service or ReviewService(root, manifest, env_file=env_file or assets.parent / ".env")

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

        def do_POST(self):
            if not self._host_allowed():
                self._json(403, {"error": {"code": "host_rejected", "message": "Loopback host required"}})
                return
            if urlsplit(self.path).path != "/api/llm/analyze":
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
                    self._json(413, {"error": {"code": "request_too_large", "message": "Request must contain only a clip ID"}})
                    return
                self.connection.settimeout(10)
                body = json.loads(self.rfile.read(length))
                if (not isinstance(body, dict) or set(body) != {"clip_id"} or not isinstance(body["clip_id"], str)
                        or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", body["clip_id"])):
                    raise ValueError("Invalid clip ID request")
            except (ValueError, UnicodeError, TimeoutError, OSError):
                self._json(400, {"error": {"code": "invalid_request", "message": "Only a valid clip_id is accepted"}})
                return
            try:
                self._json(200, service.analyze(body["clip_id"]))
            except ReviewError as exc:
                self._json(exc.status, {"error": {"code": exc.code, "message": str(exc)}})
            except Exception:
                self._json(500, {"error": {"code": "internal_error", "message": "本機分析服務發生錯誤；沒有顯示未驗證結果。"}})

        def _respond(self, head_only):
            if not self._host_allowed():
                self.send_error(403, "Loopback host required")
                return
            route = urlsplit(self.path).path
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
    parser.add_argument("--data-dir", type=Path, default=Path("outputs/s1-event-2"))
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--env-file", type=Path, default=Path(__file__).resolve().parents[2] / ".env",
                        help="Local OpenAI key/model settings; never exposed by HTTP")
    args = parser.parse_args(argv)
    try:
        with create_server(args.data_dir, args.port, env_file=args.env_file) as server:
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
