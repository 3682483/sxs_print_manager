# -*- coding: utf-8 -*-
"""打印机管理器 - 全局配置与路径管理"""
from __future__ import annotations

import json
import os
import random
import string
import sys
from pathlib import Path

APP_NAME = "打印机管理器"
APP_ID = "SXS.PrintBridge"
APP_VERSION = "1.1.0"
APP_VENDOR = "SXS工作室"

# 允许远程接收并打印的格式
SUPPORTED_EXTS = [
    ".pdf",
    ".doc", ".docx", ".rtf", ".odt", ".wps",
    ".xls", ".xlsx", ".csv", ".ods", ".et",
    ".ppt", ".pptx", ".odp", ".dps",
    ".txt", ".log", ".md",
    ".html", ".htm",
    ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff",
]

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff"}
TEXT_EXTS = {".txt", ".log", ".md"}


def app_dir() -> Path:
    """程序所在目录（打包后为 exe 所在目录，便携化）"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_dir() -> Path:
    """只读资源目录（PyInstaller 解包目录）"""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base)
    return Path(__file__).resolve().parent.parent


def _writable(p: Path) -> bool:
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".write_test"
        probe.write_text("1", encoding="utf-8")
        probe.unlink()
        return True
    except Exception:
        return False


_DATA_DIR: Path | None = None


def _resolve_data_dir() -> Path:
    if sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / "PrinterManager"
        try:
            d.mkdir(parents=True, exist_ok=True)
            return d
        except Exception:
            return Path.home()
    if not sys.platform.startswith("win"):
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        d = Path(base) / "printer-manager"
        try:
            d.mkdir(parents=True, exist_ok=True)
            return d
        except Exception:
            return Path.home()

    d = app_dir() / "data"
    if _writable(d):
        return d
    fallback = Path(os.environ.get("APPDATA", str(Path.home()))) / "PrinterManager"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def data_dir() -> Path:
    """可写数据目录（进程内只解析一次，避免多线程下拿到不同结果）

    Windows：exe 同级 data（便携，整个文件夹可搬走）；不可写时退回 %APPDATA%
    macOS  ：~/Library/Application Support/PrinterManager
             （不能写进 .app 包内，否则破坏签名且升级即丢）
    Linux  ：$XDG_DATA_HOME/printer-manager 或 ~/.local/share/printer-manager
    """
    global _DATA_DIR
    if _DATA_DIR is None:
        _DATA_DIR = _resolve_data_dir()
    return _DATA_DIR


def rand_token(n: int = 6) -> str:
    alphabet = "ACDEFGHJKLMNPQRTUVWXY34679"
    return "".join(random.choice(alphabet) for _ in range(n))


def rand_agent_key() -> str:
    """智能体专用密钥，比上传口令更长的独立凭证"""
    alphabet = string.ascii_lowercase + string.digits
    return "sxs_" + "".join(random.choice(alphabet) for _ in range(32))


DEFAULTS: dict = {
    "port": 8899,
    "token": "",
    "agent_key": "",
    "public_url": "",
    "default_printer": "",
    "copies": 1,
    "dpi": 300,
    "margin_mm": 0.0,
    "auto_start_server": True,
    "prewarm_office": True,
    "keep_days": 30,
    "last_dir": "",
    "print_scale": "fit",       # fit / actual
    "window": None,
}


class Config:
    """轻量 JSON 配置"""

    def __init__(self) -> None:
        self.path = data_dir() / "config.json"
        self.data = dict(DEFAULTS)
        self.load()
        changed = False
        if not self.data.get("token"):
            self.data["token"] = rand_token()
            self.data["port"] = self._free_port(self.data.get("port", 8899))
            changed = True
        if not self.data.get("agent_key"):
            self.data["agent_key"] = rand_agent_key()
            changed = True
        if changed:
            self.save()

    # -- io -----------------------------------------------------------
    def load(self) -> None:
        try:
            if self.path.exists():
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    merged = dict(DEFAULTS)
                    merged.update(raw)
                    self.data = merged
        except Exception:
            pass

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception:
            pass

    # -- access -------------------------------------------------------
    def get(self, key: str, default=None):
        return self.data.get(key, DEFAULTS.get(key, default))

    def set(self, key: str, value, autosave: bool = True) -> None:
        self.data[key] = value
        if autosave:
            self.save()

    @property
    def inbox_dir(self) -> Path:
        d = data_dir() / "inbox"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def temp_dir(self) -> Path:
        d = data_dir() / "temp"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def db_path(self) -> Path:
        return data_dir() / "tasks.db"

    @property
    def log_path(self) -> Path:
        return data_dir() / "app.log"

    @staticmethod
    def _free_port(start: int) -> int:
        import socket

        for p in range(int(start), int(start) + 40):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind(("0.0.0.0", p))
                    return p
                except OSError:
                    continue
        return int(start)


CONFIG = Config()
