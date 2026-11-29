# -*- coding: utf-8 -*-
"""打印机管理器 - 任务表模型与进度条绘制"""
from __future__ import annotations

import time

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
)

STATUS_CN = {
    "queued": "排队中",
    "converting": "转换中",
    "printing": "打印中",
    "done": "已完成",
    "failed": "失败",
    "cancelled": "已取消",
}
STATUS_COLOR = {
    "queued": "#8b95a8",
    "converting": "#3b6fe0",
    "printing": "#3b6fe0",
    "done": "#12925b",
    "failed": "#d64545",
    "cancelled": "#a3adbd",
}
STATUS_BG = {
    "queued": "#f1f4f9",
    "converting": "#eaf1ff",
    "printing": "#eaf1ff",
    "done": "#e8f8ef",
    "failed": "#fdecec",
    "cancelled": "#f3f5f9",
}

COLUMNS = [
    ("#", "id", 40),
    ("提交时间", "time", 86),
    ("文件", "name", None),
    ("来源", "source", 78),
    ("打印机", "printer", 118),
    ("份数", "copies", 42),
    ("页数", "pages", 42),
    ("状态", "status", 68),
    ("进度", "progress", 76),
]


def _fmt_time(ts: float) -> str:
    if not ts:
        return "-"
    try:
        return time.strftime("%m-%d %H:%M", time.localtime(ts))
    except Exception:
        return "-"


class TaskTableModel(QAbstractTableModel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []
        self._index: dict[int, int] = {}

    # ---------------------------------------------------------- 基础
    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return COLUMNS[section][0]
        if role == Qt.TextAlignmentRole and orientation == Qt.Horizontal:
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        return None

    def job_at(self, row: int) -> dict | None:
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def job_by_id(self, job_id: int) -> dict | None:
        idx = self._index.get(job_id)
        return self._rows[idx] if idx is not None else None

    def jobs(self) -> list[dict]:
        return list(self._rows)

    # ---------------------------------------------------------- 数据
    def reset_rows(self, rows: list[dict]) -> None:
        self.beginResetModel()
        self._rows = list(rows)
        self._reindex()
        self.endResetModel()

    def _reindex(self) -> None:
        self._index = {r["id"]: i for i, r in enumerate(self._rows)}

    def upsert(self, rec: dict) -> None:
        job_id = rec["id"]
        idx = self._index.get(job_id)
        if idx is None:
            self.beginInsertRows(QModelIndex(), 0, 0)
            self._rows.insert(0, rec)
            self._reindex()
            self.endInsertRows()
            return
        self._rows[idx] = rec
        self.dataChanged.emit(self.index(idx, 0), self.index(idx, len(COLUMNS) - 1))

    def remove(self, job_id: int) -> None:
        idx = self._index.get(job_id)
        if idx is None:
            return
        self.beginRemoveRows(QModelIndex(), idx, idx)
        self._rows.pop(idx)
        self._reindex()
        self.endRemoveRows()

    # ---------------------------------------------------------- 展示
    def data(self, index: QModelIndex, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        rec = self._rows[index.row()]
        key = COLUMNS[index.column()][1]
        status = rec.get("status", "")

        if role == Qt.DisplayRole:
            if key == "id":
                return str(rec.get("id", ""))
            if key == "time":
                return _fmt_time(rec.get("created_at", 0))
            if key == "name":
                return rec.get("file_name", "")
            if key == "source":
                return "远程" if rec.get("source") == "remote" else "本机"
            if key == "printer":
                return rec.get("printer", "") or "-"
            if key == "copies":
                return str(rec.get("copies", 1))
            if key == "pages":
                tp = rec.get("total_pages") or 0
                return str(tp) if tp else "-"
            if key == "status":
                return STATUS_CN.get(status, status or "-")
            if key in ("progress", "name"):
                return ""  # 由代理绘制
            return ""

        if role == Qt.TextAlignmentRole:
            if key in ("id", "copies", "pages", "status", "progress"):
                return int(Qt.AlignCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)

        if role == Qt.ForegroundRole:
            if key == "status":
                return QBrush(QColor(STATUS_COLOR.get(status, "#4b5563")))
            if key == "source" and rec.get("source") == "remote":
                return QBrush(QColor("#6b47d6"))
            return QBrush(QColor("#334155"))

        if role == Qt.FontRole:
            if key == "status":
                f = QFont()
                f.setBold(True)
                return f
            return None

        if role == Qt.ToolTipRole:
            lines = [
                f"任务 #{rec.get('id')}  {rec.get('file_name')}",
                f"来源：{rec.get('source_ip') or '本机'}    时间：{_fmt_time(rec.get('created_at', 0))}",
                f"打印机：{rec.get('printer') or '-'}   份数：{rec.get('copies')}",
                f"状态：{STATUS_CN.get(status, status)}    {rec.get('message','')}",
                f"文件：{rec.get('src_path','')}",
            ]
            return "\n".join(lines)

        if role == Qt.UserRole:
            return rec
        return None

    def sort_by_id_desc(self) -> None:
        self.beginResetModel()
        self._rows.sort(key=lambda r: r.get("id", 0), reverse=True)
        self._reindex()
        self.endResetModel()


class ProgressDelegate(QStyledItemDelegate):
    """文件列（双行：文件名 + 说明）、状态列（胶囊）、进度列（进度条）"""

    def paint(self, painter: QPainter, option, index) -> None:
        key = COLUMNS[index.column()][1]
        if key not in ("status", "progress", "name"):
            super().paint(painter, option, index)
            return
        rec = index.data(Qt.UserRole) or {}
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        widget = opt.widget
        style = widget.style() if widget is not None else QApplication.style()
        painter.save()
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter, widget)
        painter.setRenderHint(QPainter.Antialiasing, True)

        if key == "name":
            rect = QRectF(option.rect).adjusted(8, 4, -8, -4)
            name = rec.get("file_name") or ""
            msg = rec.get("message") or ""
            status = rec.get("status", "")
            f = QFont(opt.font)
            f.setBold(status in ("printing", "converting"))
            painter.setFont(f)
            fm = painter.fontMetrics()
            painter.setPen(QPen(QColor("#1f2937")))
            painter.drawText(
                QRectF(rect.left(), rect.top(), rect.width(), 20),
                Qt.AlignLeft | Qt.AlignVCenter,
                fm.elidedText(name, Qt.ElideMiddle, int(rect.width())),
            )
            f2 = QFont(opt.font)
            f2.setPointSizeF(max(7.5, f2.pointSizeF() - 1.5))
            painter.setFont(f2)
            fm2 = painter.fontMetrics()
            color = "#d64545" if status == "failed" else (
                "#12925b" if status == "done" else "#8b95a8")
            painter.setPen(QPen(QColor(color)))
            painter.drawText(
                QRectF(rect.left(), rect.top() + 19, rect.width(), 16),
                Qt.AlignLeft | Qt.AlignVCenter,
                fm2.elidedText(msg, Qt.ElideRight, int(rect.width())),
            )
            painter.restore()
            return

        if key == "status":
            status = rec.get("status", "")
            text = STATUS_CN.get(status, status)
            rect = QRectF(option.rect).adjusted(8, 0, -8, 0)
            h = 20.0
            pill = QRectF(rect.center().x() - 30, rect.center().y() - h / 2, 60, h)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(STATUS_BG.get(status, "#f1f4f9")))
            painter.drawRoundedRect(pill, 9, 9)
            painter.setPen(QPen(QColor(STATUS_COLOR.get(status, "#4b5563"))))
            f = painter.font()
            f.setPointSizeF(max(8.0, f.pointSizeF() - 0.5))
            f.setBold(True)
            painter.setFont(f)
            painter.drawText(pill, Qt.AlignCenter, text)
            painter.restore()
            return

        if key == "progress":
            status = rec.get("status", "")
            pct = int(rec.get("progress", 0) or 0)
            if status == "queued":
                pct = 0
            elif status == "done":
                pct = 100
            rect = QRectF(option.rect).adjusted(8, 0, -8, 0)
            bar_h = 6.0
            text_w = 30.0
            painter.setPen(QPen(QColor("#8b95a8")))
            f = painter.font()
            f.setPointSizeF(max(7.5, f.pointSizeF() - 1.0))
            painter.setFont(f)
            painter.drawText(
                QRectF(rect.left(), rect.top(), text_w, rect.height()),
                Qt.AlignLeft | Qt.AlignVCenter, f"{pct}%",
            )
            track = QRectF(
                rect.left() + text_w + 4,
                rect.center().y() - bar_h / 2,
                max(10.0, rect.width() - text_w - 6),
                bar_h,
            )
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#eef1f7"))
            painter.drawRoundedRect(track, 3, 3)
            if pct > 0:
                fill = QRectF(track.left(), track.top(),
                              max(3.0, track.width() * pct / 100.0), bar_h)
                color = "#12925b" if status == "done" else (
                    "#d64545" if status in ("failed", "cancelled") else "#3b6fe0")
                painter.setBrush(QColor(color))
                painter.drawRoundedRect(fill, 3, 3)
            painter.restore()
            return

        painter.restore()
