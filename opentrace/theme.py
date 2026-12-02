"""Dark theme tokens and the application stylesheet."""

from __future__ import annotations

BACKGROUND = "#0b0e14"
SIDEBAR = "#0d1118"
CARD = "#11161f"
CARD_BORDER = "#1c2432"
TEXT = "#e8eef7"
TEXT_STRONG = "#f4f8ff"
MUTED = "#8b97aa"
FAINT = "#64748b"
ACCENT = "#5b8cff"
TEAL = "#2dd4bf"
AMBER = "#f5b544"
RED = "#f87171"

STYLESHEET = """
QWidget {
    color: #e8eef7;
    font-family: "Segoe UI";
    font-size: 13px;
}
QMainWindow, #contentRoot {
    background: #0b0e14;
}
QToolTip {
    background: #161d29;
    color: #e8eef7;
    border: 1px solid #2a3547;
    border-radius: 6px;
    padding: 6px 8px;
}

#sidebar {
    background: #0d1118;
    border-right: 1px solid #1a2130;
}
#brandName {
    font-size: 16px;
    font-weight: 700;
    color: #f4f8ff;
}
#brandMeta {
    font-size: 10px;
    color: #6f7c90;
}
#navSection {
    font-size: 10px;
    font-weight: 600;
    color: #5f6b7e;
}
QPushButton#nav {
    text-align: left;
    padding: 9px 12px;
    border: none;
    border-radius: 8px;
    color: #94a1b5;
    font-weight: 500;
}
QPushButton#nav:hover {
    background: #131a25;
    color: #dbe4f0;
}
QPushButton#nav:checked {
    background: #17202e;
    color: #f2f6fc;
    border-left: 2px solid #5b8cff;
    padding-left: 10px;
}
#soonTag {
    font-size: 9px;
    font-weight: 700;
    color: #6f7c90;
    background: #151b25;
    border: 1px solid #232d3d;
    border-radius: 7px;
    padding: 1px 6px;
}
#sidebarNote {
    font-size: 11px;
    color: #6f7c90;
    line-height: 1.45;
}
#githubLink {
    color: #8b97aa;
    font-size: 11px;
}
#versionTag {
    font-size: 10px;
    color: #5f6b7e;
}

#pageTitle {
    font-size: 25px;
    font-weight: 700;
    color: #f4f8ff;
}
#pageSubtitle {
    font-size: 12px;
    color: #8b97aa;
}
#sectionLabel {
    font-size: 10px;
    font-weight: 700;
    color: #6b788c;
}
#cardTitle {
    font-size: 11px;
    font-weight: 600;
    color: #7e8b9f;
}
QFrame#card {
    background: #11161f;
    border: 1px solid #1c2432;
    border-radius: 14px;
}
#bigValue {
    font-size: 29px;
    font-weight: 700;
    color: #f4f8ff;
}
#valueUnit {
    font-size: 12px;
    color: #8b97aa;
}
#detail {
    font-size: 11px;
    color: #7e8b9f;
}
#fieldLabel {
    font-size: 12px;
    font-weight: 600;
    color: #b9c5d6;
}
#mono {
    font-family: "Cascadia Mono";
    font-size: 11px;
    color: #aab6c8;
}
#gpuName {
    font-size: 15px;
    font-weight: 600;
    color: #f4f8ff;
}
#systemValue {
    font-size: 12px;
    color: #c3cede;
}
#emptyGlyph {
    font-size: 30px;
    color: #334155;
}
#emptyTitle {
    font-size: 14px;
    font-weight: 600;
    color: #aab6c8;
}
#emptyText {
    font-size: 12px;
    color: #64748b;
}
#footnote {
    font-size: 11px;
    color: #64748b;
}
#resultTitle {
    font-size: 20px;
    font-weight: 700;
    color: #f4f8ff;
}
#resultSummary {
    font-size: 13px;
    color: #b9c5d6;
}
#causeText {
    font-size: 12px;
    color: #aab6c8;
}
#fixText {
    font-size: 12.5px;
    color: #dbe4f0;
}
#stepBadge {
    font-size: 10px;
    font-weight: 700;
    color: #9fb7ff;
    background: #182238;
    border: 1px solid #263a63;
    border-radius: 11px;
}
#pillLive {
    font-size: 10px;
    font-weight: 700;
    color: #2dd4bf;
    background: rgba(45, 212, 191, 12%);
    border: 1px solid rgba(45, 212, 191, 30%);
    border-radius: 9px;
    padding: 3px 9px;
}
#pillCritical {
    font-size: 10px;
    font-weight: 700;
    color: #f87171;
    background: rgba(248, 113, 113, 12%);
    border: 1px solid rgba(248, 113, 113, 30%);
    border-radius: 9px;
    padding: 3px 9px;
}
#pillWarning {
    font-size: 10px;
    font-weight: 700;
    color: #f5b544;
    background: rgba(245, 181, 68, 12%);
    border: 1px solid rgba(245, 181, 68, 30%);
    border-radius: 9px;
    padding: 3px 9px;
}
#pillInfo {
    font-size: 10px;
    font-weight: 700;
    color: #7ea6ff;
    background: rgba(91, 140, 255, 12%);
    border: 1px solid rgba(91, 140, 255, 30%);
    border-radius: 9px;
    padding: 3px 9px;
}
#pillNeutral {
    font-size: 10px;
    font-weight: 700;
    color: #94a1b5;
    background: #161d29;
    border: 1px solid #26303f;
    border-radius: 9px;
    padding: 3px 9px;
}

QPushButton#primary {
    background: #4f7cff;
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 9px 18px;
    font-weight: 600;
}
QPushButton#primary:hover {
    background: #628bff;
}
QPushButton#primary:pressed {
    background: #3f6be6;
}
QPushButton#primary:disabled {
    background: #2a3550;
    color: #7f8ba0;
}
QPushButton#ghost {
    background: #141a24;
    color: #c3cede;
    border: 1px solid #242e3e;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 500;
}
QPushButton#ghost:hover {
    background: #19212d;
    border-color: #303d51;
}
QPushButton#ghost:pressed {
    background: #111722;
}
QPushButton#chip {
    background: #141a24;
    color: #9fb0c7;
    border: 1px solid #222c3b;
    border-radius: 12px;
    padding: 4px 11px;
    font-size: 11px;
}
QPushButton#chip:hover {
    color: #e8eef7;
    border-color: #35425a;
    background: #18202c;
}
QPushButton#chip:checked {
    color: #f4f8ff;
    background: #18243a;
    border-color: #4f7cff;
}

QDialog, QMessageBox {
    background: #0d1118;
    color: #e8eef7;
}
QCheckBox {
    spacing: 8px;
    color: #c3cede;
    font-size: 12px;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #2b384d;
    background: #0c1119;
}
QCheckBox::indicator:checked {
    background: #4f7cff;
    border-color: #4f7cff;
}

QPlainTextEdit, QLineEdit, QComboBox {
    background: #0c1119;
    border: 1px solid #222c3b;
    border-radius: 10px;
    padding: 8px 12px;
    color: #e8eef7;
    selection-background-color: #2f4f9e;
}
QPlainTextEdit:focus, QLineEdit:focus, QComboBox:focus {
    border-color: #3d5fa8;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background: #11161f;
    color: #e8eef7;
    border: 1px solid #242e3e;
    selection-background-color: #1c2942;
}

QTableWidget {
    background: #0c1119;
    border: 1px solid #1c2432;
    border-radius: 10px;
    color: #dce5f2;
    gridline-color: #171f2c;
    selection-background-color: #1a2538;
    selection-color: #f4f8ff;
    outline: 0;
}
QTableWidget::item {
    padding: 6px 10px;
    border-bottom: 1px solid #151c28;
}
QTableWidget::item:selected {
    background: #1a2538;
}
QHeaderView::section {
    background: #101621;
    color: #7e8b9f;
    font-size: 11px;
    font-weight: 600;
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid #1c2432;
}

QListWidget#fixList {
    background: #0c1119;
    border: 1px solid #1c2432;
    border-radius: 10px;
    padding: 6px;
    outline: 0;
}
QListWidget#fixList::item {
    background: #11161f;
    border: 1px solid #1c2432;
    border-radius: 8px;
    padding: 10px 12px;
    margin-bottom: 6px;
    color: #dbe4f0;
}
QListWidget#fixList::item:hover {
    border-color: #2c3a52;
    background: #141b26;
}
QListWidget#fixList::item:selected {
    background: #172235;
    border-color: #4f7cff;
    color: #f4f8ff;
}

QScrollArea {
    border: none;
    background: transparent;
}
QScrollArea > QWidget > QWidget {
    background: transparent;
}
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #232d3d;
    border-radius: 4px;
    min-height: 30px;
}
QScrollBar::handle:vertical:hover {
    background: #2f3c50;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
}
QScrollBar:horizontal {
    height: 0;
}
"""
