"""Air Force blue and light gray visual language shared by every desktop screen."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

# Light-gray application surfaces with Air Force blue as the working accent.
BG = "#E8EDF1"
SURFACE = "#F7F9FB"
PANEL = "#FFFFFF"
PANEL_ALT = "#E2E9EF"
BORDER = "#B7C5D1"
BORDER_SOFT = "#D5DFE7"
TEXT = "#1F2D38"
MUTED = "#5C6E7B"
ACCENT = "#5D8AA8"
ACCENT_DARK = "#35617F"
GREEN = "#2E7D5B"
RED = "#B42318"
AMBER = "#9A6700"
BLUE = "#4B7D9B"

APPBAR = "#4C7A96"
APPBAR_DARK = "#3B647F"
TOOLBAR_TOP = "#F4F7F9"
TOOLBAR_BOTTOM = "#E4EAEF"
CONTROL = "#FFFFFF"
HOVER = "#EBF2F6"
SELECT = "#DCE8EF"
SELECTED_ROW = "#D8E6EF"
WHITE = "#FFFFFF"
DISABLED_TEXT = "#98A6B2"
DISABLED_BG = "#F0F3F5"

QSS = f"""
* {{
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 9.5pt;
    color: {TEXT};
}}
QMainWindow, QDialog, QWidget#AppRoot {{
    background: {BG};
}}
QWidget {{
    background: transparent;
}}
QFrame#AppBar {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {APPBAR}, stop:1 {APPBAR_DARK});
    border-bottom: 1px solid {APPBAR_DARK};
}}
QFrame#Toolbar {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {TOOLBAR_TOP}, stop:1 {TOOLBAR_BOTTOM});
    border-bottom: 1px solid {BORDER};
}}
QFrame#ToolbarSeparator {{
    background: {BORDER};
    border: none;
}}
QToolButton#ToolItem {{
    background: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    border-radius: 0;
    color: {MUTED};
    padding: 4px 7px 3px 7px;
    font-size: 7.6pt;
    font-weight: 600;
}}
QToolButton#ToolItem:hover {{
    background: rgba(93, 138, 168, 0.10);
    color: {ACCENT_DARK};
}}
QToolButton#ToolItem:checked {{
    background: rgba(93, 138, 168, 0.17);
    color: {ACCENT_DARK};
    border-bottom: 2px solid {ACCENT};
}}
QToolButton#MiniTool {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 5px;
    padding: 2px;
}}
QToolButton#MiniTool:hover {{
    border-color: {ACCENT};
    background: {PANEL_ALT};
}}
QLabel#AppBarTitle {{
    font-size: 12.5pt;
    font-weight: 700;
    color: {WHITE};
    letter-spacing: 0.7px;
}}
QLabel#AppBarSubtitle {{
    color: #F2F7FA;
    font-size: 6.9pt;
    letter-spacing: 0.6px;
}}
QLabel#AppBarPageName {{
    font-size: 17pt;
    font-weight: 700;
    color: {WHITE};
    letter-spacing: 0.4px;
}}
QLabel#TopUserName {{
    font-size: 9pt;
    font-weight: 700;
    color: {WHITE};
}}
QFrame#AppBar QLabel#Muted {{
    color: #F2F7FA;
}}
QFrame#AppBar QPushButton#Ghost {{
    color: #F1F7FA;
}}
QFrame#AppBar QPushButton#Ghost:hover {{
    background: rgba(255, 255, 255, 0.14);
    color: {WHITE};
}}
QLabel#Avatar {{
    background: {WHITE};
    color: {ACCENT_DARK};
    border: 1px solid #D5E4EC;
    border-radius: 16px;
    font-size: 8.6pt;
    font-weight: 700;
}}
QFrame#CameraFrame {{
    background: #0E171E;
    border: 1px solid #6F8797;
    border-radius: 7px;
}}
QLabel#CameraPlaceholder {{
    background: transparent;
    color: #C7D6E0;
    font-size: 8pt;
    letter-spacing: 0.5px;
}}
QFrame#Card, QFrame#StatCard, QFrame#Panel {{
    background: {PANEL};
    border: 1px solid {BORDER_SOFT};
    border-radius: 7px;
}}
QFrame#StatCard:hover {{
    border-color: {ACCENT};
}}
QLabel#AppTitle {{
    font-size: 14pt;
    font-weight: 700;
    color: {TEXT};
    letter-spacing: 0.5px;
}}
QLabel#AppSubtitle, QLabel#Muted, QLabel#CardHint {{
    color: {MUTED};
    font-size: 8.2pt;
}}
QLabel#PageTitle {{
    font-size: 20pt;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#PageSubtitle {{
    color: {MUTED};
    font-size: 9pt;
}}
QLabel#SectionTitle {{
    font-size: 11pt;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#StatValue {{
    font-size: 20pt;
    font-weight: 700;
    color: {ACCENT_DARK};
}}
QLabel#StatLabel {{
    color: {MUTED};
    font-size: 8pt;
    text-transform: uppercase;
    letter-spacing: 0.7px;
}}
QLabel#Badge {{
    background: {PANEL_ALT};
    border: 1px solid {BORDER};
    border-radius: 9px;
    padding: 2px 9px;
    color: #485B68;
    font-size: 7.6pt;
}}
QLabel#BadgeOk {{
    background: #E2F0E9;
    border: 1px solid #A9CDBB;
    border-radius: 9px;
    padding: 2px 9px;
    color: #226044;
    font-size: 7.6pt;
}}
QLabel#BadgeWarn {{
    background: #FBF0DC;
    border: 1px solid #E2C38D;
    border-radius: 9px;
    padding: 2px 9px;
    color: #805000;
    font-size: 7.6pt;
}}
QLabel#BadgeDanger {{
    background: #FBE9E7;
    border: 1px solid #E0B0AB;
    border-radius: 9px;
    padding: 2px 9px;
    color: #922018;
    font-size: 7.6pt;
}}
QPushButton {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 5px;
    padding: 7px 14px;
    color: {TEXT};
    font-weight: 600;
}}
QPushButton:hover {{
    border-color: {ACCENT};
    background: {HOVER};
}}
QPushButton:pressed {{
    background: {SELECT};
}}
QPushButton:disabled {{
    color: {DISABLED_TEXT};
    border-color: {BORDER_SOFT};
    background: {DISABLED_BG};
}}
QPushButton#Primary {{
    background: {ACCENT_DARK};
    border: 1px solid {ACCENT_DARK};
    color: {WHITE};
    font-weight: 700;
}}
QPushButton#Primary:hover {{
    background: #2C5470;
    border-color: #2C5470;
}}
QPushButton#Primary:pressed {{
    background: #23465F;
}}
QPushButton#Danger {{
    background: transparent;
    border: 1px solid rgba(180, 35, 24, 0.55);
    color: {RED};
}}
QPushButton#Danger:hover {{
    background: #FBE9E7;
}}
QPushButton#Ghost {{
    background: transparent;
    border: 1px solid transparent;
    color: {MUTED};
    text-align: left;
    padding: 8px 12px;
}}
QPushButton#Ghost:hover {{
    color: {TEXT};
    background: {PANEL};
}}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QDateEdit, QDateTimeEdit,
QSpinBox, QDoubleSpinBox {{
    background: {CONTROL};
    border: 1px solid {BORDER};
    border-radius: 5px;
    padding: 6px 8px;
    selection-background-color: {ACCENT_DARK};
    selection-color: {WHITE};
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus,
QDateEdit:focus, QDateTimeEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {ACCENT};
}}
QComboBox::drop-down {{
    border: none;
    width: 20px;
}}
QComboBox QAbstractItemView {{
    background: {PANEL};
    border: 1px solid {BORDER};
    selection-background-color: {SELECT};
    selection-color: {ACCENT_DARK};
    outline: none;
}}
QCheckBox {{
    spacing: 7px;
    color: {TEXT};
}}
QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border: 1px solid {BORDER};
    border-radius: 3px;
    background: {CONTROL};
}}
QCheckBox::indicator:checked {{
    background: {ACCENT};
    border-color: {ACCENT};
}}
QTableWidget, QTableView {{
    background: {SURFACE};
    alternate-background-color: #F0F4F7;
    border: 1px solid {BORDER_SOFT};
    border-radius: 6px;
    gridline-color: transparent;
    selection-background-color: {SELECTED_ROW};
    selection-color: {TEXT};
    outline: none;
}}
QTableWidget::item, QTableView::item {{
    padding: 6px 7px;
    border-bottom: 1px solid #E7EDF2;
}}
QHeaderView::section {{
    background: #EDF2F5;
    color: {MUTED};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 7px;
    font-size: 7.7pt;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.4px;
}}
QTableCornerButton::section {{
    background: #EDF2F5;
    border: none;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #AEBCC8;
    border-radius: 5px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{
    background: {ACCENT_DARK};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #AEBCC8;
    border-radius: 5px;
    min-width: 30px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}
QTabWidget::pane {{
    border: 1px solid {BORDER_SOFT};
    border-radius: 6px;
    background: {SURFACE};
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {MUTED};
    padding: 8px 16px;
    border-bottom: 2px solid transparent;
    font-weight: 600;
}}
QTabBar::tab:selected {{
    color: {ACCENT_DARK};
    border-bottom: 2px solid {ACCENT};
}}
QTabBar::tab:hover {{
    color: {TEXT};
}}
QMenu {{
    background: {PANEL};
    border: 1px solid {BORDER};
    padding: 5px;
}}
QMenu::item {{
    padding: 6px 22px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background: {SELECT};
    color: {ACCENT_DARK};
}}
QToolTip {{
    background: {TEXT};
    color: {WHITE};
    border: 1px solid {ACCENT_DARK};
    padding: 5px;
}}
QProgressBar {{
    background: #E1E8ED;
    border: 1px solid {BORDER};
    border-radius: 4px;
    text-align: center;
    color: {TEXT};
    height: 16px;
}}
QProgressBar::chunk {{
    background: {ACCENT_DARK};
    border-radius: 3px;
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: #C9D5DE;
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: {ACCENT};
    width: 14px;
    margin: -5px 0;
    border-radius: 7px;
}}
QGroupBox {{
    border: 1px solid {BORDER_SOFT};
    border-radius: 6px;
    margin-top: 12px;
    padding-top: 8px;
    font-weight: 700;
    color: {MUTED};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}}
QSplitter::handle {{
    background: {BORDER_SOFT};
}}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    font = QFont("Segoe UI", 9)
    app.setFont(font)
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(BG))
    palette.setColor(QPalette.WindowText, QColor(TEXT))
    palette.setColor(QPalette.Base, QColor(SURFACE))
    palette.setColor(QPalette.AlternateBase, QColor("#F0F4F7"))
    palette.setColor(QPalette.ToolTipBase, QColor(TEXT))
    palette.setColor(QPalette.ToolTipText, QColor(WHITE))
    palette.setColor(QPalette.Text, QColor(TEXT))
    palette.setColor(QPalette.Button, QColor(PANEL))
    palette.setColor(QPalette.ButtonText, QColor(TEXT))
    palette.setColor(QPalette.BrightText, QColor(WHITE))
    palette.setColor(QPalette.Highlight, QColor(ACCENT_DARK))
    palette.setColor(QPalette.HighlightedText, QColor(WHITE))
    palette.setColor(QPalette.PlaceholderText, QColor(MUTED))
    palette.setColor(QPalette.Light, QColor(WHITE))
    palette.setColor(QPalette.Midlight, QColor("#EDF2F5"))
    palette.setColor(QPalette.Mid, QColor(BORDER))
    palette.setColor(QPalette.Dark, QColor("#9AABB8"))
    palette.setColor(QPalette.Shadow, QColor("#7C8F9D"))
    palette.setColor(QPalette.Disabled, QPalette.Base, QColor(DISABLED_BG))
    palette.setColor(QPalette.Disabled, QPalette.Text, QColor(DISABLED_TEXT))
    palette.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(DISABLED_TEXT))
    app.setPalette(palette)
    app.setStyleSheet(QSS)
