# -*- coding: utf-8 -*-
"""打印机管理器 - 通过 Windows GDI 将 PDF 高保真输出到任意打印机

不依赖 Adobe / SumatraPDF 等外部阅读器：
PyMuPDF 按目标 DPI 渲染页面位图 -> CreateDC 拿到打印机 DC -> StretchBlt 输出。
支持份数、页码范围、缩放模式、取消。
"""
from __future__ import annotations

import ctypes
import logging
import os
import time
from ctypes import wintypes

from .errors import PrintCancelled, PrintError

log = logging.getLogger(__name__)

HORZRES = 8
VERTRES = 10
LOGPIXELSX = 88
LOGPIXELSY = 90
SRCCOPY = 0x00CC0020
HALFTONE = 4
DIB_RGB_COLORS = 0

gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

HDC = wintypes.HDC
HBITMAP = wintypes.HANDLE
BOOL = wintypes.BOOL
INT = ctypes.c_int


class DOCINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", INT),
        ("lpszDocName", wintypes.LPCWSTR),
        ("lpszOutput", wintypes.LPCWSTR),
        ("lpszDatatype", wintypes.LPCWSTR),
        ("fwType", wintypes.DWORD),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


gdi32.CreateDCW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p]
gdi32.CreateDCW.restype = HDC
gdi32.DeleteDC.argtypes = [HDC]
gdi32.DeleteDC.restype = BOOL
gdi32.GetDeviceCaps.argtypes = [HDC, INT]
gdi32.GetDeviceCaps.restype = INT
gdi32.StartDocW.argtypes = [HDC, ctypes.POINTER(DOCINFOW)]
gdi32.StartDocW.restype = INT
gdi32.StartPage.argtypes = [HDC]
gdi32.StartPage.restype = INT
gdi32.EndPage.argtypes = [HDC]
gdi32.EndPage.restype = INT
gdi32.EndDoc.argtypes = [HDC]
gdi32.EndDoc.restype = INT
gdi32.AbortDoc.argtypes = [HDC]
gdi32.AbortDoc.restype = INT
gdi32.CreateCompatibleDC.argtypes = [HDC]
gdi32.CreateCompatibleDC.restype = HDC
gdi32.CreateDIBSection.argtypes = [
    HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), HBITMAP, wintypes.DWORD,
]
gdi32.CreateDIBSection.restype = HBITMAP
gdi32.SelectObject.argtypes = [HDC, HBITMAP]
gdi32.SelectObject.restype = HBITMAP
gdi32.DeleteObject.argtypes = [HBITMAP]
gdi32.DeleteObject.restype = BOOL
gdi32.SetStretchBltMode.argtypes = [HDC, INT]
gdi32.SetStretchBltMode.restype = INT
gdi32.SetBrushOrgEx.argtypes = [HDC, INT, INT, ctypes.c_void_p]
gdi32.StretchBlt.argtypes = [HDC, INT, INT, INT, INT, HDC, INT, INT, INT, INT, wintypes.DWORD]
gdi32.StretchBlt.restype = BOOL


def _err(text: str) -> str:
    return f"{text} (WinError {ctypes.get_last_error()})"


def parse_pages(spec: str | None, total: int) -> list[int]:
    """'1-3,5' -> [0,1,2,4]；空 -> 全部"""
    if not spec or not str(spec).strip():
        return list(range(total))
    result: list[int] = []
    for chunk in str(spec).replace("，", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            a, _, b = chunk.partition("-")
            try:
                start = int(a) if a.strip() else 1
                end = int(b) if b.strip() else total
            except ValueError:
                continue
            result.extend(range(start, end + 1))
        else:
            try:
                result.append(int(chunk))
            except ValueError:
                continue
    seen, ordered = set(), []
    for p in result:
        if 1 <= p <= total and p not in seen:
            seen.add(p)
            ordered.append(p - 1)
    return ordered or list(range(total))


def _rgb_to_bgr_bits(pix) -> tuple[ctypes.Array, int, int, int]:
    """PyMuPDF Pixmap(RGB) -> 顶部朝下的 24bit BGR DIB 数据"""
    w, h = pix.width, pix.height
    raw = pix.samples  # RGB, 每行连续
    if len(raw) < w * h * 3:
        raise PrintError("页面位图数据异常")
    bgr = bytearray(raw)
    bgr[0::3] = raw[2::3]
    bgr[2::3] = raw[0::3]
    stride = (w * 3 + 3) & ~3
    if stride == w * 3:
        buf = (ctypes.c_ubyte * len(bgr)).from_buffer(bgr)
        return buf, w, h, stride
    buf = (ctypes.c_ubyte * (stride * h))()
    for y in range(h):
        src = y * w * 3
        ctypes.memmove(ctypes.addressof(buf) + y * stride, bytes(bgr[src:src + w * 3]), w * 3)
    return buf, w, h, stride


def printer_printable_area(printer: str) -> tuple[int, int, int]:
    """返回 (宽px, 高px, dpi)"""
    hdc = gdi32.CreateDCW("WINSPOOL", printer, None, None)
    if not hdc:
        raise PrintError(_err(f"无法连接打印机「{printer}」"))
    try:
        return (
            gdi32.GetDeviceCaps(hdc, HORZRES),
            gdi32.GetDeviceCaps(hdc, VERTRES),
            gdi32.GetDeviceCaps(hdc, LOGPIXELSX),
        )
    finally:
        gdi32.DeleteDC(hdc)


def print_pdf(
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
    """把 PDF 送到指定打印机。progress(done, total) 回调；cancel 为 threading.Event。"""
    import fitz  # PyMuPDF

    if not printer:
        raise PrintError("未选择目标打印机")
    if not os.path.exists(pdf_path):
        raise PrintError("待打印文件不存在")

    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        raise PrintError(f"PDF 解析失败: {exc}") from exc

    try:
        total_pages = doc.page_count
        if total_pages <= 0:
            raise PrintError("PDF 内容为空")
        idx_list = parse_pages(pages, total_pages)
        copies = max(1, int(copies or 1))

        hdc = gdi32.CreateDCW("WINSPOOL", printer, None, None)
        if not hdc:
            raise PrintError(_err(f"无法连接打印机「{printer}」"))

        started = False
        memdc = None
        bmp = None
        old_obj = None
        try:
            area_w = gdi32.GetDeviceCaps(hdc, HORZRES)
            area_h = gdi32.GetDeviceCaps(hdc, VERTRES)
            dev_dpi = gdi32.GetDeviceCaps(hdc, LOGPIXELSX) or 600
            if area_w <= 0 or area_h <= 0:
                raise PrintError("打印机返回的页面区域无效")

            margin = int(round(margin_mm / 25.4 * dev_dpi)) if margin_mm else 0
            avail_w = max(1, area_w - 2 * margin)
            avail_h = max(1, area_h - 2 * margin)

            docinfo = DOCINFOW()
            docinfo.cbSize = ctypes.sizeof(DOCINFOW)
            docinfo.lpszDocName = (doc_name or os.path.basename(pdf_path))[:200]
            docinfo.lpszDatatype = "RAW"
            docinfo.fwType = 0

            job_id = gdi32.StartDocW(hdc, ctypes.byref(docinfo))
            if job_id <= 0:
                raise PrintError(_err("打印机拒绝了打印任务"))
            started = True

            gdi32.SetStretchBltMode(hdc, HALFTONE)
            gdi32.SetBrushOrgEx(hdc, 0, 0, None)

            memdc = gdi32.CreateCompatibleDC(hdc)
            if not memdc:
                raise PrintError(_err("创建内存画布失败"))

            done = 0
            total_steps = len(idx_list) * copies
            for _ in range(copies):
                for pno in idx_list:
                    if cancel is not None and cancel.is_set():
                        raise PrintCancelled("任务已取消")
                    page = doc.load_page(pno)
                    zoom = float(dpi) / 72.0
                    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                    buf, w, h, stride = _rgb_to_bgr_bits(pix)

                    bmi = BITMAPINFO()
                    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
                    bmi.bmiHeader.biWidth = w
                    bmi.bmiHeader.biHeight = -h  # 顶部朝下
                    bmi.bmiHeader.biPlanes = 1
                    bmi.bmiHeader.biBitCount = 24
                    bmi.bmiHeader.biCompression = 0
                    bmi.bmiHeader.biSizeImage = stride * h

                    ppv = ctypes.c_void_p()
                    hbmp = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), DIB_RGB_COLORS,
                                                  ctypes.byref(ppv), None, 0)
                    if not hbmp or not ppv:
                        raise PrintError(_err("创建页面位图失败"))
                    ctypes.memmove(ppv, buf, stride * h)
                    bmp = hbmp
                    old_obj = gdi32.SelectObject(memdc, bmp)

                    if scale_mode == "actual":
                        k = dev_dpi / 72.0
                        dw, dh = int(w / zoom * k), int(h / zoom * k)
                    else:
                        k = min(avail_w / w, avail_h / h)
                        dw, dh = int(w * k), int(h * k)
                    if dw > avail_w:
                        dw = avail_w
                    if dh > avail_h:
                        dh = avail_h
                    dx = margin + max(0, (avail_w - dw) // 2)
                    dy = margin + max(0, (avail_h - dh) // 2)

                    if gdi32.StartPage(hdc) <= 0:
                        raise PrintError(_err("StartPage 失败"))
                    ok = gdi32.StretchBlt(hdc, dx, dy, dw, dh, memdc, 0, 0, w, h, SRCCOPY)
                    if not ok:
                        raise PrintError(_err("页面绘制失败"))
                    gdi32.EndPage(hdc)

                    # 清理本页 GDI 对象
                    if old_obj:
                        gdi32.SelectObject(memdc, old_obj)
                        old_obj = None
                    gdi32.DeleteObject(bmp)
                    bmp = None

                    done += 1
                    if progress is not None:
                        try:
                            progress(done, total_steps)
                        except Exception:
                            pass

            if gdi32.EndDoc(hdc) <= 0:
                raise PrintError(_err("EndDoc 失败，打印未提交"))
            started = False
            return {"job_id": job_id, "pages": len(idx_list), "copies": copies,
                    "printed_pages": total_steps}
        finally:
            if bmp:
                try:
                    gdi32.DeleteObject(bmp)
                except Exception:
                    pass
            if memdc:
                try:
                    gdi32.DeleteDC(memdc)
                except Exception:
                    pass
            if started:
                try:
                    gdi32.AbortDoc(hdc)
                except Exception:
                    pass
            gdi32.DeleteDC(hdc)
    finally:
        doc.close()
