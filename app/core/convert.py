# -*- coding: utf-8 -*-
"""打印机管理器 - 各类文档统一转换为 PDF

优先级：
  PDF        -> 原样使用
  Office     -> LibreOffice 无头转换（首选） -> 本机 Office COM（兜底）
  图片/文本  -> PyMuPDF 直接生成 PDF
  其他       -> 尝试 LibreOffice
"""
from __future__ import annotations

import atexit
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from ..config import IMAGE_EXTS, SUPPORTED_EXTS, TEXT_EXTS, data_dir, resource_dir

log = logging.getLogger(__name__)

IS_WINDOWS = os.name == "nt"
IS_MAC = sys.platform == "darwin"

if IS_WINDOWS:
    SOFFICE_CANDIDATES = [
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        r"C:\Program Files\LibreOffice 7\program\soffice.exe",
        r"C:\Program Files\WPS Office\soffice.exe",
    ]
    FONT_CANDIDATES = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyhl.ttc",
        r"C:\Windows\Fonts\simsun.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\Deng.ttf",
    ]
elif IS_MAC:
    SOFFICE_CANDIDATES = [
        "/Applications/LibreOffice.app/Contents/MacOS/soffice",
        os.path.expanduser("~/Applications/LibreOffice.app/Contents/MacOS/soffice"),
        "/Applications/LibreOfficeDev.app/Contents/MacOS/soffice",
    ]
    FONT_CANDIDATES = [
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
        "/System/Library/Fonts/Supplemental/Songti.ttc",
    ]
else:  # Linux
    SOFFICE_CANDIDATES = [
        "/usr/bin/soffice",
        "/usr/bin/libreoffice",
        "/usr/lib/libreoffice/program/soffice",
        "/opt/libreoffice/program/soffice",
        "/snap/bin/libreoffice",
        "/var/lib/flatpak/exports/bin/org.libreoffice.LibreOffice",
    ]
    FONT_CANDIDATES = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/arphic/uming.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]


class ConvertError(RuntimeError):
    pass


_soffice_cache: str | None = ""
_soffice_failed_at = 0.0


def find_soffice(reresolve: bool = False) -> str | None:
    """定位 LibreOffice 可执行文件"""
    global _soffice_cache
    if _soffice_cache and not reresolve:
        return _soffice_cache or None
    _soffice_cache = None

    env = os.environ.get("PRINTER_MANAGER_SOFFICE")
    cands = ([env] if env else []) + SOFFICE_CANDIDATES
    for c in cands:
        if c and os.path.isfile(c):
            _soffice_cache = c
            return c

    for rel in ("libreoffice/program/soffice.exe", "libreoffice/program/soffice",
                "libreoffice/Contents/MacOS/soffice"):
        bundled = resource_dir() / rel
        if bundled.is_file():
            _soffice_cache = str(bundled)
            return _soffice_cache

    for exe in ("soffice.exe", "soffice", "libreoffice"):
        found = shutil.which(exe)
        if found:
            _soffice_cache = found
            return found

    scan_roots = (
        (r"C:\Program Files", r"C:\Program Files (x86)", r"D:\Program Files")
        if IS_WINDOWS else ("/opt", "/usr/local", "/usr/lib")
    )
    for root in scan_roots:
        try:
            for entry in os.listdir(root):
                low = entry.lower()
                if "libreoffice" not in low and "openoffice" not in low:
                    continue
                for sub in ("program/soffice.exe", "program/soffice",
                            "Contents/MacOS/soffice"):
                    p = os.path.join(root, entry, *sub.split("/"))
                    if os.path.isfile(p):
                        _soffice_cache = p
                        return p
        except Exception:
            continue
    _soffice_cache = ""
    return None


def soffice_available() -> bool:
    return find_soffice() is not None


def _soffice_profile_dir() -> str:
    d = data_dir() / "lo_profile"
    d.mkdir(parents=True, exist_ok=True)
    return d.resolve().as_uri()


# ------------------------------------------------------------ 常驻实例（预热）
_worker_proc = None
_worker_lock = threading.Lock()
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def profile_uri() -> str:
    """转换与常驻实例必须使用同一个 UserInstallation，否则无法复用。

    始终跟着 data_dir() 走：早先版本把它写进配置并持久化，一旦数据目录
    发生变化（例如下载目录不可写退了 APPDATA），就会和当前数据目录分家。
    """
    override = os.environ.get("PRINTER_MANAGER_LO_PROFILE")
    if override:
        return override
    return _soffice_profile_dir()


def worker_alive() -> bool:
    p = _worker_proc
    return p is not None and p.poll() is None


def start_worker(wait: float = 0.0) -> bool:
    """启动一个常驻的 headless LibreOffice，后续转换可直接复用（约快 4 倍）"""
    global _worker_proc
    soffice = find_soffice()
    if not soffice:
        return False
    with _worker_lock:
        if worker_alive():
            return True
        cmd = [
            soffice,
            f"-env:UserInstallation={profile_uri()}",
            "--headless", "--invisible", "--norestore",
            "--nodefault", "--nofirststartwizard", "--nolockcheck",
        ]
        try:
            popen_kw = {}
            if IS_WINDOWS:
                popen_kw["creationflags"] = _NO_WINDOW
            else:
                # 独立进程组，退出时好一次性收掉 soffice 及其 soffice.bin 子进程
                popen_kw["start_new_session"] = True
            _worker_proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **popen_kw,
            )
        except Exception as exc:
            log.warning("LibreOffice 预热失败: %s", exc)
            _worker_proc = None
            return False
    try:
        atexit.register(stop_worker)
    except Exception:
        pass
    if wait > 0:
        time.sleep(wait)
    return True


def stop_worker() -> None:
    global _worker_proc
    with _worker_lock:
        proc, _worker_proc = _worker_proc, None
    if proc is None:
        return
    try:
        if proc.poll() is not None:
            return
        if IS_WINDOWS:
            # 杀掉整棵进程树，避免留下 190MB 的 soffice.bin
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=_NO_WINDOW, timeout=15,
            )
        else:
            import signal

            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except Exception:
                proc.terminate()
            try:
                proc.wait(timeout=8)
            except Exception:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except Exception:
                    proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _restart_worker() -> None:
    stop_worker()
    time.sleep(0.8)
    start_worker(wait=1.6)


def convert_with_libreoffice(src: str, out_dir: str, timeout: int = 180) -> str:
    soffice = find_soffice()
    if not soffice:
        raise ConvertError("未找到 LibreOffice")
    os.makedirs(out_dir, exist_ok=True)
    profile = profile_uri()

    # LibreOffice 只认绝对路径，中文/相对路径都会导致 "source file could not be loaded"
    abs_src = os.path.abspath(src)
    abs_out = os.path.abspath(out_dir)
    cmd = [
        soffice,
        f"-env:UserInstallation={profile}",
        "--headless",
        "--norestore",
        "--nolockcheck",
        "--nodefault",
        "--nofirststartwizard",
        "--convert-to",
        "pdf",
        "--outdir",
        abs_out,
        abs_src,
    ]
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
            **kwargs,
        )
    except subprocess.TimeoutExpired as exc:
        raise ConvertError("文档转换超时（文件过大或进程被占用）") from exc
    except Exception as exc:
        raise ConvertError(f"调用 LibreOffice 失败: {exc}") from exc

    expected = Path(abs_out) / (Path(abs_src).stem + ".pdf")
    if expected.is_file() and expected.stat().st_size > 0:
        return str(expected)

    # 某些格式输出名带后缀差异，兜底找最新的 pdf
    pdfs = sorted(Path(abs_out).glob("*.pdf"), key=lambda p: p.stat().st_mtime, reverse=True)
    if pdfs:
        return str(pdfs[0])

    msg = (proc.stdout or b"").decode("utf-8", "ignore").strip()
    raise ConvertError(f"LibreOffice 转换失败: {msg[:300] or '无输出'}")


# ------------------------------------------------------------ Office COM 兜底
def convert_with_office_com(src: str, out_dir: str) -> str:
    """本机装有 MS Office / WPS 时可用（仅 Windows）"""
    if not IS_WINDOWS:
        raise ConvertError("当前系统没有 Office COM 接口，请安装 LibreOffice")
    try:
        import pythoncom
        import win32com.client as win32
    except Exception as exc:
        raise ConvertError("pywin32 COM 不可用") from exc

    os.makedirs(out_dir, exist_ok=True)
    target = str((Path(out_dir) / (Path(src).stem + ".pdf")).resolve())
    ext = Path(src).suffix.lower()
    pythoncom.CoInitialize()
    app = None
    try:
        if ext in {".doc", ".docx", ".rtf", ".odt", ".wps"}:
            app = win32.DispatchEx("Word.Application")
            app.Visible = False
            app.DisplayAlerts = 0
            doc = app.Documents.Open(os.path.abspath(src), ReadOnly=True, AddToRecentFiles=False)
            try:
                doc.ExportAsFixedFormat(target, 17)
            finally:
                doc.Close(False)
        elif ext in {".xls", ".xlsx", ".csv", ".et"}:
            app = win32.DispatchEx("Excel.Application")
            app.Visible = False
            app.DisplayAlerts = False
            wb = app.Workbooks.Open(os.path.abspath(src), ReadOnly=True, UpdateLinks=0)
            try:
                wb.ExportAsFixedFormat(0, target)
            finally:
                wb.Close(False)
        elif ext in {".ppt", ".pptx", ".odp", ".dps"}:
            app = win32.DispatchEx("PowerPoint.Application")
            pres = app.Presentations.Open(os.path.abspath(src), WithWindow=False)
            try:
                pres.SaveAs(target, 32)
            finally:
                pres.Close()
        else:
            raise ConvertError(f"COM 不支持 {ext}")
    except ConvertError:
        raise
    except Exception as exc:
        raise ConvertError(f"Office 转换失败: {exc}") from exc
    finally:
        if app is not None:
            try:
                app.Quit()
            except Exception:
                pass
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass

    if os.path.isfile(target) and os.path.getsize(target) > 0:
        return target
    raise ConvertError("Office 转换未生成 PDF")


# ------------------------------------------------------------ 图片 / 文本
def image_to_pdf(src: str, out_pdf: str) -> str:
    import fitz

    try:
        img = fitz.open(src)
        pdf_bytes = img.convert_to_pdf()
        img.close()
    except Exception as exc:
        raise ConvertError(f"图片解析失败: {exc}") from exc
    doc = fitz.open("pdf", pdf_bytes)
    try:
        doc.save(out_pdf, deflate=True)
    finally:
        doc.close()
    return out_pdf


def _pick_font() -> str | None:
    for f in FONT_CANDIDATES:
        if os.path.isfile(f):
            return f
    return None


def text_to_pdf(src: str, out_pdf: str, title: str = "") -> str:
    """把纯文本排版成 A4 PDF（自动换行、分页）"""
    import fitz

    try:
        raw = Path(src).read_text(encoding="utf-8", errors="replace")
    except Exception:
        raw = Path(src).read_bytes().decode("gbk", errors="replace")

    raw = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
    lines: list[str] = []
    for line in raw.split("\n"):
        if not line:
            lines.append("")
            continue
        while len(line) > 400:
            lines.append(line[:400])
            line = line[400:]
        lines.append(line)
    if not lines:
        lines = [""]

    font_path = _pick_font()
    size = 10.5
    leading = size * 1.55
    margin = 56.0
    page_w, page_h = 595.0, 842.0
    max_width = page_w - margin * 2

    doc = fitz.open()
    font = None
    if font_path:
        try:
            font = fitz.Font(fontfile=font_path)
        except Exception:
            font = None
    fontname = "F0" if font else "helv"

    def text_len(s: str) -> float:
        if font is not None:
            return font.text_length(s, fontsize=size)
        return len(s) * size * 0.55

    page = None
    y = 0.0
    is_first_page = True
    for line in lines:
        if page is None or y > page_h - margin:
            page = doc.new_page(width=page_w, height=page_h)
            y = margin + size
            is_first_page = False
        if not line:
            y += leading
            continue
        # 按宽度折行
        rest = line
        while rest:
            if text_len(rest) <= max_width:
                chunk, rest = rest, ""
            else:
                lo, hi = 1, len(rest)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if text_len(rest[:mid]) <= max_width:
                        lo = mid
                    else:
                        hi = mid - 1
                chunk, rest = rest[:lo], rest[lo:]
            if page is None or y > page_h - margin:
                page = doc.new_page(width=page_w, height=page_h)
                y = margin + size
            try:
                if font is not None:
                    tw = fitz.TextWriter(page.rect)
                    tw.append((margin, y), chunk, font=font, fontsize=size)
                    tw.write_text(page)
                else:
                    page.insert_text((margin, y), chunk, fontsize=size, fontname="helv")
            except Exception:
                pass
            y += leading

    # 末尾空白页处理
    if doc.page_count == 0:
        doc.new_page(width=page_w, height=page_h)
    doc.set_metadata({"title": title or Path(src).stem})
    # TextWriter 会整份嵌入字体，必须做子集化，否则几十 MB
    try:
        doc.subset_fonts()
    except Exception as exc:
        log.debug("字体子集化失败: %s", exc)
    doc.save(out_pdf, deflate=True, garbage=4)
    doc.close()
    return out_pdf


# ------------------------------------------------------------ 统一入口
def is_supported(path: str) -> bool:
    return Path(path).suffix.lower() in SUPPORTED_EXTS


def to_pdf(src: str, work_dir: str | None = None, job_tag: str = "") -> str:
    """把任意受支持文件转成可打印的 PDF，返回 PDF 路径"""
    if not os.path.isfile(src):
        raise ConvertError("文件不存在")
    ext = Path(src).suffix.lower()
    if ext == ".pdf":
        return src

    work_dir = work_dir or str(data_dir() / "temp")
    tag = job_tag or uuid.uuid4().hex[:8]
    out_dir = Path(work_dir) / f"conv_{tag}"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_pdf = str(out_dir / (Path(src).stem + ".pdf"))

    if ext in IMAGE_EXTS:
        return image_to_pdf(src, out_pdf)
    if ext in TEXT_EXTS:
        return text_to_pdf(src, out_pdf)

    if ext in SUPPORTED_EXTS:
        errors = []
        if soffice_available():
            if worker_alive():
                # 常驻实例在跑，通常 2~4 秒即可完成
                try:
                    return convert_with_libreoffice(src, str(out_dir), timeout=120)
                except ConvertError as exc:
                    log.warning("常驻引擎转换失败，重启后重试：%s", exc)
                    _restart_worker()
            try:
                result = convert_with_libreoffice(src, str(out_dir))
                # 本次是冷启动，顺手预热，下一次就快了
                start_worker()
                return result
            except ConvertError as exc:
                errors.append(str(exc))
                log.warning("LibreOffice 转换失败 %s: %s", src, exc)
        if IS_WINDOWS:
            try:
                return convert_with_office_com(src, str(out_dir))
            except ConvertError as exc:
                errors.append(str(exc))
        elif not errors:
            errors.append("未找到 LibreOffice，无法转换 Office 文档（macOS/Linux 请先安装 LibreOffice）")
        raise ConvertError("；".join(errors) or f"暂不支持 {ext} 格式")

    raise ConvertError(f"不支持的文件格式：{ext}")
