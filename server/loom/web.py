"""HTTP 外壳：把 loom.service 暴露成 /api/v1 接口。

只用标准库，零依赖；业务逻辑全在 service 层，以后换 FastAPI 只换这一层。
接口契约见 server/API.md。

    python -m loom.web
    # 打开 http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import base64
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .llm import LLMClient, LLMError
from .service import LoomService, ServiceError
from .store import Repo
from .tree import TreeError
from .vision import MIME

BASE = Path(__file__).resolve().parent
SERVER_DIR = BASE.parent
STATIC = BASE / "static"
UPLOADS = SERVER_DIR / "uploads"
VAR = SERVER_DIR / "var"
MAX_IMAGE_BYTES = 8 * 1024 * 1024
API_VERSION = "1"

# 仓库是整文件重写，多线程同时写会互相覆盖。本机单用户场景，一把大锁最省事也最稳。
# 换成数据库之后可以去掉。
WRITE_LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    server_version = "loom/0.4"
    service: LoomService

    # ---- 响应 ----

    def _send(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def _ok(self, data, status: int = 200) -> None:
        body = json.dumps({"ok": True, "data": data}, ensure_ascii=False).encode("utf-8")
        self._send(body, "application/json; charset=utf-8", status)

    def _err(self, code: str, message: str, status: int = 400) -> None:
        body = json.dumps(
            {"ok": False, "error": {"code": code, "message": message}}, ensure_ascii=False
        ).encode("utf-8")
        self._send(body, "application/json; charset=utf-8", status)

    def log_message(self, fmt: str, *args) -> None:
        return

    # ---- 公共 ----

    def _parts(self) -> tuple[list[str], dict]:
        parsed = urllib.parse.urlparse(self.path)
        parts = [p for p in parsed.path.split("/") if p]
        return parts, urllib.parse.parse_qs(parsed.query)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > MAX_IMAGE_BYTES * 2:
            raise ServiceError("payload_too_large", "请求太大，换一张小一点的图（8 MB 以内）", 413)
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ServiceError("bad_json", "请求体不是合法 JSON") from None

    def _dispatch(self, method: str) -> None:
        with WRITE_LOCK:
            self._dispatch_locked(method)

    def _dispatch_locked(self, method: str) -> None:
        parts, query = self._parts()
        try:
            if method == "GET":
                self._get(parts, query)
            elif method == "POST":
                self._post(parts)
            elif method == "PATCH":
                self._patch(parts)
            elif method == "DELETE":
                self._delete(parts)
            else:
                self._err("method_not_allowed", f"不支持 {method}", 405)
        except ServiceError as exc:
            self._err(exc.code, exc.message, exc.status)
        except LLMError as exc:
            self._err("llm_error", str(exc), 502)
        except TreeError as exc:
            self._err("tree_error", str(exc), 500)
        except ValueError as exc:
            self._err("bad_request", str(exc), 400)
        except Exception as exc:  # 别把栈打给浏览器
            self._err("internal_error", f"{type(exc).__name__}: {exc}", 500)

    # ---- 路由 ----

    def do_GET(self) -> None:  # noqa: N802
        parts, query = self._parts()
        if not parts or parts[0] == "index.html":
            index = STATIC / "index.html"
            if not index.exists():
                self._err("missing_ui", "找不到 loom/static/index.html", 500)
                return
            self._send(index.read_bytes(), "text/html; charset=utf-8")
            return
        if parts[0] == "uploads" and len(parts) == 2:
            name = Path(urllib.parse.unquote(parts[1])).name
            target = UPLOADS / name
            if not name or not target.exists():
                self._err("not_found", "图片不存在", 404)
                return
            self._send(target.read_bytes(), MIME.get(target.suffix.lower(), "application/octet-stream"))
            return
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")

    def do_PATCH(self) -> None:  # noqa: N802
        self._dispatch("PATCH")

    def do_DELETE(self) -> None:  # noqa: N802
        self._dispatch("DELETE")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send(b"", "text/plain; charset=utf-8", 204)

    def _api(self, parts: list[str]) -> list[str] | None:
        if len(parts) >= 2 and parts[0] == "api" and parts[1] == f"v{API_VERSION}":
            return parts[2:]
        return None

    def _get(self, parts: list[str], query: dict) -> None:
        route = self._api(parts)
        if route is None:
            self._err("not_found", "没有这个地址", 404)
            return
        if route == ["health"]:
            self._ok({"status": "ok", "version": API_VERSION, "model": self.service.client.config.model})
        elif route == ["tree"]:
            self._ok(self.service.tree_view())
        elif route == ["inbox"]:
            self._ok(self.service.tree_view()["inbox"])
        elif route == ["revisions"]:
            self._ok(self.service.revisions(query.get("item_id", [""])[0]))
        else:
            self._err("not_found", "没有这个地址", 404)

    def _post(self, parts: list[str]) -> None:
        route = self._api(parts)
        if route is None:
            self._err("not_found", "没有这个地址", 404)
            return

        if route == ["items"]:
            payload = self._body()
            image_bytes = self._decode_image(payload)
            self._ok(
                self.service.add_content(
                    text=str(payload.get("text") or ""),
                    image_bytes=image_bytes,
                    filename=str(payload.get("filename") or "photo.png"),
                ),
                201,
            )
        elif len(route) == 3 and route[0] == "inbox" and route[2] == "confirm":
            payload = self._body()
            self._ok(self.service.confirm_inbox(route[1], self._sections(payload)))
        elif route == ["reset"]:
            self._ok(self.service.reset())
        else:
            self._err("not_found", "没有这个地址", 404)

    def _patch(self, parts: list[str]) -> None:
        route = self._api(parts)
        if route is None:
            self._err("not_found", "没有这个地址", 404)
            return
        if len(route) == 2 and route[0] == "items":
            payload = self._body()
            self._ok(
                self.service.relink_item(
                    route[1],
                    self._sections(payload),
                    payload.get("time_to_decide_ms"),
                )
            )
        elif len(route) == 2 and route[0] == "nodes":
            payload = self._body()
            self._ok(self.service.rename_node(route[1], str(payload.get("title") or "")))
        else:
            self._err("not_found", "没有这个地址", 404)

    def _delete(self, parts: list[str]) -> None:
        route = self._api(parts)
        if route is None:
            self._err("not_found", "没有这个地址", 404)
            return
        if len(route) == 2 and route[0] == "items":
            self._ok(self.service.delete_item(route[1]))
        elif len(route) == 2 and route[0] == "nodes":
            self._ok(self.service.delete_node(route[1]))
        else:
            self._err("not_found", "没有这个地址", 404)

    # ---- 工具 ----

    def _sections(self, payload: dict) -> list[str]:
        raw = payload.get("section_ids")
        if not isinstance(raw, list) or not raw:
            raise ServiceError("missing_section_ids", "需要 section_ids，且至少一个", 422)
        return [str(x) for x in raw]

    def _decode_image(self, payload: dict) -> bytes:
        raw = str(payload.get("data") or "").strip()
        if not raw:
            return b""
        if "," in raw[:100]:  # 兼容 data:image/png;base64,xxx
            raw = raw.split(",", 1)[1]
        try:
            blob = base64.b64decode(raw + "=" * (-len(raw) % 4))
        except (ValueError, TypeError):
            raise ServiceError("bad_base64", "图片不是合法的 base64") from None
        if len(blob) > MAX_IMAGE_BYTES:
            raise ServiceError("payload_too_large", "图片太大，换一张（8 MB 以内）", 413)
        return blob


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m loom.web", description="LOOM 结构服务（本机）")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--repo", default=str(VAR / "repo.json"), help="仓库快照路径")
    parser.add_argument("--uploads", default=str(UPLOADS), help="图片存放目录")
    args = parser.parse_args(argv)

    repo = Repo(args.repo)
    Handler.service = LoomService(repo, Path(args.uploads), client=LLMClient())

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    tree = repo.tree()
    print(f"LOOM 服务已起：http://{args.host}:{args.port}   （接口文档见 server/API.md）")
    print(f"当前仓库：{len(tree.chapters())} 章 / {len(tree.nodes)} 个节点 / {repo.count()} 条内容")
    print("Ctrl+C 停止")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
