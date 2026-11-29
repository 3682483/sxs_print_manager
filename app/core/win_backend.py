# -*- coding: utf-8 -*-
"""打印机管理器 - Windows 后端（win32print + GDI）

薄封装：把 printers.py（枚举/队列/控制）与 render.py（PDF->打印机）统一成后端接口。
"""
from __future__ import annotations

import logging

from . import printers as _p
from . import render as _r
from .errors import PrintCancelled, PrintError

log = logging.getLogger(__name__)

BACKEND_NAME = "windows"
PLATFORM_LABEL = "Windows"

list_printers = _p.list_printers
list_jobs = _p.list_jobs
control_job = _p.control_job
control_printer = _p.control_printer
set_default_printer = _p.set_default_printer
printer_detail = _p.printer_detail


def default_printer() -> str:
    try:
        import win32print

        return win32print.GetDefaultPrinter() or ""
    except Exception:
        return ""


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
    """把 PDF 光栅化后经 GDI 送到打印机"""
    return _r.print_pdf(
        pdf_path,
        printer,
        copies=copies,
        pages=pages,
        dpi=dpi,
        doc_name=doc_name,
        scale_mode=scale_mode,
        margin_mm=margin_mm,
        progress=progress,
        cancel=cancel,
    )


__all__ = [
    "BACKEND_NAME", "PLATFORM_LABEL", "list_printers", "default_printer",
    "set_default_printer", "printer_detail", "list_jobs", "control_job",
    "control_printer", "submit_pdf", "PrintError", "PrintCancelled",
]
