# -*- coding: utf-8 -*-
"""打印机管理器 - macOS / Linux 后端（CUPS）

CUPS 是 macOS 与 Linux 共用的打印系统，PDF 是它的原生输入格式，
因此这里不需要做 Windows 那套「渲染成位图再 GDI 输出」，
直接把转换好的 PDF 交给 lp 即可，质量更好、速度更快。

用到的命令：lp / lpstat / lpq / cancel / cupsenable / cupsdisable / lpoptions
所有命令都以 LC_ALL=C 执行，避免中文/其他语言环境把输出翻译掉导致解析失败。
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess

from .errors import PrintCancelled, PrintError

log = logging.getLogger(__name__)

BACKEND_NAME = "cups"


def _platform_label() -> str:
    try:
        return "macOS" if os.uname().sysname == "Darwin" else "Linux"
    except Exception:
        return "Unix"


PLATFORM_LABEL = _platform_label()

_ENV = dict(os.environ, LC_ALL="C", LANG="C", LANGUAGE="C")
_NO_WINDOW_KW = {}


# ---------------------------------------------------------------- 命令执行
def _which(cmd: str) -> str | None:
    return shutil.which(cmd)


def available() -> bool:
    return _which("lp") is not None and _which("lpstat") is not None


def _run(cmd: list[str], timeout: float = 30.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_ENV,
            **_NO_WINDOW_KW,
        )
        return proc.returncode, proc.stdout or ""
    except FileNotFoundError as exc:
        raise PrintError(f"缺少命令 {cmd[0]}，请确认已安装 CUPS 客户端") from exc
    except subprocess.TimeoutExpired as exc:
        raise PrintError(f"命令超时：{' '.join(cmd[:3])}") from exc
    except Exception as exc:
        raise PrintError(f"命令执行失败：{exc}") from exc


def _clean(text: str, limit: int = 300) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return " | ".join(lines[:4])[:limit]


# ---------------------------------------------------------------- 解析（可单测）
_RE_PRINTER = re.compile(r"^printer\s+(\S+)\s+(?:is\s+)?(.*)$")
_RE_DEFAULT = re.compile(r"^system default destination:\s*(\S+)")
_RE_LPSTAT_JOB = re.compile(r"^(.+)-(\d+)\s+(\S+)\s+(\d+)\s+(.*)$")
_RE_LPQ_ROW = re.compile(r"^(active|\d+(?:st|nd|rd|th))\s+(\S+)\s+(\d+)\s+(.*?)\s+(\d+)\s+bytes?\s*$")


def parse_lpstat_printers(text: str) -> tuple[list[dict], str]:
    """解析 `lpstat -p -d`；返回 (打印机列表, 默认打印机名)"""
    items: list[dict] = []
    default = ""
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = _RE_DEFAULT.match(line)
        if m:
            default = m.group(1)
            continue
        m = _RE_PRINTER.match(line)
        if not m:
            continue
        name, state = m.group(1), (m.group(2) or "").strip()
        low = state.lower()
        if low.startswith("now printing"):
            status_text, busy = "打印中", True
        elif low.startswith("idle"):
            status_text, busy = "空闲", False
        elif low.startswith("disabled") or "stopped" in low:
            status_text, busy = "已停用", False
        else:
            status_text, busy = "就绪", False

        location = ""
        loc = re.search(r'location:?\s*([^,;]+)', state, re.I)
        if loc:
            location = loc.group(1).strip()

        items.append(
            {
                "name": name,
                "driver": "CUPS",
                "port": "CUPS",
                "location": location,
                "comment": "",
                "shared": False,
                "share_name": "",
                "jobs": 0,
                "status": 0,
                "status_text": status_text.removesuffix("。").removesuffix("."),
                "work_offline": "disabled" in low,
                "is_default": False,
                "virtual": _is_virtual(name),
                "_busy": busy,
            }
        )

    for it in items:
        it["is_default"] = bool(default) and it["name"] == default
    items.sort(key=lambda p: (not p["is_default"], p["virtual"], p["name"]))
    return items, default


def _is_virtual(name: str) -> bool:
    low = name.lower()
    return any(k in low for k in ("pdf", "fax", "virtual", "print_to_file", "print-to-file"))


def parse_lpq(text: str, printer: str) -> list[dict]:
    """解析 `lpq -P printer`（Rank/Owner/Job/File(s)/Size）"""
    jobs: list[dict] = []
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        if not line or line.startswith("Rank") or line.lower().startswith("printer:"):
            continue
        m = _RE_LPQ_ROW.match(line.strip())
        if not m:
            continue
        rank, owner, jid, document, size = m.groups()
        jobs.append(
            {
                "id": int(jid),
                "document": document.strip() or f"作业 #{jid}",
                "user": owner,
                "printer": printer,
                "driver": "",
                "size": int(size),
                "total_pages": 0,
                "pages_printed": 0,
                "submitted": "",
                "status_flags": 0,
                "status_text": "打印中" if rank == "active" else "排队中",
                "state": "打印中" if rank == "active" else "等待中",
                "position": 0 if rank == "active" else len(jobs) + 1,
            }
        )
    return jobs


def parse_lpstat_jobs(text: str) -> dict[int, dict]:
    """解析 `lpstat -o <printer>`，补充用户/大小/提交时间"""
    found: dict[int, dict] = {}
    for raw in (text or "").splitlines():
        m = _RE_LPSTAT_JOB.match(raw.strip())
        if not m:
            continue
        _printer_name, jid, user, size, when = m.groups()
        found[int(jid)] = {"user": user, "size": int(size), "submitted": when.strip()}
    return found


# ---------------------------------------------------------------- 打印机
def list_printers() -> list[dict]:
    if not available():
        log.warning("未检测到 CUPS 命令（lp/lpstat）")
        return []
    try:
        _rc, out = _run(["lpstat", "-p", "-d"], timeout=15)
    except PrintError as exc:
        log.error("枚举打印机失败: %s", exc)
        return []
    items, default = parse_lpstat_printers(out)
    # 队列作业数
    for it in items:
        try:
            it["jobs"] = len(list_jobs(it["name"]))
        except Exception:
            it["jobs"] = 0
        it.pop("_busy", None)
    return items


def default_printer() -> str:
    if not available():
        return ""
    try:
        _rc, out = _run(["lpstat", "-d"], timeout=10)
    except PrintError:
        return ""
    m = _RE_DEFAULT.search(out or "")
    return m.group(1) if m else ""


def set_default_printer(name: str) -> bool:
    if not name:
        return False
    try:
        rc, out = _run(["lpoptions", "-d", name], timeout=10)
        if rc == 0:
            return True
        log.error("设置默认打印机失败: %s", _clean(out))
        return False
    except PrintError as exc:
        log.error("设置默认打印机失败: %s", exc)
        return False


def printer_detail(name: str) -> dict:
    info = {"name": name, "papers": [], "paper": "", "dpi": "", "color": "", "orientation": ""}
    if not name:
        return info
    try:
        _rc, out = _run(["lpoptions", "-d", name, "-l"], timeout=10)
    except PrintError:
        return info
    for line in (out or "").splitlines():
        if line.startswith("PageSize/"):
            info["papers"].append(line.split("/", 1)[1].split()[0])
        elif line.startswith("Resolution/"):
            info["dpi"] = line.split("/", 1)[1].split()[0]
    return info


# ---------------------------------------------------------------- 队列
def list_jobs(printer: str) -> list[dict]:
    if not printer or not available():
        return []

    jobs: list[dict] = []
    if _which("lpq"):
        try:
            _rc, out = _run(["lpq", "-P", printer], timeout=15)
            jobs = parse_lpq(out, printer)
        except PrintError:
            jobs = []

    try:
        _rc, out = _run(["lpstat", "-o", printer], timeout=15)
        extra = parse_lpstat_jobs(out)
    except PrintError:
        extra = {}

    if not jobs and extra:
        # 没有 lpq 时用 lpstat 兜底
        for jid, meta in extra.items():
            jobs.append(
                {
                    "id": jid,
                    "document": f"作业 #{jid}",
                    "user": meta["user"],
                    "printer": printer,
                    "driver": "",
                    "size": meta["size"],
                    "total_pages": 0,
                    "pages_printed": 0,
                    "submitted": meta["submitted"],
                    "status_flags": 0,
                    "status_text": "等待中",
                    "state": "等待中",
                    "position": 1,
                }
            )

    for job in jobs:
        meta = extra.get(job["id"])
        if meta:
            job["user"] = meta["user"] or job["user"]
            job["size"] = meta["size"] or job["size"]
            job["submitted"] = meta["submitted"]
    jobs.sort(key=lambda j: (0 if j["state"] == "打印中" else 1, j["position"], j["id"]))
    return jobs


def control_job(printer: str, job_id: int, action: str) -> bool:
    if not printer:
        return False
    jid = f"{printer}-{job_id}"
    try:
        if action == "cancel":
            rc, out = _run(["cancel", jid], timeout=15)
        elif action == "pause":
            rc, out = _run(["lp", "-i", jid, "-H", "hold"], timeout=15)
        elif action == "resume":
            rc, out = _run(["lp", "-i", jid, "-H", "resume"], timeout=15)
        else:
            log.info("CUPS 不支持对已排队作业执行 %s", action)
            return False
        if rc != 0:
            log.error("作业控制失败 %s %s: %s", action, jid, _clean(out))
            return False
        return True
    except PrintError as exc:
        log.error("作业控制失败 %s %s: %s", action, jid, exc)
        return False


def control_printer(printer: str, action: str) -> bool:
    if not printer:
        return False
    cmd_map = {
        "pause": ["cupsdisable", printer],
        "resume": ["cupsenable", printer],
        "purge": ["cancel", "-a", printer],
    }
    cmd = cmd_map.get(action)
    if cmd is None or not _which(cmd[0]):
        return False
    try:
        rc, out = _run(cmd, timeout=20)
        if rc != 0:
            log.error("打印机控制失败 %s: %s", action, _clean(out))
            return False
        return True
    except PrintError as exc:
        log.error("打印机控制失败 %s: %s", action, exc)
        return False


# ---------------------------------------------------------------- 打印
def normalize_ranges(spec: str | None) -> str:
    """'1-3; 5' -> '1-3,5'（CUPS page-ranges 语法与 Windows 一致）"""
    if not spec:
        return ""
    s = re.sub(r"[;；、\s]+", ",", str(spec))
    s = re.sub(r"[^0-9,\-]", "", s)
    s = ",".join(part for part in s.split(",") if part.strip("-"))
    return s


def submit_pdf(
    pdf_path: str,
    printer: str,
    copies: int = 1,
    pages: str | None = None,
    dpi: int = 300,
    doc_name: str | None = None,
    scale_mode: str = "fit",
    margin_mm: float = 0.0,
    progress=None,
    cancel=None,
) -> dict:
    if not printer:
        raise PrintError("未选择目标打印机")
    if not os.path.isfile(pdf_path):
        raise PrintError("待打印文件不存在")
    if not available():
        raise PrintError("未检测到 CUPS 打印命令（lp），请确认系统打印服务可用")
    if cancel is not None and cancel.is_set():
        raise PrintCancelled("任务已取消")

    copies = max(1, int(copies or 1))
    cmd = ["lp", "-d", printer, "-n", str(copies)]
    title = (doc_name or os.path.basename(pdf_path))[:200]
    if title:
        cmd += ["-t", title]

    rng = normalize_ranges(pages)
    if rng:
        cmd += ["-o", f"page-ranges={rng}"]
    if scale_mode == "fit":
        cmd += ["-o", "fit-to-page"]

    if progress is not None:
        try:
            progress(0, 1)
        except Exception:
            pass

    cmd.append(pdf_path)
    rc, out = _run(cmd, timeout=120)
    if cancel is not None and cancel.is_set():
        raise PrintCancelled("任务已取消")
    if rc != 0:
        raise PrintError(_clean(out) or "lp 提交失败")

    m = re.search(r"request id is (\S+)", out or "")
    request_id = m.group(1) if m else ""
    log.info("CUPS 已接收作业 %s -> %s", request_id, printer)

    if progress is not None:
        try:
            progress(1, 1)
        except Exception:
            pass

    return {"job_id": request_id, "pages": 0, "copies": copies, "printed_pages": 0}


__all__ = [
    "BACKEND_NAME", "PLATFORM_LABEL", "available", "list_printers", "default_printer",
    "set_default_printer", "printer_detail", "list_jobs", "control_job",
    "control_printer", "submit_pdf", "normalize_ranges",
    "parse_lpstat_printers", "parse_lpq", "parse_lpstat_jobs",
    "PrintError", "PrintCancelled",
]
