# -*- coding: utf-8 -*-
"""打印机管理器 - 打包入口

包含崩溃日志钩子：打包成 windowed 程序后没有控制台，任何未捕获异常
都会写入 data/crash.log，便于排查。
"""
import multiprocessing
import os
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

_CRASH_STREAM = None


def _crash_path() -> Path:
    try:
        from app.config import data_dir

        return data_dir() / "crash.log"
    except Exception:
        return Path(tempfile.gettempdir()) / "printer_manager_crash.log"


def _install_crash_hooks() -> None:
    global _CRASH_STREAM
    try:
        stream = open(_crash_path(), "a", encoding="utf-8", buffering=1)
    except Exception:
        return
    _CRASH_STREAM = stream

    try:
        import faulthandler

        faulthandler.enable(file=stream, all_threads=True)
    except Exception:
        pass

    def _write(title: str, text: str) -> None:
        try:
            stream.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} {title} ===\n{text}\n")
            stream.flush()
        except Exception:
            pass

    def excepthook(exc_type, exc, tb):
        _write("未捕获异常", "".join(traceback.format_exception(exc_type, exc, tb)))

    def thread_hook(args):
        if args.exc_type is SystemExit:
            return
        _write(
            f"线程异常 {args.thread.name if args.thread else ''}",
            "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)),
        )

    sys.excepthook = excepthook
    threading.excepthook = thread_hook


def main() -> int:
    _install_crash_hooks()
    try:
        from app.ui.main_window import run_app

        return run_app()
    except Exception:
        if _CRASH_STREAM:
            _CRASH_STREAM.write(
                f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} 启动失败 ===\n"
                + traceback.format_exc() + "\n"
            )
            _CRASH_STREAM.flush()
        raise


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
