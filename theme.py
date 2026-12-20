"""تم، استایل، لوگو و فونت برنامه."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase, QPalette, QPixmap
from PySide6.QtWidgets import QLabel

from config import APP_DIR, BG, GOLD, GOLD_DARK, GOLD_SOFT, GRAY, LINE, LOGO_PATH, NAVY


def load_app_fonts() -> str:
    """فونت وزیر (معمولی + بولد) را از پوشه fonts کنار برنامه بارگذاری می‌کند.
    نام خانواده فونت را برمی‌گرداند؛ اگر فونتی پیدا نشد، رشته خالی."""
    families = []
    for folder in (APP_DIR / "fonts", APP_DIR):
        if not folder.is_dir():
            continue
        for f in sorted(folder.glob("*.ttf")) + sorted(folder.glob("*.otf")):
            if "vazir" not in f.name.lower():
                continue
            fid = QFontDatabase.addApplicationFont(str(f))
            if fid >= 0:
                families += QFontDatabase.applicationFontFamilies(fid)
        if families:
            break
    return families[0] if families else ""


def load_logo(width=None, height=None):
    """لوگو را (در صورت وجود کنار برنامه) با اندازه دلخواه برمی‌گرداند؛ وگرنه None."""
    pm = QPixmap(str(LOGO_PATH))
    if pm.isNull():
        return None
    if width:
        pm = pm.scaledToWidth(width, Qt.SmoothTransformation)
    elif height:
        pm = pm.scaledToHeight(height, Qt.SmoothTransformation)
    return pm


PAGE_LOGO_H = 128   # اندازه لوگو در بالای صفحه‌ها (به‌جز صفحه اصلی)


def logo_label(height=PAGE_LOGO_H):
    lbl = QLabel()
    pm = load_logo(height=height)
    if pm:
        lbl.setPixmap(pm)
    lbl.setStyleSheet("background: transparent;")
    return lbl


STYLESHEET = f"""
QGroupBox {{
    border: 1px solid {LINE}; border-radius: 8px;
    margin-top: 18px; padding: 10px 8px 8px 8px; background: transparent;
}}
QGroupBox::title {{
    subcontrol-origin: margin; subcontrol-position: top left;  /* در راست‌به‌چین: left = سمت راست */
    padding: 0 10px; color: {GOLD_DARK};
}}
QPushButton {{
    background: white; color: {NAVY}; border: 1px solid {LINE};
    border-radius: 6px; padding: 6px 14px;
}}
QPushButton:hover {{ border-color: {GOLD}; }}
QPushButton:pressed {{ background: {GOLD_SOFT}; }}
QPushButton:disabled {{ color: #A5A8AE; background: #ECECEE; }}
QPushButton[role="primary"] {{ background: {NAVY}; color: white; border: 1px solid {NAVY}; }}
QPushButton[role="primary"]:hover {{ background: #2E4058; border-color: {GOLD}; }}
QPushButton[role="primary"]:disabled {{ background: #8A93A0; color: #E6E8EB; border-color: #8A93A0; }}
QPushButton[role="accent"] {{
    background: {GOLD}; color: {NAVY}; border: 1px solid {GOLD}; font-weight: bold;
}}
QPushButton[role="accent"]:hover {{ background: #C4A476; border-color: {GOLD_DARK}; }}
QLineEdit, QPlainTextEdit {{
    background: white; border: 1px solid {LINE}; border-radius: 5px; padding: 4px 6px;
    selection-background-color: #DCC9A3; selection-color: {NAVY};
}}
QLineEdit:focus, QPlainTextEdit:focus {{ border: 1px solid {GOLD}; }}
QLineEdit:read-only {{ background: #ECECEE; }}
QTableWidget, QListWidget {{
    background: white; alternate-background-color: #F8F4EC;
    border: 1px solid {LINE}; border-radius: 6px; gridline-color: {LINE};
    selection-background-color: {GOLD_SOFT}; selection-color: {NAVY};
}}
QListWidget::item:selected {{ background: {GOLD_SOFT}; color: {NAVY}; }}
QHeaderView::section {{
    background: {NAVY}; color: white; padding: 6px 8px;
    border: none; border-left: 1px solid #34445E; font-weight: bold;
}}
QToolTip {{ background: white; color: {NAVY}; border: 1px solid {GOLD}; }}
QTabBar#mainTabs {{ background: transparent; }}
QTabBar#mainTabs::tab {{
    background: white; color: {NAVY}; border: 1px solid {LINE}; border-bottom: none;
    border-top-left-radius: 8px; border-top-right-radius: 8px;
    padding: 9px 24px; margin-left: 3px; font-weight: bold;
}}
QTabBar#mainTabs::tab:hover:!selected {{ border-color: {GOLD}; color: {GOLD_DARK}; }}
QTabBar#mainTabs::tab:selected {{ background: {NAVY}; color: white; border-color: {NAVY}; }}
QFrame#statCard {{ background: white; border: 1px solid {LINE}; border-top: 4px solid {GOLD}; border-radius: 10px; }}
QLabel#statTitle {{ color: {GRAY}; background: transparent; border: none; }}
QLabel#statValue {{ color: {NAVY}; font-weight: bold; font-size: 14pt; background: transparent; border: none; }}
QLabel#statSub {{ color: {GRAY}; font-size: 8pt; background: transparent; border: none; }}
"""


def apply_theme(app):
    app.setStyle("Fusion")
    p = QPalette()
    p.setColor(QPalette.Window, QColor(BG))
    p.setColor(QPalette.WindowText, QColor(NAVY))
    p.setColor(QPalette.Base, QColor("#FFFFFF"))
    p.setColor(QPalette.AlternateBase, QColor("#F8F4EC"))
    p.setColor(QPalette.Text, QColor(NAVY))
    p.setColor(QPalette.Button, QColor("#FFFFFF"))
    p.setColor(QPalette.ButtonText, QColor(NAVY))
    p.setColor(QPalette.Highlight, QColor("#DCC9A3"))
    p.setColor(QPalette.HighlightedText, QColor(NAVY))
    p.setColor(QPalette.ToolTipBase, QColor("#FFFFFF"))
    p.setColor(QPalette.ToolTipText, QColor(NAVY))
    p.setColor(QPalette.PlaceholderText, QColor("#9A9DA3"))
    app.setPalette(p)
    app.setStyleSheet(STYLESHEET)
