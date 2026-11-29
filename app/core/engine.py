# -*- coding: utf-8 -*-
"""打印机管理器 - 打印任务引擎：排队 -> 转换 -> 打印"""
from __future__ import annotations

import logging
import os
import queue
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from ..config import CONFIG
from . import backend, convert
from .errors import PrintCancelled, PrintError
from .store import TaskStore

log = logging.getLogger(__name__)

STATUS_TEXT = {
    "queued": "排队中",
    "converting": "转换中",
    "printing": "打印中",
    "done": "已完成",
    "failed": "失败",
    "cancelled": "已取消",
}


class PrintEngine(QObject):
    jobAdded = Signal(int)
    jobUpdated = Signal(int)
    logMessage = Signal(str, str)      # level, text
    busyChanged = Signal(bool)
    serverJob = Signal(int)            # 远程任务到达

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.store = TaskStore()
        self._queue: queue.Queue[int | None] = queue.Queue()
        self._cancel: dict[int, threading.Event] = {}
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._current: int | None = None
        self._pending = 0
        if self.store.reset_unfinished():
            log.info("已重置上次中断的任务")

    # ------------------------------------------------------------ 生命周期
    def start(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        self._stop.clear()
        self._worker = threading.Thread(target=self._loop, name="print-worker", daemon=True)
        self._worker.start()

    def shutdown(self) -> None:
        self._stop.set()
        self._queue.put(None)
        for ev in list(self._cancel.values()):
            ev.set()
        if self._worker:
            self._worker.join(timeout=3)

    # ------------------------------------------------------------ 提交
    def submit(
        self,
        path: str,
        printer: str = "",
        copies: int = 1,
        pages: str = "",
        source: str = "local",
        source_ip: str = "",
        file_name: str = "",
        notify_url: str = "",
        agent_key: str = "",
    ) -> int:
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(str(p))
        ext = p.suffix.lower()
        if ext not in convert.SUPPORTED_EXTS:
            raise ValueError(f"不支持的文件格式：{ext or '无扩展名'}")

        target = printer or CONFIG.get("default_printer") or ""
        ip = source_ip or ""
        job_id = self.store.add(
            file_name=file_name or p.name,
            src_path=str(p),
            ext=ext,
            size=p.stat().st_size,
            source=source,
            source_ip=ip,
            printer=target,
            copies=max(1, int(copies or 1)),
            pages=pages or "",
            status="queued",
            progress=0,
            message="等待打印",
            notify_url=(notify_url or "")[:500],
            agent_key=(agent_key or "")[:80],
        )
        log.info("新任务 #%s %s -> %s (%s份)", job_id, p.name, target or "默认打印机", copies)
        self.jobAdded.emit(job_id)
        if source != "local":
            self.serverJob.emit(job_id)
        self._enqueue(job_id)
        return job_id

    def _enqueue(self, job_id: int) -> None:
        with self._lock:
            self._pending += 1
        self._cancel[job_id] = threading.Event()
        self._queue.put(job_id)
        self.busyChanged.emit(True)

    # ------------------------------------------------------------ 控制
    def cancel(self, job_id: int) -> None:
        ev = self._cancel.get(job_id)
        rec = self.store.get(job_id)
        if not rec:
            return
        if ev:
            ev.set()
        if rec["status"] == "queued":
            self.store.update(job_id, status="cancelled", message="已取消", finished_at=time.time())
            self.jobUpdated.emit(job_id)
            self._fire_callback(job_id)
        elif rec["status"] in ("converting", "printing"):
            self.store.update(job_id, message="正在取消…")
            self.jobUpdated.emit(job_id)

    def retry(self, job_id: int) -> None:
        rec = self.store.get(job_id)
        if not rec:
            return
        if rec["status"] in ("queued", "converting", "printing"):
            return
        self.store.update(
            job_id, status="queued", progress=0, message="重新排队",
            started_at=0, finished_at=0,
        )
        self.jobUpdated.emit(job_id)
        self._enqueue(job_id)

    def remove(self, job_id: int) -> None:
        self.cancel(job_id)
        self.store.delete(job_id)
        self.jobUpdated.emit(job_id)

    def current_job(self) -> int | None:
        return self._current

    def queue_size(self) -> int:
        return max(0, self._pending)

    # ------------------------------------------------------------ 工作线程
    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                job_id = self._queue.get(timeout=0.4)
            except queue.Empty:
                if self._pending == 0:
                    self.busyChanged.emit(False)
                continue
            if job_id is None:
                break
            with self._lock:
                self._pending = max(0, self._pending - 1)
            try:
                self._process(job_id)
            except Exception as exc:  # 兜底，绝不让线程死掉
                log.exception("任务处理异常: %s", exc)
                self._fail(job_id, f"内部错误: {exc}")
            finally:
                self._cancel.pop(job_id, None)
                self._current = None
                if self._pending == 0:
                    self.busyChanged.emit(False)

    def _update(self, job_id: int, **fields) -> None:
        self.store.update(job_id, **fields)
        self.jobUpdated.emit(job_id)

    def _fail(self, job_id: int, message: str) -> None:
        self._update(job_id, status="failed", message=message[:500], finished_at=time.time())
        log.error("任务 #%s 失败: %s", job_id, message)
        self._fire_callback(job_id)

    # ------------------------------------------------------------ 回调通知
    def _fire_callback(self, job_id: int) -> None:
        """任务进入终态后，把结果 POST 给提交时登记的回调地址"""
        rec = self.store.get(job_id) or {}
        url = (rec.get("notify_url") or "").strip()
        if not url:
            return
        if not url.lower().startswith(("http://", "https://")):
            log.warning("回调地址不合法，已忽略：%s", url)
            return
        payload = {
            "event": "job.finished",
            "job_id": rec.get("id"),
            "status": rec.get("status"),
            "file_name": rec.get("file_name", ""),
            "printer": rec.get("printer", ""),
            "copies": rec.get("copies", 1),
            "pages": rec.get("pages", ""),
            "total_pages": rec.get("total_pages", 0),
            "message": rec.get("message", ""),
            "source": rec.get("source", ""),
            "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(rec.get("finished_at") or time.time())),
            "notified_to": url,
        }
        threading.Thread(
            target=self._post_callback, args=(job_id, url, payload), name="callback", daemon=True
        ).start()

    def _post_callback(self, job_id: int, url: str, payload: dict, attempts: int = 3) -> None:
        import json
        import urllib.request

        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        for i in range(attempts):
            try:
                req = urllib.request.Request(
                    url,
                    data=body,
                    headers={
                        "Content-Type": "application/json; charset=utf-8",
                        "User-Agent": f"SXS-Printer/{CONFIG.get('version', '1.0')}",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=12) as resp:
                    if 200 <= getattr(resp, "status", 200) < 300:
                        self.store.update(job_id, notified=1)
                        log.info("任务 #%s 结果已回调：%s", job_id, url)
                        return
            except Exception as exc:
                log.warning("回调失败 %s/%s %s：%s", i + 1, attempts, url, exc)
            time.sleep(2 * (i + 1))
        log.error("任务 #%s 回调最终失败：%s", job_id, url)

    def _process(self, job_id: int) -> None:
        rec = self.store.get(job_id)
        if not rec or rec["status"] != "queued":
            return
        cancel_ev = self._cancel.get(job_id) or threading.Event()
        self._current = job_id

        src = rec["src_path"]
        if not src or not os.path.isfile(src):
            self._fail(job_id, "源文件不存在（可能已被移动或删除）")
            return

        printer = rec["printer"] or CONFIG.get("default_printer") or ""
        if not printer:
            try:
                printer = backend.default_printer()
            except Exception:
                printer = ""
        if not printer:
            self._fail(job_id, "未指定打印机（系统里也没有默认打印机）")
            return
        names = [p["name"] for p in backend.list_printers()]
        if printer not in names:
            self._fail(job_id, f"打印机「{printer}」当前不可用")
            return

        # 1) 转换
        self._update(job_id, status="converting", progress=3, message="正在转换为打印格式",
                     started_at=time.time(), printer=printer)
        if cancel_ev.is_set():
            self._update(job_id, status="cancelled", message="已取消", finished_at=time.time())
            self._fire_callback(job_id)
            return
        try:
            pdf_path = convert.to_pdf(src, job_tag=f"job{job_id}")
        except convert.ConvertError as exc:
            self._fail(job_id, str(exc))
            return
        except Exception as exc:
            self._fail(job_id, f"格式转换失败: {exc}")
            return

        total_pages = 0
        try:
            import fitz

            d = fitz.open(pdf_path)
            total_pages = d.page_count
            d.close()
        except Exception:
            pass

        if cancel_ev.is_set():
            self._update(job_id, status="cancelled", message="已取消", finished_at=time.time())
            self._fire_callback(job_id)
            return

        # 2) 打印
        self._update(job_id, status="printing", progress=10, pdf_path=pdf_path,
                     total_pages=total_pages, message=f"正在发送到 {printer}")
        last = {"pct": -1}

        def _progress(done: int, total: int) -> None:
            pct = 10 + int(88 * done / max(1, total))
            if pct != last["pct"]:
                last["pct"] = pct
                self._update(job_id, progress=pct,
                             message=f"打印中 {done}/{total} 页")

        try:
            res = backend.submit_pdf(
                pdf_path,
                printer,
                copies=rec["copies"] or 1,
                pages=rec["pages"] or "",
                dpi=int(CONFIG.get("dpi", 300)),
                doc_name=rec["file_name"],
                scale_mode=CONFIG.get("print_scale", "fit"),
                margin_mm=float(CONFIG.get("margin_mm", 0) or 0),
                progress=_progress,
                cancel=cancel_ev,
            )
        except PrintCancelled:
            self._update(job_id, status="cancelled", message="已取消", finished_at=time.time(),
                         progress=0)
            self._fire_callback(job_id)
            return
        except PrintError as exc:
            self._fail(job_id, str(exc))
            return
        except Exception as exc:
            self._fail(job_id, f"打印异常: {exc}")
            return

        self._update(
            job_id,
            status="done",
            progress=100,
            total_pages=total_pages or res.get("pages", 0),
            message=f"已提交 {res.get('printed_pages', 0)} 页到 {printer}",
            finished_at=time.time(),
        )
        log.info("任务 #%s 完成: %s 页 x %s 份 -> %s", job_id,
                 res.get("pages"), res.get("copies"), printer)
        self._fire_callback(job_id)

    # ------------------------------------------------------------ 维护
    def cleanup_temp(self, keep_hours: int = 72) -> None:
        cutoff = time.time() - keep_hours * 3600
        root = CONFIG.temp_dir
        try:
            for entry in root.iterdir():
                try:
                    if entry.stat().st_mtime < cutoff:
                        import shutil

                        shutil.rmtree(entry, ignore_errors=True)
                except Exception:
                    continue
        except Exception:
            pass
        try:
            self.store.purge_old(int(CONFIG.get("keep_days", 30)))
        except Exception:
            pass
