# -*- coding: utf-8 -*-
"""打印机管理器 - 跨平台小工具（打开文件 / 打开目录 / 路径处理）"""
from __future__ import annotations

import os
import subprocess
import sys


def open_path(path: str) -> bool:
    """用系统默认方式打开文件或文件夹（Windows/macOS/Linux）"""
    if not path:
        return False
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # noqa: S606
            return True
        if sys.platform == "darwin":
            subprocess.Popen(["open", path])
            return True
        subprocess.Popen(["xdg-open", path])
        return True
    except Exception:
        return False


def reveal_in_folder(path: str) -> bool:
    """在文件管理器中定位文件"""
    if not path or not os.path.exists(path):
        return False
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            return True
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
            return True
        return open_path(os.path.dirname(path))
    except Exception:
        return False
