# -*- coding: utf-8 -*-
"""打印机管理器 - 主窗口"""
from __future__ import annotations

import io
import json
import logging
import os
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction, QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter,
    QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
    QStatusBar, QTabWidget, QTableView, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from ..config import APP_NAME, APP_VENDOR, APP_VERSION, CONFIG, SUPPORTED_EXTS, data_dir
from ..core import backend as printers, convert
from ..core import skill_doc, sysutil
from ..core.engine import STATUS_TEXT, PrintEngine
from ..core.server import RemoteServer, local_ips
from .style import QSS
from .task_model import COLUMNS, STATUS_CN, ProgressDelegate, TaskTableModel

log = logging.getLogger(__name__)


# ------------------------------------------------------------------ 日志桥
class LogBridge(QObject):
    message = Signal(str, str)


LOG_BRIDGE = LogBridge()


class UiLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            LOG_BRIDGE.message.emit(record.levelname, self.format(record))
        except Exception:
            pass


# ------------------------------------------------------------------ 图标
def make_icon(size: int = 256) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)

    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0, QColor("#3b6fe0"))
    grad.setColorAt(1, QColor("#6b47d6"))
    p.setBrush(QBrush(grad))
    p.setPen(Qt.NoPen)
    r = size * 0.22
    p.drawRoundedRect(0, 0, size, size, r, r)

    w = size * 0.52
    h = size * 0.30
    x = (size - w) / 2
    y = size * 0.36
    p.setBrush(QColor("#ffffff"))
    p.drawRoundedRect(int(x), int(y), int(w), int(h), size * 0.04, size * 0.04)
    # 出纸
    pw = w * 0.74
    px = (size - pw) / 2
    p.setBrush(QColor("#ffffff"))
    p.drawRoundedRect(int(px), int(size * 0.26), int(pw), int(h * 0.62),
                      size * 0.02, size * 0.02)
    p.setBrush(QColor("#3b6fe0"))
    p.drawRoundedRect(int(x + w * 0.10), int(y + h * 0.62), int(w * 0.80), int(h * 0.95),
                      size * 0.02, size * 0.02)
    p.setBrush(QColor("#ffffff"))
    for i in range(3):
        ly = y + h * 0.74 + i * size * 0.045
        p.drawRoundedRect(int(x + w * 0.20), int(ly), int(w * 0.60), max(2, int(size * 0.014)), 2, 2)
    p.end()
    return QIcon(pm)


# ------------------------------------------------------------------ 设置对话框
class SettingsDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setMinimumWidth(380)
        form = QFormLayout(self)
        form.setContentsMargins(18, 18, 18, 12)
        form.setSpacing(10)

        self.port = QSpinBox()
        self.port.setRange(1024, 65535)
        self.port.setValue(int(CONFIG.get("port", 8899)))

        self.dpi = QComboBox()
        for d in (150, 200, 300, 400, 600):
            self.dpi.addItem(f"{d} dpi", d)
        cur_dpi = int(CONFIG.get("dpi", 300))
        idx = self.dpi.findData(cur_dpi)
        self.dpi.setCurrentIndex(idx if idx >= 0 else 2)

        self.scale = QComboBox()
        self.scale.addItem("适应纸张（推荐）", "fit")
        self.scale.addItem("按实际大小", "actual")
        idx = self.scale.findData(CONFIG.get("print_scale", "fit"))
        self.scale.setCurrentIndex(max(0, idx))

        self.margin = QSpinBox()
        self.margin.setRange(0, 30)
        self.margin.setSuffix(" mm")
        self.margin.setValue(int(float(CONFIG.get("margin_mm", 0) or 0)))

        self.keep = QSpinBox()
        self.keep.setRange(0, 365)
        self.keep.setSuffix(" 天")
        self.keep.setValue(int(CONFIG.get("keep_days", 30)))

        self.autostart = QCheckBox("启动程序时自动开启远程接收")
        self.autostart.setChecked(bool(CONFIG.get("auto_start_server", True)))

        form.addRow("服务端口", self.port)
        # 精度/边距只在 Windows 的 GDI 光栅化路径下生效；mac/Linux 直接投递 PDF
        self._is_windows = getattr(printers, "BACKEND_NAME", "") == "windows"
        if self._is_windows:
            form.addRow("打印精度", self.dpi)
        form.addRow("缩放方式", self.scale)
        if self._is_windows:
            form.addRow("页面边距", self.margin)
        form.addRow("记录保留", self.keep)
        form.addRow("", self.autostart)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("保存")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def values(self) -> dict:
        return {
            "port": self.port.value(),
            "dpi": self.dpi.currentData(),
            "print_scale": self.scale.currentData(),
            "margin_mm": float(self.margin.value()),
            "keep_days": self.keep.value(),
            "auto_start_server": self.autostart.isChecked(),
        }


# ------------------------------------------------------------------ 主窗口
class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.setWindowIcon(make_icon())
        self.setMinimumSize(1120, 720)
        self.setAcceptDrops(True)

        self.engine = PrintEngine(self)
        self.server = RemoteServer(self.engine)
        self.model = TaskTableModel(self)

        self._spooler_rows: list[dict] = []
        self._build_ui()
        self._wire()
        self._restore_geometry()

        self.engine.start()
        self.refresh_printers()
        self.update_server_panel()
        self._prewarm_office()

        self.timer_spooler = QTimer(self)
        self.timer_spooler.timeout.connect(self.refresh_spooler)
        self.timer_spooler.start(2500)
        self.timer_ui = QTimer(self)
        self.timer_ui.timeout.connect(self._tick)
        self.timer_ui.start(1000)

        self._load_history()
        self.engine.cleanup_temp()
        if CONFIG.get("auto_start_server", True):
            QTimer.singleShot(350, self.toggle_server_on)
        log.info("%s v%s 已启动，数据目录：%s", APP_NAME, APP_VERSION, data_dir())

    # ------------------------------------------------------------ 构建界面
    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 顶部
        header = QFrame(objectName="header")
        header.setFixedHeight(70)
        h = QHBoxLayout(header)
        h.setContentsMargins(20, 10, 20, 10)
        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        title = QLabel(APP_NAME, objectName="appTitle")
        sub = QLabel(f"{APP_VENDOR} · 本机打印 + 远程接收", objectName="appSub")
        tbox.addWidget(title)
        tbox.addWidget(sub)
        h.addLayout(tbox)
        h.addStretch(1)
        self.pill_server = QLabel("服务未启动", objectName="pill")
        self.pill_queue = QLabel("队列空闲", objectName="pill")
        h.addWidget(self.pill_server)
        h.addSpacing(8)
        h.addWidget(self.pill_queue)
        h.addSpacing(6)
        btn_about = QPushButton("关于")
        btn_about.setObjectName("ghost")
        btn_about.setStyleSheet("color:#ffffff;background:rgba(255,255,255,0.14);"
                                "border:1px solid rgba(255,255,255,0.3);")
        btn_about.clicked.connect(self.show_about)
        h.addWidget(btn_about)
        outer.addWidget(header)

        body = QWidget()
        bl = QHBoxLayout(body)
        bl.setContentsMargins(14, 14, 14, 10)
        bl.setSpacing(12)
        bl.addWidget(self._build_left_panel())
        bl.addWidget(self._build_right_panel(), 1)
        outer.addWidget(body, 1)

        sb = QStatusBar()
        self.setStatusBar(sb)
        self.lbl_status = QLabel("就绪")
        sb.addWidget(self.lbl_status, 1)
        self.lbl_ver = QLabel(f"v{APP_VERSION}")
        sb.addPermanentWidget(self.lbl_ver)

    def _card(self, title: str, obj_name: str = "card") -> tuple[QFrame, QVBoxLayout]:
        card = QFrame(objectName=obj_name)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(9)
        if title:
            t = QLabel(title, objectName="cardTitle")
            lay.addWidget(t)
        return card, lay

    def _build_left_panel(self) -> QWidget:
        panel = QWidget()
        panel.setFixedWidth(342)
        v = QVBoxLayout(panel)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)

        # ---- 打印机
        card, lay = self._card("打印机")
        row = QHBoxLayout()
        row.setSpacing(6)
        self.combo_printer = QComboBox()
        self.combo_printer.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo_printer.setMinimumContentsLength(16)
        row.addWidget(self.combo_printer, 1)
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.setFixedWidth(52)
        row.addWidget(self.btn_refresh)
        lay.addLayout(row)

        self.lbl_printer_info = QLabel("—", objectName="hint")
        self.lbl_printer_info.setWordWrap(True)
        lay.addWidget(self.lbl_printer_info)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.btn_default = QPushButton("设为默认")
        self.btn_test = QPushButton("打印测试页")
        row2.addWidget(self.btn_default)
        row2.addWidget(self.btn_test)
        lay.addLayout(row2)
        v.addWidget(card)

        # ---- 远程接收
        card2, lay2 = self._card("远程接收（手机 / 浏览器上传）")
        self.btn_server = QPushButton("启动服务", objectName="primary")
        lay2.addWidget(self.btn_server)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        grid.addWidget(QLabel("访问地址", objectName="hint"), 0, 0)
        addr_row = QWidget()
        ar = QHBoxLayout(addr_row)
        ar.setContentsMargins(0, 0, 0, 0)
        ar.setSpacing(4)
        self.combo_ip = QComboBox()
        self.combo_ip.setVisible(False)
        self.combo_ip.setMinimumWidth(120)
        self.lbl_addr = QLabel("—", objectName="addr")
        self.lbl_addr.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_addr.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        ar.addWidget(self.combo_ip)
        ar.addWidget(self.lbl_addr, 1)
        grid.addWidget(addr_row, 0, 1)

        grid.addWidget(QLabel("访问口令", objectName="hint"), 1, 0)
        trow = QHBoxLayout()
        trow.setSpacing(6)
        self.lbl_token = QLabel(CONFIG.get("token", ""), objectName="token")
        self.lbl_token.setTextInteractionFlags(Qt.TextSelectableByMouse)
        trow.addWidget(self.lbl_token)
        trow.addStretch(1)
        self.btn_new_token = QPushButton("重置")
        self.btn_new_token.setObjectName("ghost")
        self.btn_new_token.setFixedWidth(48)
        trow.addWidget(self.btn_new_token)
        grid.addLayout(trow, 1, 1)
        lay2.addLayout(grid)

        self.qr_label = QLabel()
        self.qr_label.setFixedSize(136, 136)
        self.qr_label.setAlignment(Qt.AlignCenter)
        self.qr_label.setStyleSheet("background:#fbfcff;border:1px solid #e8ecf5;border-radius:10px;")
        self.qr_label.setToolTip("扫码在手机上打开上传页面")
        qr_row = QHBoxLayout()
        qr_row.addStretch(1)
        qr_row.addWidget(self.qr_label)
        qr_row.addStretch(1)
        lay2.addLayout(qr_row)

        row3 = QHBoxLayout()
        row3.setSpacing(6)
        self.btn_copy = QPushButton("复制链接")
        self.btn_open_web = QPushButton("打开网页")
        self.btn_ai_tab = QPushButton("AI 接入")
        self.btn_ai_tab.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        row3.addWidget(self.btn_copy)
        row3.addWidget(self.btn_open_web)
        row3.addWidget(self.btn_ai_tab)
        lay2.addLayout(row3)

        self.lbl_server_hint = QLabel("同一局域网内的手机/电脑可直接访问；首次使用需在防火墙放行该端口。")
        self.lbl_server_hint.setObjectName("hint")
        self.lbl_server_hint.setWordWrap(True)
        lay2.addWidget(self.lbl_server_hint)
        v.addWidget(card2)
        v.addStretch(1)

        btn_settings = QPushButton("高级设置")
        btn_settings.clicked.connect(self.open_settings)
        v.addWidget(btn_settings)
        return panel

    def _build_right_panel(self) -> QWidget:
        wrap = QWidget()
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)

        # 工具条
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.btn_add = QPushButton("＋ 添加文件")
        self.btn_add.setObjectName("primary")
        self.btn_add.setFixedHeight(32)
        bar.addWidget(self.btn_add)
        bar.addWidget(QLabel("份数", objectName="hint"))
        self.spin_copies = QSpinBox()
        self.spin_copies.setRange(1, 99)
        self.spin_copies.setValue(int(CONFIG.get("copies", 1)))
        self.spin_copies.setFixedSize(64, 32)
        bar.addWidget(self.spin_copies)
        bar.addWidget(QLabel("页码", objectName="hint"))
        self.edit_pages = QLineEdit()
        self.edit_pages.setPlaceholderText("全部（如 1-3,5）")
        self.edit_pages.setFixedSize(136, 32)
        bar.addWidget(self.edit_pages)
        bar.addStretch(1)
        self.btn_clear = QPushButton("清理已结束")
        self.btn_clear.setFixedHeight(32)
        bar.addWidget(self.btn_clear)
        self.btn_folder = QPushButton("数据目录")
        self.btn_folder.setFixedHeight(32)
        bar.addWidget(self.btn_folder)
        v.addLayout(bar)

        # 页签
        self.tabs = QTabWidget()
        # 任务表
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setItemDelegate(ProgressDelegate(self.table))
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideRight)
        hh = self.table.horizontalHeader()
        hh.setHighlightSections(False)
        hh.setMinimumSectionSize(40)
        widths = [40, 96, None, 78, 118, 42, 42, 70, 76]
        for i, w in enumerate(widths):
            if w is None:
                hh.setSectionResizeMode(i, QHeaderView.Stretch)
            else:
                hh.setSectionResizeMode(i, QHeaderView.Interactive)
                self.table.setColumnWidth(i, w)
        self.tabs.addTab(self.table, "任务列表")

        # 打印机队列
        qwrap = QWidget()
        qv = QVBoxLayout(qwrap)
        qv.setContentsMargins(0, 8, 0, 0)
        qv.setSpacing(8)
        qbar = QHBoxLayout()
        qbar.setSpacing(6)
        qbar.addWidget(QLabel("系统打印队列（真实排队情况）", objectName="hint"))
        qbar.addStretch(1)
        self.btn_q_pause = QPushButton("暂停作业")
        self.btn_q_resume = QPushButton("继续作业")
        self.btn_q_cancel = QPushButton("取消作业")
        self.btn_q_purge = QPushButton("清空队列")
        for b in (self.btn_q_pause, self.btn_q_resume, self.btn_q_cancel):
            qbar.addWidget(b)
        qbar.addWidget(self.btn_q_purge)
        qv.addLayout(qbar)
        self.qtable = QTableWidget(0, 7)
        self.qtable.setHorizontalHeaderLabels(
            ["作业", "文档名", "用户", "状态", "页数", "大小", "提交时间"]
        )
        self.qtable.verticalHeader().setVisible(False)
        self.qtable.verticalHeader().setDefaultSectionSize(32)
        self.qtable.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.qtable.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.qtable.setShowGrid(False)
        self.qtable.setAlternatingRowColors(True)
        qh = self.qtable.horizontalHeader()
        qh.setStretchLastSection(False)
        qh.setSectionResizeMode(1, QHeaderView.Stretch)
        for i, w in enumerate([60, 0, 100, 110, 70, 90, 140]):
            if i != 1:
                self.qtable.setColumnWidth(i, w)
        qv.addWidget(self.qtable, 1)
        self.tabs.addTab(qwrap, "打印机队列")
        self.tabs.addTab(self._build_ai_tab(), "AI 接入")
        v.addWidget(self.tabs, 1)

        # 日志
        logcard, ll = self._card("运行日志")
        self.log_card = logcard
        self.log_view = QPlainTextEdit(objectName="log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(800)
        self.log_view.setFixedHeight(112)
        ll.addWidget(self.log_view)
        lb = QHBoxLayout()
        lb.addStretch(1)
        btn_clear_log = QPushButton("清空")
        btn_clear_log.setObjectName("ghost")
        btn_clear_log.clicked.connect(self.log_view.clear)
        lb.addWidget(btn_clear_log)
        ll.addLayout(lb)
        v.addWidget(logcard)
        return wrap

    # ------------------------------------------------------------ AI 接入页
    def _build_ai_tab(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 8, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        iv = QVBoxLayout(inner)
        iv.setContentsMargins(0, 0, 18, 0)
        iv.setSpacing(10)

        intro = QLabel(
            "把下面的<b>密钥</b>和<b>技能包</b>交给任意智能体（Claude、ChatGPT、WorkBuddy…），"
            "它就能自己把文件传过来打印，打完还会收到结果通知。"
        )
        intro.setWordWrap(True)
        intro.setObjectName("hint")
        iv.addWidget(intro)

        # ① 连接信息：地址 + 密钥
        card1, l1 = self._card("① 连接信息")
        self.ai_public = QLabel("—", objectName="addr")
        self.ai_public.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.ai_public.setWordWrap(True)
        l1.addWidget(self.ai_public)

        prow = QHBoxLayout()
        prow.setSpacing(6)
        self.edit_public = QLineEdit(str(CONFIG.get("public_url", "") or ""))
        self.edit_public.setPlaceholderText("有公网/内网穿透就填这里，如 https://print.example.com")
        self.btn_public = QPushButton("保存")
        self.btn_public.setFixedWidth(56)
        self.btn_public.clicked.connect(self.save_public_url)
        prow.addWidget(self.edit_public, 1)
        prow.addWidget(self.btn_public)
        l1.addLayout(prow)

        self.ai_lan = QLabel("—", objectName="hint")
        self.ai_lan.setWordWrap(True)
        self.ai_lan.setTextInteractionFlags(Qt.TextSelectableByMouse)
        l1.addWidget(self.ai_lan)

        krow = QHBoxLayout()
        krow.setSpacing(6)
        krow.addWidget(QLabel("AI 密钥", objectName="hint"))
        self.ai_key = QLabel(CONFIG.get("agent_key", ""), objectName="token")
        self.ai_key.setTextInteractionFlags(Qt.TextSelectableByMouse)
        krow.addWidget(self.ai_key, 1)
        btn_copy_key = QPushButton("复制")
        btn_copy_key.setFixedWidth(52)
        btn_reset_key = QPushButton("重置")
        btn_reset_key.setFixedWidth(52)
        btn_reset_key.setObjectName("danger")
        btn_copy_key.clicked.connect(self.copy_agent_key)
        btn_reset_key.clicked.connect(self.reset_agent_key)
        krow.addWidget(btn_copy_key)
        krow.addWidget(btn_reset_key)
        l1.addLayout(krow)

        tip1 = QLabel("地址留空 → 用局域网地址（同一网络可用）；填公网地址 → Skill、二维码、回调都换成它。"
                      "密钥只能提交打印，看不到你的文件，重置后旧密钥立即失效。")
        tip1.setObjectName("hint")
        tip1.setWordWrap(True)
        l1.addWidget(tip1)
        iv.addWidget(card1)

        # ② 技能包
        card2, l2 = self._card("② 技能包（给智能体）")
        brow = QHBoxLayout()
        brow.setSpacing(6)
        btn_zip = QPushButton("下载 Skill 包")
        btn_zip.setObjectName("primary")
        btn_prompt = QPushButton("复制安装指令")
        btn_doc = QPushButton("接口文档")
        btn_zip.clicked.connect(self.download_skill_package)
        btn_prompt.clicked.connect(self.copy_install_prompt)
        btn_doc.clicked.connect(self.open_skill_docs)
        brow.addWidget(btn_zip)
        brow.addWidget(btn_prompt)
        brow.addWidget(btn_doc)
        brow.addStretch(1)
        btn_test = QPushButton("自检")
        btn_test.setObjectName("ghost")
        btn_test.clicked.connect(self.test_agent_api)
        brow.addWidget(btn_test)
        l2.addLayout(brow)
        tip2 = QLabel("「下载 Skill 包」得到一个 zip（里面已填好地址和密钥），解压到智能体的技能目录即可；"
                      "「复制安装指令」是把整份说明书贴进对话，任何聊天机器人都能用。")
        tip2.setObjectName("hint")
        tip2.setWordWrap(True)
        l2.addWidget(tip2)
        iv.addWidget(card2)

        # ③ 流程
        card3, l3 = self._card("③ 它和智能体怎么配合")
        steps = QLabel(
            "1. 智能体先 GET /api/agent/info 自检（带密钥），拿到打印机列表\n"
            "2. 它把文件 POST 到 /api/agent/print，任务立刻出现在「任务列表」\n"
            "3. 本机转换格式 → 送打印机，进度实时显示\n"
            "4. 结果通知：默认轮询 /api/agent/job/<id>?wait=25；提交时给了 notify_url 的，"
            "打完由本机 POST 回调\n"
            "5. 智能体回你「已发送到 XX 打印机，共 N 页」；失败则转述原因"
        )
        steps.setWordWrap(True)
        steps.setObjectName("hint")
        l3.addWidget(steps)
        iv.addWidget(card3)

        iv.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        return page

    def update_ai_panel(self) -> None:
        base = self.server.base_url()
        public = str(CONFIG.get("public_url", "") or "").strip()
        self.ai_public.setText(f"当前对外地址：{base}")
        ips = local_ips() or ["127.0.0.1"]
        lan = f"http://{self.combo_ip.currentData() or ips[0]}:{self.server.port}/"
        self.ai_lan.setText(
            ("外网地址生效中 · 局域网：" if public else "局域网：") + lan
        )
        self.ai_key.setText(CONFIG.get("agent_key", ""))
        if self.edit_public.text().strip() != public:
            self.edit_public.setText(public)

    def save_public_url(self) -> None:
        raw = self.edit_public.text().strip()
        if raw and not raw.lower().startswith(("http://", "https://")):
            QMessageBox.warning(self, "地址格式不对", "公网地址要以 http:// 或 https:// 开头。")
            return
        CONFIG.set("public_url", raw.rstrip("/"))
        self.update_server_panel()
        self.update_ai_panel()
        self.toast("已保存对外地址" if raw else "已清空，改回局域网地址")

    def copy_agent_key(self) -> None:
        key = CONFIG.get("agent_key", "")
        QApplication.clipboard().setText(key)
        self.toast("AI 密钥已复制到剪贴板")

    def reset_agent_key(self) -> None:
        if QMessageBox.question(self, "重置 AI 密钥",
                                "重置后旧密钥立即失效，已经装好的智能体需要重新配置。继续？") != QMessageBox.Yes:
            return
        from ..config import rand_agent_key

        CONFIG.set("agent_key", rand_agent_key())
        self.update_ai_panel()
        self.toast("AI 密钥已重置")

    def _agent_base(self) -> str:
        return self.server.base_url()

    def download_skill_package(self) -> None:
        base = self._agent_base()
        key = CONFIG.get("agent_key", "")
        path, _ = QFileDialog.getSaveFileName(
            self, "保存 Skill 包", str(Path.home() / "sxs-print-skill.zip"), "ZIP (*.zip)"
        )
        if not path:
            return
        try:
            data = skill_doc.package_zip(base, key)
            Path(path).write_bytes(data)
            self.toast(f"已保存：{path}（{len(data) // 1024} KB）")
            sysutil.open_path(str(Path(path).parent))
        except Exception as exc:
            QMessageBox.critical(self, "保存失败", str(exc))

    def copy_install_prompt(self) -> None:
        base = self._agent_base()
        key = CONFIG.get("agent_key", "")
        text = (
            "请把下面这份技能装进你的技能库，之后我让你打印文件时按它执行。\n\n"
            "=== 运行参数 ===\n"
            f"BASE_URL = {base}\n"
            f"AGENT_KEY = {key}\n\n"
            "=== SKILL.md ===\n"
            f"{skill_doc.skill_md(base, key)}\n"
        )
        QApplication.clipboard().setText(text)
        self.toast("安装指令已复制，直接粘贴给智能体即可")

    def open_skill_docs(self) -> None:
        if not self.server.running:
            QMessageBox.information(self, "提示", "请先点「启动服务」，再打开接口文档。")
            return
        url = f"{self._agent_base()}skill/install.md?key={CONFIG.get('agent_key', '')}"
        webbrowser.open(url)

    def test_agent_api(self) -> None:
        if not self.server.running:
            QMessageBox.information(self, "提示", "请先点「启动服务」。")
            return
        base = self._agent_base()
        key = CONFIG.get("agent_key", "")
        try:
            req = urllib.request.Request(
                base + "api/agent/info", headers={"X-Agent-Key": key, "User-Agent": "pm-selftest"}
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            QMessageBox.critical(self, "自检失败", f"{exc}\n\n地址：{base}")
            return
        names = "、".join(p["name"] for p in data.get("printers", [])) or "（无）"
        QMessageBox.information(
            self, "自检通过",
            f"地址：{base}\n默认打印机：{data.get('default_printer') or '未设置'}\n"
            f"可用打印机：{names}\n文件上限：{data.get('max_upload_mb')} MB",
        )

    # ------------------------------------------------------------ 事件绑定
    def _wire(self) -> None:
        self.btn_refresh.clicked.connect(lambda: self.refresh_printers(True))
        self.combo_printer.currentIndexChanged.connect(self.on_printer_changed)
        self.btn_default.clicked.connect(self.set_default_printer)
        self.btn_test.clicked.connect(self.print_test_page)
        self.btn_add.clicked.connect(self.pick_files)
        self.btn_server.clicked.connect(self.toggle_server)
        self.btn_copy.clicked.connect(self.copy_link)
        self.btn_open_web.clicked.connect(self.open_web)
        self.btn_new_token.clicked.connect(self.regenerate_token)
        self.btn_clear.clicked.connect(self.clear_finished)
        self.btn_folder.clicked.connect(self.open_data_dir)
        self.combo_ip.currentIndexChanged.connect(lambda _i: self.update_server_panel())
        self.spin_copies.valueChanged.connect(lambda v: CONFIG.set("copies", int(v)))
        self.table.customContextMenuRequested.connect(self.show_task_menu)
        self.table.doubleClicked.connect(self.open_selected_file)
        self.btn_q_pause.clicked.connect(lambda: self.queue_control("pause"))
        self.btn_q_resume.clicked.connect(lambda: self.queue_control("resume"))
        self.btn_q_cancel.clicked.connect(lambda: self.queue_control("cancel"))
        self.btn_q_purge.clicked.connect(self.purge_queue)
        self.tabs.currentChanged.connect(lambda i: self.refresh_spooler() if i == 1 else None)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        self.engine.jobAdded.connect(self.on_job_changed)
        self.engine.jobUpdated.connect(self.on_job_changed)
        self.engine.logMessage.connect(lambda lv, tx: self.append_log(lv, tx))
        self.engine.busyChanged.connect(self.on_busy)
        LOG_BRIDGE.message.connect(self.append_log)

    def _on_tab_changed(self, idx: int) -> None:
        """AI 接入页需要更多纵向空间，把日志区先收起来"""
        try:
            self.log_card.setVisible(idx != 2)
        except Exception:
            pass

    # ------------------------------------------------------------ 打印机
    def refresh_printers(self, manual: bool = False) -> None:
        cur = self.combo_printer.currentData()
        wanted = CONFIG.get("default_printer") or ""
        items = printers.list_printers()
        self.combo_printer.blockSignals(True)
        self.combo_printer.clear()
        for p in items:
            label = p["name"]
            if p["virtual"]:
                label += "（虚拟）"
            self.combo_printer.addItem(label, p["name"])
        target = cur or wanted
        idx = self.combo_printer.findData(target)
        if idx < 0 and items:
            idx = next((i for i, p in enumerate(items) if p["is_default"]), 0)
        if idx >= 0:
            self.combo_printer.setCurrentIndex(idx)
        self.combo_printer.blockSignals(False)
        self._all_printers = items
        self.on_printer_changed()
        if manual:
            self.toast(f"已刷新，发现 {len(items)} 台打印机")

    def current_printer(self) -> str:
        return self.combo_printer.currentData() or CONFIG.get("default_printer") or ""

    def on_printer_changed(self, *_a) -> None:
        name = self.current_printer()
        self._printer_parts: list[str] = []
        if not name:
            self._printer_parts = ["未检测到可用打印机"]
        else:
            CONFIG.set("default_printer", name)
            info = next((p for p in getattr(self, "_all_printers", []) if p["name"] == name), None)
            if info:
                self._printer_parts.append(f"状态：{info['status_text']}")
                if info["driver"]:
                    self._printer_parts.append(f"驱动：{info['driver']}")
                if info["port"]:
                    self._printer_parts.append(f"端口：{info['port']}")
                if info["virtual"]:
                    self._printer_parts.append("提示：虚拟打印机不会真正出纸")
        self._render_printer_info()
        self.refresh_spooler()

    def _render_printer_info(self) -> None:
        wid = max(220, self.lbl_printer_info.width() - 6)
        fm = self.lbl_printer_info.fontMetrics()
        lines = [fm.elidedText(t, Qt.ElideMiddle, wid) for t in getattr(self, "_printer_parts", [])]
        if self._spooler_rows:
            lines.append(f"打印队列：{len(self._spooler_rows)} 个作业")
        self.lbl_printer_info.setText("\n".join(lines))

    def set_default_printer(self) -> None:
        name = self.current_printer()
        if not name:
            return
        if printers.set_default_printer(name):
            CONFIG.set("default_printer", name)
            self.refresh_printers()
            self.toast(f"已将「{name}」设为系统默认打印机")
        else:
            QMessageBox.warning(self, "设置失败", "无法设置默认打印机，请检查权限。")

    def print_test_page(self) -> None:
        name = self.current_printer()
        if not name:
            QMessageBox.warning(self, "提示", "请先选择打印机。")
            return
        try:
            import fitz

            doc = fitz.open()
            page = doc.new_page(width=595, height=842)
            page.draw_rect(fitz.Rect(36, 36, 559, 806), color=(0.23, 0.43, 0.88), width=1.4)
            page.insert_text((70, 110), "打印机管理器 · 测试页", fontsize=22,
                             fontname="china-s", color=(0.15, 0.23, 0.4))
            page.insert_text((70, 150), f"目标打印机：{name}", fontsize=12, fontname="china-s")
            page.insert_text((70, 175), f"时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
                             fontsize=12, fontname="china-s")
            page.insert_text((70, 200), "如果能正常读到这一行文字，说明打印链路工作正常。",
                             fontsize=11, fontname="china-s", color=(0.35, 0.4, 0.5))
            for i in range(1, 9):
                y = 250 + i * 30
                page.draw_line(fitz.Point(70, y), fitz.Point(525, y), color=(0.85, 0.88, 0.93))
                page.insert_text((70, y - 8), f"第 {i} 条测试线  ·  A4 版面校验",
                                 fontsize=10, fontname="china-s", color=(0.45, 0.5, 0.6))
            out = CONFIG.temp_dir / "test_page.pdf"
            doc.save(str(out))
            doc.close()
            self.engine.submit(str(out), printer=name, copies=1,
                               source="local", file_name="测试页.pdf")
            self.toast("测试页已加入打印队列")
        except Exception as exc:
            QMessageBox.critical(self, "测试失败", f"生成测试页失败：{exc}")

    # ------------------------------------------------------------ 文件
    def pick_files(self) -> None:
        exts = " ".join(f"*{e}" for e in SUPPORTED_EXTS)
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择要打印的文件", CONFIG.get("last_dir", ""),
            f"支持的文档 ({exts});;所有文件 (*.*)",
        )
        if files:
            CONFIG.set("last_dir", str(Path(files[0]).parent))
            self.add_files(files)

    def add_files(self, paths: list[str]) -> None:
        printer = self.current_printer()
        if not printer:
            QMessageBox.warning(self, "提示", "未检测到打印机，请先连接打印机。")
            return
        copies = self.spin_copies.value()
        pages = self.edit_pages.text().strip()
        ok, bad = 0, []
        for p in paths:
            try:
                if not os.path.isfile(p):
                    raise ValueError("文件不存在")
                if Path(p).suffix.lower() not in SUPPORTED_EXTS:
                    raise ValueError("格式不支持")
                self.engine.submit(p, printer=printer, copies=copies, pages=pages)
                ok += 1
            except Exception as exc:
                bad.append(f"{os.path.basename(p)}：{exc}")
        if ok:
            self.toast(f"已添加 {ok} 个打印任务")
        if bad:
            QMessageBox.warning(self, "部分文件未添加", "\n".join(bad[:12]))

    # ------------------------------------------------------------ 任务
    def _load_history(self) -> None:
        rows = self.engine.store.list(limit=300)
        self.model.reset_rows(rows)
        self.update_pills()

    def on_job_changed(self, job_id: int) -> None:
        rec = self.engine.store.get(job_id)
        if rec:
            self.model.upsert(rec)
        else:
            self.model.remove(job_id)
        self.update_pills()

    def on_busy(self, busy: bool) -> None:
        self.update_pills()

    def update_pills(self) -> None:
        queued = [r for r in self.model.jobs() if r.get("status") in ("queued", "converting", "printing")]
        if queued:
            active = next((r for r in queued if r["status"] in ("converting", "printing")), None)
            if active:
                pct = int(active.get("progress", 0) or 0)
                label = active["file_name"]
                if len(label) > 12:
                    label = label[:12] + "…"
                self.pill_queue.setText(f"打印中 {label} {pct}%")
            else:
                self.pill_queue.setText(f"队列 {len(queued)} 个任务")
        else:
            self.pill_queue.setText("队列空闲")
        if self.server.running:
            self.pill_server.setText(f"服务在线 :{self.server.port}")
        else:
            self.pill_server.setText("服务未启动")

    def show_task_menu(self, pos) -> None:
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        ids = [self.model.job_at(i.row())["id"] for i in self.table.selectionModel().selectedRows()]
        if not ids:
            return
        rec = self.model.job_by_id(ids[0])
        menu = QMenu(self)
        act_cancel = menu.addAction("取消任务")
        act_retry = menu.addAction("重新打印")
        menu.addSeparator()
        act_open = menu.addAction("打开源文件")
        act_reveal = menu.addAction("打开所在文件夹")
        menu.addSeparator()
        act_del = menu.addAction("删除记录")
        act = menu.exec(self.table.viewport().mapToGlobal(pos))
        if act is None:
            return
        if act == act_cancel:
            for jid in ids:
                self.engine.cancel(jid)
            self.toast("已请求取消")
        elif act == act_retry:
            for jid in ids:
                self.engine.retry(jid)
            self.toast("已重新排队")
        elif act == act_open and rec:
            self._open_path(rec.get("src_path", ""))
        elif act == act_reveal and rec:
            p = rec.get("src_path", "")
            if p and os.path.exists(p):
                sysutil.reveal_in_folder(p)
        elif act == act_del:
            for jid in ids:
                self.engine.remove(jid)
                self.model.remove(jid)
            self.update_pills()

    def open_selected_file(self, *_a) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        rec = self.model.job_at(rows[0].row())
        if rec:
            self._open_path(rec.get("src_path", ""))

    @staticmethod
    def _open_path(path: str) -> None:
        sysutil.open_path(path)

    def clear_finished(self) -> None:
        n = self.engine.store.clear_finished()
        self._load_history()
        self.toast(f"已清理 {n} 条已结束记录")

    def open_data_dir(self) -> None:
        if not sysutil.open_path(str(data_dir())):
            self.toast(str(data_dir()))

    # ------------------------------------------------------------ 队列
    def refresh_spooler(self) -> None:
        if not self.isVisible():
            return
        name = self.current_printer()
        if not name:
            return
        rows = printers.list_jobs(name)
        self._spooler_rows = rows
        self.qtable.setRowCount(len(rows))
        for r, job in enumerate(rows):
            size = job["size"] or 0
            size_txt = f"{size / 1024:.0f} KB" if size < 1024 * 1024 else f"{size / 1048576:.1f} MB"
            vals = [
                str(job["id"]), job["document"], job["user"], job["state"],
                f"{job['pages_printed']}/{job['total_pages']}" if job["total_pages"] else "-",
                size_txt, job["submitted"],
            ]
            for c, val in enumerate(vals):
                item = QTableWidgetItem(val)
                if c in (0, 4):
                    item.setTextAlignment(Qt.AlignCenter)
                if c == 3:
                    color = "#3b6fe0" if job["state"] in ("打印中", "等待中", "缓冲中") else (
                        "#d64545" if job["state"] in ("错误", "需处理") else "#8b95a8")
                    item.setForeground(QBrush(QColor(color)))
                self.qtable.setItem(r, c, item)
        self._render_printer_info()

    def _selected_spooler_job(self) -> tuple[str, int] | None:
        row = self.qtable.currentRow()
        if row < 0 or row >= len(self._spooler_rows):
            return None
        return self.current_printer(), int(self._spooler_rows[row]["id"])

    def queue_control(self, action: str) -> None:
        sel = self._selected_spooler_job()
        if not sel:
            self.toast("请先在队列中选中一个作业")
            return
        printer, job_id = sel
        if printers.control_job(printer, job_id, action):
            self.toast({"pause": "已暂停", "resume": "已继续", "cancel": "已取消"}.get(action, "完成"))
            QTimer.singleShot(400, self.refresh_spooler)
        else:
            self.toast("操作失败，请检查权限或作业状态")

    def purge_queue(self) -> None:
        name = self.current_printer()
        if not name:
            return
        if QMessageBox.question(self, "清空队列",
                                f"将删除「{name}」中所有未完成的打印作业，继续？") != QMessageBox.Yes:
            return
        if printers.control_printer(name, "purge"):
            self.toast("队列已清空")
            QTimer.singleShot(400, self.refresh_spooler)
        else:
            self.toast("清空失败")

    # ------------------------------------------------------------ 远程服务
    def toggle_server(self) -> None:
        if self.server.running:
            self.server.stop()
            self.btn_server.setText("启动服务")
            self.toast("远程接收已停止")
        else:
            self.toggle_server_on()

    def toggle_server_on(self) -> None:
        if self.server.running:
            self.update_server_panel()
            return
        ok, msg = self.server.start(int(CONFIG.get("port", 8899)))
        if ok:
            self.btn_server.setText("停止服务")
            self.toast(f"远程接收已启动：{msg}")
        else:
            QMessageBox.critical(self, "启动失败", f"无法启动远程接收服务：{msg}")
        self.update_server_panel()

    def update_server_panel(self) -> None:
        ips = local_ips() or ["127.0.0.1"]
        self.combo_ip.blockSignals(True)
        self.combo_ip.clear()
        for ip in ips:
            self.combo_ip.addItem(ip, ip)
        self.combo_ip.blockSignals(False)
        self.combo_ip.setVisible(len(ips) > 1)
        self.lbl_addr.setVisible(len(ips) <= 1)
        ip = self.combo_ip.currentData() if len(ips) > 1 else ips[0]
        # 配了公网地址就用公网地址，手机在外网也能扫码上传
        base = self.server.base_url(ip)
        token = CONFIG.get("token", "")
        self.lbl_addr.setText(base)
        self.lbl_token.setText(token)
        self.update_qr(f"{base}?t={token}")
        self.btn_server.setText("停止服务" if self.server.running else "启动服务")
        self.update_pills()
        try:
            self.update_ai_panel()
        except Exception:
            pass

    def update_qr(self, url: str) -> None:
        try:
            import qrcode
            from PIL import Image as PILImage

            qr = qrcode.QRCode(box_size=6, border=1,
                               error_correction=qrcode.constants.ERROR_CORRECT_M)
            qr.add_data(url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="#1f2937", back_color="#ffffff").convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            pm = QPixmap()
            pm.loadFromData(buf.getvalue(), "PNG")
            self.qr_label.setPixmap(pm.scaled(self.qr_label.size() - QSize(12, 12),
                                              Qt.KeepAspectRatio, Qt.SmoothTransformation))
        except Exception as exc:
            self.qr_label.setText("二维码\n生成失败")
            log.debug("二维码生成失败: %s", exc)

    def copy_link(self) -> None:
        ip = self.combo_ip.currentData() or (local_ips() or ["127.0.0.1"])[0]
        url = self.server.url_with_token(ip)
        QApplication.clipboard().setText(url)
        self.toast("带口令的访问链接已复制到剪贴板")

    def open_web(self) -> None:
        ip = self.combo_ip.currentData() or (local_ips() or ["127.0.0.1"])[0]
        webbrowser.open(self.server.url_with_token(ip))

    def regenerate_token(self) -> None:
        if QMessageBox.question(self, "重置口令",
                                "重置后旧口令立即失效，需要重新扫码，继续？") != QMessageBox.Yes:
            return
        from ..config import rand_token

        CONFIG.set("token", rand_token())
        self.update_server_panel()
        self.toast("访问口令已更新")

    # ------------------------------------------------------------ 设置 / 关于
    def open_settings(self) -> None:
        dlg = SettingsDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        vals = dlg.values()
        old_port = int(CONFIG.get("port", 8899))
        for k, v in vals.items():
            CONFIG.set(k, v, autosave=False)
        CONFIG.save()
        if vals["port"] != old_port and self.server.running:
            self.server.stop()
            QTimer.singleShot(200, self.toggle_server_on)
        self.update_server_panel()
        self.toast("设置已保存")

    def show_about(self) -> None:
        QMessageBox.about(
            self, "关于",
            f"<b>{APP_NAME}</b> v{APP_VERSION}<br><br>"
            f"{APP_VENDOR}<br>"
            "本机打印队列管理 + 局域网远程打印接收<br>"
            "支持 PDF / Word / Excel / PPT / 图片 / 文本 等格式<br><br>"
            f"数据目录：{data_dir()}",
        )

    # ------------------------------------------------------------ 杂项
    def _prewarm_office(self) -> None:
        """后台预热 LibreOffice，Office 文档首次转换就不必等十几秒"""
        if not CONFIG.get("prewarm_office", True):
            return
        if not convert.soffice_available():
            log.info("未检测到 LibreOffice，Office 文档将改用本机 Office/WPS 转换")
            return

        def _run() -> None:
            if convert.start_worker(wait=0):
                log.info("LibreOffice 转换引擎已预热（profile: %s）", convert.profile_uri())
            else:
                log.warning("LibreOffice 预热未成功")

        import threading

        threading.Thread(target=_run, name="lo-prewarm", daemon=True).start()

    def append_log(self, level: str, text: str) -> None:
        color = {"ERROR": "#f87171", "WARNING": "#fbbf24", "DEBUG": "#94a3b8"}.get(level, "#cbd5e1")
        safe = (text or "").replace("<", "&lt;").replace(">", "&gt;")
        self.log_view.appendHtml(f'<span style="color:{color}">{safe}</span>')
        bar = self.log_view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def toast(self, text: str) -> None:
        self.statusBar().showMessage(text, 4000)
        self.lbl_status.setText(text)

    def _tick(self) -> None:
        self.update_pills()
        active = [r for r in self.model.jobs() if r.get("status") in ("converting", "printing")]
        if active:
            r = active[0]
            self.lbl_status.setText(f"任务 #{r['id']} · {r.get('message','')}")

    # 拖拽
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        paths = [p for p in paths if os.path.isfile(p)]
        if paths:
            self.add_files(paths)
            event.acceptProposedAction()

    # 窗口状态
    def _restore_geometry(self) -> None:
        geo = CONFIG.get("window")
        try:
            if isinstance(geo, list) and len(geo) == 4:
                self.setGeometry(*[int(v) for v in geo])
                return
        except Exception:
            pass
        self.resize(1200, 780)

    def closeEvent(self, event) -> None:
        try:
            g = self.geometry()
            CONFIG.set("window", [g.x(), g.y(), g.width(), g.height()])
        except Exception:
            pass
        try:
            self.server.stop()
        except Exception:
            pass
        try:
            self.engine.shutdown()
        except Exception:
            pass
        try:
            convert.stop_worker()
        except Exception:
            pass
        super().closeEvent(event)


# ------------------------------------------------------------------ 启动
def run_app() -> int:
    QApplication.setAttribute(Qt.AA_DontUseNativeMenuBar, False)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_VENDOR)
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    app.setWindowIcon(make_icon())

    # 日志：文件 + 界面
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%m-%d %H:%M:%S")
    try:
        fh = logging.FileHandler(str(CONFIG.log_path), encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except Exception:
        pass
    uh = UiLogHandler()
    uh.setFormatter(fmt)
    root.addHandler(uh)

    win = MainWindow()
    win.show()
    return app.exec()
