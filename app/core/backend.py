# -*- coding: utf-8 -*-
"""打印机管理器 - 打印后端分派

Windows   -> win32print + GDI（win_backend.py）
macOS/Linux -> CUPS 命令行（cups.py）

上层（引擎 / 界面 / HTTP 服务）只和本模块打交道，调用方式统一：

    backend.list_printers() -> list[dict]
    backend.list_jobs(printer) -> list[dict]
    backend.control_job(printer, job_id, action)
    backend.control_printer(printer, action)
    backend.set_default_printer(name)
    backend.submit_pdf(pdf_path, printer, copies=..., pages=..., ...)

通过模块级 __getattr__ 转发，避免各处写 if 平台判断。
"""
from __future__ import annotations

import sys
import types

_IMPL: types.ModuleType | None = None

# 各后端必须提供的接口
REQUIRED = (
    "BACKEND_NAME",
    "list_printers",
    "default_printer",
    "set_default_printer",
    "printer_detail",
    "list_jobs",
    "control_job",
    "control_printer",
    "submit_pdf",
)


def backend_name(platform: str | None = None) -> str:
    p = (platform or sys.platform).lower()
    if p.startswith("win"):
        return "windows"
    if p.startswith("darwin"):
        return "macos"
    return "cups"


def get_backend(platform: str | None = None) -> types.ModuleType:
    """按平台返回后端模块（platform 参数仅供测试）"""
    global _IMPL
    name = backend_name(platform)
    if _IMPL is not None and name == _IMPL.BACKEND_NAME:
        return _IMPL

    if name == "windows":
        from . import win_backend as mod
    else:
        from . import cups as mod

    missing = [a for a in REQUIRED if not hasattr(mod, a)]
    if missing:
        raise RuntimeError(f"打印后端 {mod.__name__} 缺少接口: {missing}")
    _IMPL = mod
    return mod


def __getattr__(name: str):
    """PEP 562：backend.xxx 直接转发到当前平台实现"""
    if name.startswith("__"):
        raise AttributeError(name)
    return getattr(get_backend(), name)


def __dir__():
    return sorted(set(list(globals()) + list(REQUIRED)))
