"""صفحه اصلی."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QVBoxLayout, QWidget

from config import COMPANY_NAME, GRAY, STATUS_COLORS
from theme import load_logo
from version import VERSION_LABEL


# ------------------------------------------------------------------ صفحه اصلی
def ask_dashboard_mode(parent, global_pos):
    """منوی انتخاب داشبورد ماهانه/سالانه؛ \"month\" یا \"year\" یا None (اگر بسته شد)."""
    menu = QMenu(parent)
    f = QFont()
    f.setPointSize(12)
    menu.setFont(f)
    a_month = menu.addAction("داشبورد ماهانه")
    a_year = menu.addAction("داشبورد سالانه")
    act = menu.exec(global_pos)
    return "month" if act is a_month else "year" if act is a_year else None


class HomePage(QWidget):
    dashboard_requested = Signal(str)  # "month" یا "year"

    def __init__(self):
        super().__init__()
        pm = load_logo(height=300)
        if pm:
            title = QLabel()
            title.setPixmap(pm)
        else:  # اگر logo.png کنار برنامه نبود
            title = QLabel(COMPANY_NAME)
            tf = QFont()
            tf.setPointSize(28)
            tf.setBold(True)
            title.setFont(tf)
        title.setAlignment(Qt.AlignCenter)
        sub = QLabel("سامانه حسابداری فروش و خرید")
        sub.setAlignment(Qt.AlignCenter)
        sub.setStyleSheet(f"color: {GRAY};")
        ver = QLabel(VERSION_LABEL)
        ver.setAlignment(Qt.AlignCenter)
        ver.setLayoutDirection(Qt.LeftToRight)
        ver.setStyleSheet(f"color: {GRAY}; font-weight: bold;")

        self.manage_btn = QPushButton("مدیریت")
        self.dashboard_btn = QPushButton("داشبورد")
        self.accounts_btn = QPushButton("مدیریت حساب‌ها")
        self.sync_btn = QPushButton("همگام‌سازی")
        self.settings_btn = QPushButton("تنظیمات")
        self.dashboard_btn.clicked.connect(self._show_dashboard_menu)
        bf = QFont()
        bf.setPointSize(16)
        bf.setBold(True)
        for b in (self.manage_btn, self.dashboard_btn, self.accounts_btn, self.sync_btn, self.settings_btn):
            b.setMinimumSize(190, 110)
            b.setFont(bf)
            b.setCursor(Qt.PointingHandCursor)
        self.manage_btn.setProperty("role", "primary")
        self.accounts_btn.setProperty("role", "primary")
        self.sync_btn.setProperty("role", "primary")
        self.settings_btn.setProperty("role", "accent")

        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self.manage_btn)
        row.addSpacing(30)
        row.addWidget(self.dashboard_btn)
        row.addSpacing(30)
        row.addWidget(self.accounts_btn)
        row.addSpacing(30)
        row.addWidget(self.sync_btn)
        row.addSpacing(30)
        row.addWidget(self.settings_btn)
        row.addStretch()

        lay = QVBoxLayout(self)
        lay.addStretch()
        lay.addWidget(title)
        lay.addWidget(sub)
        lay.addWidget(ver)
        lay.addSpacing(40)
        lay.addLayout(row)
        self.sync_label = QLabel()
        self.sync_label.setAlignment(Qt.AlignCenter)
        lay.addSpacing(14)
        lay.addWidget(self.sync_label)
        lay.addStretch(1)

    def set_sync_status(self, kind, text):
        self.sync_label.setText(text)
        self.sync_label.setStyleSheet(f"color: {STATUS_COLORS.get(kind, GRAY)};")

    def _show_dashboard_menu(self):
        pos = self.dashboard_btn.mapToGlobal(self.dashboard_btn.rect().bottomLeft())
        mode = ask_dashboard_mode(self, pos)
        if mode:
            self.dashboard_requested.emit(mode)
