# -*- coding: utf-8 -*-
"""打印机管理器 - 内嵌 HTTP 服务：远程接收打印任务"""
from __future__ import annotations

import hmac
import logging
import os
import re
import socket
import threading
import time
import uuid
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request

from ..config import APP_NAME, APP_VERSION, CONFIG, SUPPORTED_EXTS
from . import backend, skill_doc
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

    # ------------------------------------------------------------ 鉴权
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
        return hmac.compare_digest(str(given).strip(), str(token))

    # ------------------------------------------------------------ 智能体鉴权
    @staticmethod
    def _agent_key() -> str:
        return str(CONFIG.get("agent_key", "") or "")

    def _agent_auth(self) -> bool:
        """X-Agent-Key / Authorization: Bearer / ?key= 三种都认"""
        key = self._agent_key()
        if not key:
            return False
        given = request.headers.get("X-Agent-Key", "") or ""
        if not given:
            auth = request.headers.get("Authorization", "") or ""
            if auth.lower().startswith("bearer "):
                given = auth[7:]
        if not given:
            given = request.args.get("key", "") or ""
        return hmac.compare_digest(str(given).strip(), key)

    # ------------------------------------------------------------ 地址
    def base_url(self, ip: str | None = None) -> str:
        """对外地址：配了公网地址就用它，否则用局域网地址"""
        public = str(CONFIG.get("public_url", "") or "").strip()
        if public and public.lower().startswith(("http://", "https://")):
            return public.rstrip("/") + "/"
        return self.url(ip)

    def _save_upload(self, f) -> tuple[Path, str, int]:
        """把上传流落到 inbox，返回 (路径, 文件名, 字节数)；出错抛 ValueError"""
        name = sanitize_name(f.filename)
        ext = Path(name).suffix.lower()
        if ext not in SUPPORTED_EXTS:
            raise ValueError(f"不支持的格式：{ext or '无扩展名'}")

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
            raise ValueError(f"保存失败: {exc}") from exc

        if total == 0:
            try:
                target.unlink(missing_ok=True)
            except Exception:
                pass
            raise ValueError("文件内容为空")
        return target, name, total

    def _pick_printer(self, requested: str) -> tuple[str, str]:
        """校验/补齐打印机，返回 (printer, 错误信息)"""
        available = [p["name"] for p in backend.list_printers()]
        requested = (requested or "").strip()
        if requested and requested not in available:
            return "", f"打印机不可用：{requested}"
        if not requested:
            requested = CONFIG.get("default_printer") or (available[0] if available else "")
        if not requested:
            return "", "这台电脑上还没有可用打印机"
        return requested, ""

    def _client_ip(self) -> str:
        return (
            request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or request.remote_addr
            or ""
        )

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

            try:
                target, name, total = self._save_upload(f)
            except ValueError as exc:
                self.stats["rejected"] += 1
                return jsonify(ok=False, error=str(exc)), 400

            printer, err = self._pick_printer(request.form.get("printer", ""))
            if err:
                return jsonify(ok=False, error=err), 400

            try:
                copies = max(1, min(99, int(request.form.get("copies", 1) or 1)))
            except Exception:
                copies = 1
            pages = (request.form.get("pages") or "").strip()[:60]
            ip = self._client_ip()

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

        # ------------------------------------------------ 智能体接口（AI 远程调用）
        @app.get("/api/agent/info")
        def agent_info():
            if not self._agent_auth():
                return jsonify(ok=False, error="密钥无效"), 401
            plist = backend.list_printers()
            return jsonify(
                ok=True,
                app=APP_NAME,
                version=APP_VERSION,
                base_url=self.base_url(),
                default_printer=CONFIG.get("default_printer") or backend.default_printer(),
                printers=[
                    {
                        "name": p.get("name", ""),
                        "status_text": p.get("status_text", ""),
                        "is_default": bool(p.get("is_default")),
                        "virtual": bool(p.get("virtual")),
                        "driver": p.get("driver", ""),
                    }
                    for p in plist
                ],
                formats=SUPPORTED_EXTS,
                max_upload_mb=MAX_UPLOAD // 1048576,
                callback_supported=True,
                long_poll_max=30,
            )

        @app.get("/api/agent/printers")
        def agent_printers():
            if not self._agent_auth():
                return jsonify(ok=False, error="密钥无效"), 401
            return jsonify(ok=True, printers=backend.list_printers(),
                           default=CONFIG.get("default_printer") or backend.default_printer())

        @app.post("/api/agent/print")
        def agent_print():
            if not self._agent_auth():
                self.stats["rejected"] += 1
                return jsonify(ok=False, error="密钥无效"), 401

            f = request.files.get("file") or request.files.get("upload")
            if f is None:
                return jsonify(ok=False, error="缺少 file 字段（请用 multipart/form-data）"), 400

            try:
                target, name, total = self._save_upload(f)
            except ValueError as exc:
                self.stats["rejected"] += 1
                return jsonify(ok=False, error=str(exc)), 400

            printer, err = self._pick_printer(request.form.get("printer", ""))
            if err:
                return jsonify(ok=False, error=err), 400

            try:
                copies = max(1, min(99, int(request.form.get("copies", 1) or 1)))
            except Exception:
                copies = 1
            pages = (request.form.get("pages") or "").strip()[:60]

            notify_url = (request.form.get("notify_url") or "").strip()[:500]
            if notify_url and not notify_url.lower().startswith(("http://", "https://")):
                return jsonify(ok=False, error="notify_url 必须是 http/https 地址"), 400

            ip = self._client_ip()
            try:
                job_id = self.engine.submit(
                    str(target),
                    printer=printer,
                    copies=copies,
                    pages=pages,
                    source="agent",
                    source_ip=ip,
                    file_name=name,
                    notify_url=notify_url,
                    agent_key=self._agent_key()[:8],
                )
            except Exception as exc:
                return jsonify(ok=False, error=f"提交任务失败: {exc}"), 500

            self.stats["received"] += 1
            self.stats["last_ip"] = ip
            self.stats["last_at"] = time.time()
            base = self.base_url()
            log.info("智能体任务 #%s 来自 %s: %s -> %s（回调：%s）",
                     job_id, ip, name, printer, notify_url or "无")

            return jsonify(
                ok=True,
                job_id=job_id,
                status="queued",
                file=name,
                printer=printer,
                size=total,
                status_url=f"{base}api/agent/job/{job_id}",
                wait_url=f"{base}api/agent/job/{job_id}?wait=25",
                notify=bool(notify_url),
            )

        @app.get("/api/agent/job/<int:job_id>")
        def agent_job(job_id: int):
            if not self._agent_auth():
                return jsonify(ok=False, error="密钥无效"), 401
            try:
                wait_s = max(0, min(30, int(request.args.get("wait", 0) or 0)))
            except Exception:
                wait_s = 0

            rec = self.engine.store.get(job_id)
            if not rec:
                return jsonify(ok=False, error="任务不存在"), 404

            deadline = time.time() + wait_s
            while wait_s and time.time() < deadline:
                if rec.get("status") in ("done", "failed", "cancelled"):
                    break
                time.sleep(0.4)
                rec = self.engine.store.get(job_id) or rec
            return jsonify(ok=True, job=rec)

        @app.get("/api/agent/jobs")
        def agent_jobs():
            if not self._agent_auth():
                return jsonify(ok=False, error="密钥无效"), 401
            try:
                limit = max(1, min(100, int(request.args.get("limit", 20))))
            except Exception:
                limit = 20
            return jsonify(ok=True, jobs=self.engine.store.list(limit=limit))

        # ------------------------------------------------ 技能包下载
        @app.get("/skill")
        @app.get("/skill/")
        @app.get("/skill/<path:name>")
        def skill_asset(name: str = "SKILL.md"):
            # install.md 里含真实密钥，需要鉴权；其余是模板，谁都能看
            if name == "install.md" and not self._agent_auth():
                return jsonify(ok=False, error="密钥无效"), 401
            got = skill_doc.get(name, self.base_url(), self._agent_key())
            if got is None:
                abort(404)
            data, mime = got
            resp = Response(data)
            resp.headers["Content-Type"] = mime
            if name.endswith(".zip"):
                resp.headers["Content-Disposition"] = 'attachment; filename="sxs-print-skill.zip"'
            return resp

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
