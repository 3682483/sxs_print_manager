# -*- coding: utf-8 -*-
"""打印机管理器 - Windows 打印子系统封装（枚举 / 队列 / 作业控制）"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

try:
    import pywintypes
    import win32print

    HAS_WIN32 = True
except Exception:  # pragma: no cover
    HAS_WIN32 = False
    log.warning("pywin32 不可用，打印功能不可用")


# ---------------------------------------------------------------- 状态位表
PRINTER_STATUS = [
    (0x00000001, "已暂停"),
    (0x00000002, "错误"),
    (0x00000004, "正在删除"),
    (0x00000008, "卡纸"),
    (0x00000010, "缺纸"),
    (0x00000020, "需手动进纸"),
    (0x00000040, "纸张问题"),
    (0x00000080, "离线"),
    (0x00000200, "忙碌"),
    (0x00000400, "打印中"),
    (0x00000800, "出纸盒已满"),
    (0x00001000, "不可用"),
    (0x00004000, "处理中"),
    (0x00008000, "初始化中"),
    (0x00010000, "预热中"),
    (0x00020000, "碳粉不足"),
    (0x00040000, "缺碳粉"),
    (0x00100000, "需人工干预"),
    (0x00400000, "门未关"),
    (0x01000000, "节能模式"),
]

JOB_STATUS = [
    (0x00000001, "已暂停"),
    (0x00000002, "错误"),
    (0x00000004, "正在删除"),
    (0x00000008, "正在缓冲"),
    (0x00000010, "打印中"),
    (0x00000020, "离线"),
    (0x00000040, "缺纸"),
    (0x00000080, "已打印"),
    (0x00000100, "已删除"),
    (0x00000200, "队列阻塞"),
    (0x00000400, "需人工干预"),
]


def _flags_to_text(flags: int, table) -> str:
    if not flags:
        return "正常"
    words = [name for bit, name in table if flags & bit]
    return "、".join(words) if words else "正常"


def _job_state(flags: int) -> str:
    if flags & 0x00000400:
        return "需处理"
    if flags & 0x00000002:
        return "错误"
    if flags & 0x00000001:
        return "暂停"
    if flags & 0x00000010:
        return "打印中"
    if flags & 0x00000008:
        return "缓冲中"
    if flags & 0x00000020:
        return "离线"
    if flags & 0x00000080:
        return "已完成"
    return "等待中"


# ---------------------------------------------------------------- 打印机
def list_printers() -> list[dict]:
    """枚举本机 + 已连接的网络打印机"""
    if not HAS_WIN32:
        return []
    try:
        default_name = ""
        try:
            default_name = win32print.GetDefaultPrinter()
        except Exception:
            pass

        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        raw = win32print.EnumPrinters(flags, None, 2)
    except Exception as exc:
        log.error("枚举打印机失败: %s", exc)
        return []

    printers: list[dict] = []
    for item in raw:
        name = item.get("pPrinterName", "")
        if not name:
            continue
        attrs = item.get("Attributes", 0)
        status = item.get("Status", 0)
        printers.append(
            {
                "name": name,
                "driver": item.get("pDriverName", ""),
                "port": item.get("pPortName", ""),
                "location": item.get("pLocation", "") or "",
                "comment": item.get("pComment", "") or "",
                "shared": bool(item.get("pShareName")),
                "share_name": item.get("pShareName", "") or "",
                "jobs": item.get("cJobs", 0),
                "status": status,
                "status_text": _flags_to_text(status, PRINTER_STATUS),
                "work_offline": bool(attrs & 0x00000400),
                "is_default": name == default_name,
                # 虚拟打印机（PDF 之类）标记，供界面提示
                "virtual": _is_virtual(name, item.get("pDriverName", "")),
            }
        )

    printers.sort(key=lambda p: (not p["is_default"], p["virtual"], p["name"]))
    return printers


def _is_virtual(name: str, driver: str) -> bool:
    blob = f"{name} {driver}".lower()
    keys = ["pdf", "onenote", "xps", "fax", "wps pdf", "虚拟", "virtual"]
    return any(k in blob for k in keys)


def set_default_printer(name: str) -> bool:
    if not HAS_WIN32:
        return False
    try:
        win32print.SetDefaultPrinter(name)
        return True
    except Exception as exc:
        log.error("设置默认打印机失败: %s", exc)
        return False


def printer_detail(name: str) -> dict:
    """单台打印机的详细信息（DEVMODE 里取纸张/分辨率等）"""
    info = {"name": name, "papers": [], "paper": "", "dpi": "", "color": "", "orientation": ""}
    if not HAS_WIN32:
        return info
    try:
        handle = win32print.OpenPrinter(name)
        try:
            devmode = win32print.GetPrinter(handle, 2).get("pDevMode")
        finally:
            win32print.ClosePrinter(handle)
    except Exception:
        devmode = None

    if devmode:
        try:
            info["paper"] = _paper_name(devmode.PaperSize)
            info["dpi"] = f"{devmode.PrintQuality} dpi" if devmode.PrintQuality > 0 else ""
            info["color"] = "彩色" if devmode.Color == 2 else "黑白"
            info["orientation"] = "横向" if devmode.Orientation == 2 else "纵向"
        except Exception:
            pass
    return info


PAPER_NAMES = {
    1: "Letter", 2: "Letter Small", 3: "Tabloid", 4: "Ledger", 5: "Legal",
    6: "Statement", 7: "Executive", 8: "A3", 9: "A4", 10: "A4 Small",
    11: "A5", 12: "B4", 13: "B5", 14: "Folio", 15: "Quarto",
    16: "10x14", 17: "11x17", 18: "Note", 19: "Envelope #9", 20: "Envelope #10",
    27: "Envelope DL", 28: "Envelope C5", 29: "Envelope C3", 30: "Envelope C4",
    43: "A4 (210x297)", 66: "A4 210x297", 70: "A5", 82: "A4 210x297mm",
}


def _paper_name(code: int) -> str:
    return PAPER_NAMES.get(code, f"纸张#{code}")


# ---------------------------------------------------------------- 打印队列
def list_jobs(printer: str) -> list[dict]:
    """读取 Windows 打印后台队列（真实排队情况）"""
    if not HAS_WIN32 or not printer:
        return []
    try:
        handle = win32print.OpenPrinter(printer)
        try:
            raw = win32print.EnumJobs(handle, 0, -1, 1)
        finally:
            win32print.ClosePrinter(handle)
    except Exception as exc:
        log.debug("读取打印队列失败: %s", exc)
        return []

    jobs = []
    for j in raw:
        flags = j.get("Status", 0)
        submitted = j.get("Submitted")
        if submitted is not None and hasattr(submitted, "strftime"):
            submitted_str = submitted.strftime("%Y-%m-%d %H:%M:%S")
        else:
            submitted_str = ""
        jobs.append(
            {
                "id": j.get("JobId", 0),
                "document": j.get("pDocument", "") or "(未命名)",
                "user": j.get("pUserName", "") or "",
                "printer": j.get("pPrinterName", printer),
                "driver": j.get("pDriverName", "") or "",
                "size": int(j.get("Size", 0) or 0),
                "total_pages": int(j.get("TotalPages", 0) or 0),
                "pages_printed": int(j.get("PagesPrinted", 0) or 0),
                "submitted": submitted_str,
                "status_flags": flags,
                "status_text": _flags_to_text(flags, JOB_STATUS),
                "state": _job_state(flags),
                "position": int(j.get("Position", 0) or 0),
            }
        )
    jobs.sort(key=lambda x: (x["position"] or 9999, x["id"]))
    return jobs


JOB_CONTROL_PAUSE = 1
JOB_CONTROL_RESUME = 2
JOB_CONTROL_CANCEL = 3
JOB_CONTROL_RESTART = 4


def control_job(printer: str, job_id: int, action: str) -> bool:
    """action: pause / resume / cancel / restart"""
    if not HAS_WIN32:
        return False
    cmd = {
        "pause": JOB_CONTROL_PAUSE,
        "resume": JOB_CONTROL_RESUME,
        "cancel": JOB_CONTROL_CANCEL,
        "restart": JOB_CONTROL_RESTART,
    }.get(action)
    if cmd is None:
        return False
    try:
        handle = win32print.OpenPrinter(printer)
        try:
            win32print.SetJob(handle, job_id, 0, None, cmd)
        finally:
            win32print.ClosePrinter(handle)
        return True
    except Exception as exc:
        log.error("作业控制失败 %s#%s: %s", printer, job_id, exc)
        return False


def control_printer(printer: str, action: str) -> bool:
    """action: pause / resume / purge（清空全部）"""
    if not HAS_WIN32:
        return False
    value = {"pause": 1, "resume": 2, "purge": 3}.get(action)
    if value is None:
        return False
    try:
        handle = win32print.OpenPrinter(printer)
        try:
            win32print.SetPrinter(handle, 0, None, value)
        finally:
            win32print.ClosePrinter(handle)
        return True
    except Exception as exc:
        log.error("打印机控制失败 %s: %s", printer, exc)
        return False


def spooler_running() -> bool:
    if not HAS_WIN32:
        return False
    try:
        win32print.OpenPrinter("")
        return True
    except Exception:
        return False
