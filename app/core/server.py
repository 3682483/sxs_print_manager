# -*- coding: utf-8 -*-
"""打印机管理器 - 内嵌 HTTP 服务：远程接收打印任务"""
from __future__ import annotations

import logging
import os
import re
import socket
import threading
import time
import uuid
from pathlib import Path

from flask import Flask, jsonify, request

from ..config import APP_NAME, APP_VERSION, CONFIG, SUPPORTED_EXTS
from . import backend
from .web_page import UPLOAD_HTML

log = logging.getLogger(__name__)

MAX_UPLOAD = 200 * 1024 * 1024  # 200MB
CHUNK = 1024 * 256
_BAD_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]')


def sanitize_name(name: str) -> str:
    name = os.path.basename(name or "").strip()
    name = _BAD_CHARS.sub("_", name)
    name = name.strip(". ")
    if not name:
        name = f"upload_{uuid.uuid4().hex[:8]}"
    if len(name) > 120:
        stem, ext = os.path.splitext(name)
        name = stem[:100] + ext[:16]
    return name


def local_ips() -> list[str]:
    ips: list[str] = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.4)
        s.connect(("8.8.8.8", 80))
        ips.append(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    return [ip for ip in ips if not ip.startswith("127.") and not ip.startswith("169.254.")]


class RemoteServer:
    def __init__(self, engine) -> None:
        self.engine = engine
        self._server = None
        self._thread: threading.Thread | None = None
        self.port = int(CONFIG.get("port", 8899))
        self.stats = {"received": 0, "rejected": 0, "last_ip": "", "last_at": 0.0}
        self.app = self._build_app()

    # ------------------------------------------------------------ app
    def _auth_ok(self) -> bool:
        token = CONFIG.get("token", "")
        if not token:
            return True
        given = (
            request.headers.get("X-Token")
            or request.headers.get("X-Auth-Token")
            or request.form.get("token", "")
            or request.args.get("token", "")
            or request.args.get("t", "")
        )
        return given.strip() == token

    def _build_app(self) -> Flask:
        app = Flask(__name__)
        app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD
        app.logger.setLevel(logging.ERROR)
        logging.getLogger("werkzeug").setLevel(logging.ERROR)

        @app.after_request
        def _no_cache(resp):
            resp.headers["Cache-Control"] = "no-store"
            return resp

        @app.get("/")
        def index():
            return UPLOAD_HTML, 200, {"Content-Type": "text/html; charset=utf-8"}

        @app.get("/health")
        def health():
            return jsonify(ok=True, app=APP_NAME, version=APP_VERSION, time=time.time())

        @app.get("/api/info")
        def info():
            return jsonify(
                ok=True,
                app=APP_NAME,
                version=APP_VERSION,
                formats=SUPPORTED_EXTS,
                default_printer=CONFIG.get("default_printer", ""),
                auth_required=bool(CONFIG.get("token")),
            )

        @app.get("/api/printers")
        def api_printers():
            if not self._auth_ok():
                return jsonify(ok=False, error="口令无效"), 401
            return jsonify(
                ok=True,
                printers=backend.list_printers(),
                default=CONFIG.get("default_printer") or "",
            )

        @app.get("/api/jobs")
        def api_jobs():
            if not self._auth_ok():
                return jsonify(ok=False, error="口令无效"), 401
            limit = min(200, max(1, int(request.args.get("limit", 30))))
            return jsonify(ok=True, jobs=self.engine.store.list(limit=limit))

        @app.get("/api/job/<int:job_id>")
        def api_job(job_id: int):
            if not self._auth_ok():
                return jsonify(ok=False, error="口令无效"), 401
            rec = self.engine.store.get(job_id)
            if not rec:
                return jsonify(ok=False, error="任务不存在"), 404
            return jsonify(ok=True, job=rec)

        @app.post("/api/print")
        @app.post("/api/upload")
        def api_print():
            if not self._auth_ok():
                self.stats["rejected"] += 1
                return jsonify(ok=False, error="口令无效，请核对访问口令"), 401

            f = request.files.get("file") or request.files.get("upload")
            if f is None:
                raw = request.get_data()
                if not raw:
                    return jsonify(ok=False, error="没有收到文件"), 400
                return jsonify(ok=False, error="请使用 multipart/form-data 上传"), 400

            name = sanitize_name(f.filename)
            ext = Path(name).suffix.lower()
            if ext not in SUPPORTED_EXTS:
                self.stats["rejected"] += 1
                return jsonify(ok=False, error=f"不支持的格式：{ext or '无扩展名'}"), 400

            printer = (request.form.get("printer") or "").strip()
            available = [p["name"] for p in backend.list_printers()]
            if printer and printer not in available:
                return jsonify(ok=False, error=f"打印机不可用：{printer}"), 400
            if not printer:
                printer = CONFIG.get("default_printer") or (available[0] if available else "")

            try:
                copies = max(1, min(99, int(request.form.get("copies", 1) or 1)))
            except Exception:
                copies = 1
            pages = (request.form.get("pages") or "").strip()[:60]

            day = time.strftime("%Y%m%d")
            inbox = CONFIG.inbox_dir / day
            inbox.mkdir(parents=True, exist_ok=True)
            target = inbox / f"{time.strftime('%H%M%S')}_{uuid.uuid4().hex[:6]}_{name}"

            total = 0
            try:
                with open(target, "wb") as out:
                    while True:
                        chunk = f.read(CHUNK)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > MAX_UPLOAD:
                            raise ValueError("文件超过 200MB 限制")
                        out.write(chunk)
            except Exception as exc:
                try:
                    target.unlink(missing_ok=True)
                except Exception:
                    pass
                return jsonify(ok=False, error=f"保存失败: {exc}"), 400

            if total == 0:
                try:
                    target.unlink(missing_ok=True)
                except Exception:
                    pass
                return jsonify(ok=False, error="文件内容为空"), 400

            ip = request.headers.get("X-Forwarded-For", "").split(",")[0].strip() \
                or request.remote_addr or ""
            try:
                job_id = self.engine.submit(
                    str(target),
                    printer=printer,
                    copies=copies,
                    pages=pages,
                    source="remote",
                    source_ip=ip,
                    file_name=name,
                )
            except Exception as exc:
                return jsonify(ok=False, error=f"提交任务失败: {exc}"), 500

            self.stats["received"] += 1
            self.stats["last_ip"] = ip
            self.stats["last_at"] = time.time()
            log.info("远程任务 #%s 来自 %s: %s -> %s (%s份)", job_id, ip, name, printer, copies)
            return jsonify(ok=True, job_id=job_id, file=name, printer=printer, size=total)

        @app.errorhandler(413)
        def too_large(_e):
            return jsonify(ok=False, error="文件超过 200MB 限制"), 413

        @app.errorhandler(404)
        def not_found(_e):
            return jsonify(ok=False, error="接口不存在"), 404

        @app.errorhandler(500)
        def server_error(_e):
            return jsonify(ok=False, error="服务器内部错误"), 500

        return app

    # ------------------------------------------------------------ 生命周期
    @property
    def running(self) -> bool:
        return self._server is not None

    def start(self, port: int | None = None) -> tuple[bool, str]:
        if self.running:
            return True, self.url()
        from werkzeug.serving import make_server

        want = int(port or self.port or CONFIG.get("port", 8899))
        last_err = ""
        for candidate in [want] + [p for p in range(want + 1, want + 20)]:
            try:
                srv = make_server("0.0.0.0", candidate, self.app, threaded=True)
            except OSError as exc:
                last_err = str(exc)
                continue
            self._server = srv
            self.port = candidate
            CONFIG.set("port", candidate)
            self._thread = threading.Thread(
                target=self._serve, name="remote-server", daemon=True
            )
            self._thread.start()
            log.info("远程服务已启动: http://0.0.0.0:%s", candidate)
            return True, self.url()
        return False, last_err or "端口被占用"

    def _serve(self) -> None:
        try:
            self._server.serve_forever()  # type: ignore[union-attr]
        except Exception as exc:
            log.error("远程服务异常退出: %s", exc)
        finally:
            self._server = None

    def stop(self) -> None:
        srv, self._server = self._server, None
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
        log.info("远程服务已停止")

    # ------------------------------------------------------------ 地址
    def url(self, ip: str | None = None) -> str:
        host = ip or (local_ips() or ["127.0.0.1"])[0]
        return f"http://{host}:{self.port}/"

    def url_with_token(self, ip: str | None = None) -> str:
        return f"{self.url(ip)}?t={CONFIG.get('token', '')}"
