# -*- coding: utf-8 -*-
"""打印机管理器 - 统一异常类型（各平台后端共用，便于引擎捕获）"""


class PrintError(RuntimeError):
    """打印失败（打印机不可用、命令报错、格式不支持等）"""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message

    def __str__(self) -> str:  # pragma: no cover - 便于日志
        return self.message


class PrintCancelled(PrintError):
    """用户取消了任务"""
