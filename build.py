# -*- coding: utf-8 -*-
"""打包为单文件 EXE（无需目标机器安装 Python）

用法：  python build.py
产物：  build_out/打印机管理器.exe
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

# Windows 上 stdout 被重定向到管道时默认用本地代码页（cp1252/cp936），
# 打印中文或 emoji 会直接抛 UnicodeEncodeError。CI 里没有 PYTHONUTF8=1，
# 所以这里强制切到 UTF-8，别依赖运行环境。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent
APP_NAME = "打印机管理器"
DIST = ROOT / "build_out"
ICON = ROOT / "assets" / "app.ico"

EXCLUDES = [
    "tkinter", "matplotlib", "numpy", "scipy", "pandas", "notebook",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DAnimation", "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic", "PySide6.Qt3DExtras", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtQuick", "PySide6.QtQml",
    "PySide6.QtQuickWidgets", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSql",
    "PySide6.QtTest", "PySide6.QtBluetooth", "PySide6.QtSerialPort", "PySide6.QtNfc",
    "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtScxml", "PySide6.QtSensors",
    "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech", "PySide6.QtWebChannel",
    "PySide6.QtWebSockets", "PySide6.QtRemoteObjects", "PySide6.QtStateMachine",
    "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtUiTools",
    "pygame", "IPython", "pytest", "setuptools._distutils",
]

HIDDEN = [
    "win32print", "win32ui", "win32con", "win32api", "win32timezone",
    "win32com", "win32com.client", "pythoncom", "pywintypes",
    "pymupdf", "fitz", "qrcode", "PIL._tkinter_finder",
    "werkzeug.serving", "flask", "jinja2", "click", "itsdangerous",
    "markupsafe", "blinker", "sqlite3", "email.mime.text",
    # 后端是运行时按平台分派的，显式声明避免被裁掉
    "app.core.backend", "app.core.win_backend", "app.core.cups",
    "app.core.errors", "app.core.sysutil", "app.core.render", "app.core.printers",
]


def main() -> int:
    print(f"Python {sys.version.split()[0]} @ {sys.platform}")
    print(f"项目目录：{ROOT}")
    if not ICON.exists():
        subprocess.check_call([sys.executable, str(ROOT / "assets" / "gen_icon.py")])

    DIST.mkdir(parents=True, exist_ok=True)
    old_exe = DIST / f"{APP_NAME}.exe"
    if old_exe.exists():
        try:
            old_exe.unlink()  # 只删旧产物，避免触发批量删除保护
        except Exception:
            pass

    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", APP_NAME,
        "--icon", str(ICON),
        "--distpath", str(DIST),
        "--workpath", str(ROOT / "build_tmp"),
        "--specpath", str(ROOT / "build_tmp"),
        "--paths", str(ROOT),
        # 技能包要随 exe 一起走：智能体下载时从 _MEIPASS/skill 读
        "--add-data", f"{ROOT / 'skill'}{os.pathsep}skill",
    ]
    for m in HIDDEN:
        args += ["--hidden-import", m]
    for m in EXCLUDES:
        args += ["--exclude-module", m]

    # 若本机装了 LibreOffice，不打包（体积过大），运行时自动探测
    args.append(str(ROOT / "run.py"))
    print("执行 PyInstaller 打包 …")

    log_path = ROOT / "build_tmp" / "pyinstaller.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "w", encoding="utf-8", errors="replace") as logf:
        code = subprocess.call(args, stdout=logf, stderr=subprocess.STDOUT)
    if code != 0:
        print(f"打包失败，退出码 {code}。PyInstaller 输出尾部：")
        try:
            tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-60:]
            print("\n".join(tail))
        except Exception:
            pass
        return code

    exe = DIST / f"{APP_NAME}.exe"
    if exe.exists():
        size = exe.stat().st_size / 1048576
        print(f"\n✅ 打包完成：{exe}\n   体积：{size:.1f} MB")
        # 附带使用说明 / 打包说明
        for doc in ("使用说明.txt", "打包说明.txt"):
            src_doc = ROOT / doc
            if src_doc.exists():
                try:
                    shutil.copy2(src_doc, DIST / doc)
                except Exception:
                    pass
    else:
        print("未找到产物：", exe)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
