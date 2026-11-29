# -*- coding: utf-8 -*-
"""打印机管理器 - 界面样式（浅色主题）"""

QSS = """
* { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC",
                   "Hiragino Sans GB", "Noto Sans CJK SC", "Source Han Sans SC",
                   "WenQuanYi Micro Hei", sans-serif; }
QMainWindow, QDialog { background: #f4f6fb; }
QWidget { color: #1f2937; font-size: 13px; }

QFrame#header {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                stop:0 #3b6fe0, stop:1 #6b47d6);
    border: none;
}
QLabel#appTitle { color: #ffffff; font-size: 17px; font-weight: 600; }
QLabel#appSub   { color: rgba(255,255,255,0.82); font-size: 11.5px; }
QLabel#pill {
    color:#ffffff; background: rgba(255,255,255,0.16);
    border: 1px solid rgba(255,255,255,0.28);
    border-radius: 11px; padding: 3px 10px; font-size: 11.5px;
}

QFrame#card {
    background: #ffffff; border: 1px solid #e8ecf5; border-radius: 12px;
}
QLabel#cardTitle { font-size: 13px; font-weight: 600; color: #334155; }
QLabel#hint { color: #94a0b4; font-size: 11.5px; }
QLabel#value { color: #334155; font-size: 12px; }
QLabel#addr  {
    color: #3b6fe0; font-size: 12.5px; font-weight: 600;
    background: #f2f6ff; border: 1px solid #dde7fb; border-radius: 8px;
    padding: 7px 9px;
}
QLabel#token {
    color: #6b47d6; font-size: 14px; font-weight: 700; letter-spacing: 2px;
    background: #f6f3ff; border: 1px solid #e6ddfb; border-radius: 8px;
    padding: 5px 9px;
}

QPushButton {
    background: #ffffff; border: 1px solid #d8dfec; border-radius: 8px;
    padding: 6px 12px; color: #334155; font-size: 12.5px;
}
QPushButton:hover { background: #f4f7ff; border-color: #b9caf0; }
QPushButton:pressed { background: #eaf0ff; }
QPushButton:disabled { color: #b3bccb; background: #f7f9fd; border-color: #e8ecf5; }

QPushButton#primary {
    background: #3b6fe0; border: 1px solid #3b6fe0; color: #ffffff; font-weight: 600;
}
QPushButton#primary:hover  { background: #3465d2; }
QPushButton#primary:pressed{ background: #2c58bb; }
QPushButton#primary:disabled { background:#b9c5da; border-color:#b9c5da; color:#ffffff; }

QPushButton#danger { color: #d64545; border-color: #f0cfcf; }
QPushButton#danger:hover { background: #fdf3f3; }

QPushButton#ghost { background: transparent; border: 1px solid transparent; color: #6b7280; }
QPushButton#ghost:hover { background: #eef3ff; color: #3b6fe0; }

QComboBox, QLineEdit, QSpinBox {
    background: #fbfcff; border: 1px solid #dfe4ee; border-radius: 8px;
    padding: 6px 9px; color: #1f2937; selection-background-color: #3b6fe0;
}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus { border-color: #3b6fe0; background: #ffffff; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: #ffffff; border: 1px solid #dfe4ee; border-radius: 8px;
    selection-background-color: #eef3ff; selection-color: #1f2937; padding: 4px;
    outline: none;
}

QTableView {
    background: #ffffff; border: 1px solid #e8ecf5; border-radius: 10px;
    gridline-color: transparent; selection-background-color: #eef3ff;
    selection-color: #1f2937; alternate-background-color: #fbfcff;
}
QTableView::item { padding: 3px 6px; border-bottom: 1px solid #f2f5fa; }
QHeaderView::section {
    background: #f8fafd; color: #6b7280; font-size: 12px; font-weight: 600;
    border: none; border-bottom: 1px solid #e8ecf5; padding: 8px 6px;
}
QHeaderView::section:first { border-top-left-radius: 10px; }
QHeaderView::section:last  { border-top-right-radius: 10px; }
QTableCornerButton::section { background: #f8fafd; border: none; }

QTabWidget::pane { border: none; }
QTabBar::tab {
    background: transparent; color: #7a8699; padding: 7px 16px; margin-right: 4px;
    border-radius: 8px; font-size: 12.5px;
}
QTabBar::tab:selected { background: #eef3ff; color: #3b6fe0; font-weight: 600; }
QTabBar::tab:hover:!selected { background: #f5f7fc; }

QPlainTextEdit#log {
    background: #0f172a; color: #cbd5e1; border: 1px solid #1e293b;
    border-radius: 10px; font-family: Consolas, "Cascadia Mono", monospace;
    font-size: 11.5px; padding: 6px;
}

QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #d2dae8; border-radius: 5px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #b9c6dd; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; }
QScrollBar::handle:horizontal { background: #d2dae8; border-radius: 5px; min-width: 30px; }

QCheckBox { color: #4b5563; font-size: 12.5px; }
QCheckBox::indicator { width: 15px; height: 15px; border-radius: 4px;
    border: 1px solid #cbd5e1; background: #ffffff; }
QCheckBox::indicator:checked { background: #3b6fe0; border-color: #3b6fe0; }

QMenu { background: #ffffff; border: 1px solid #e4e9f2; border-radius: 8px; padding: 6px; }
QMenu::item { padding: 6px 22px 6px 14px; border-radius: 6px; font-size: 12.5px; }
QMenu::item:selected { background: #eef3ff; color: #1f2937; }
QMenu::separator { height: 1px; background: #eef1f7; margin: 4px 8px; }

QStatusBar { color: #7a8699; font-size: 11.5px; }
QStatusBar::item { border: none; }
QToolTip { background: #1f2937; color: #f8fafc; border: none; padding: 5px 8px; border-radius: 6px; }
"""
