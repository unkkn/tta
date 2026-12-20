"""نمایش فایل‌هایی که چون از حد مجاز همگام‌سازی بزرگ‌ترند به گیت‌هاب ارسال نمی‌شوند."""
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from config import SYNC_MAX_FILE, SYNC_RED
from utils import human_size

_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def max_size_text() -> str:
    return f"{SYNC_MAX_FILE // (1024 * 1024)} مگابایت".translate(_FA)


def reason_text() -> str:
    return (
        f"حجم این فایل‌ها از حد مجاز همگام‌سازی ({max_size_text()}) بیشتر است، برای همین به گیت‌هاب ارسال نمی‌شوند "
        "(بقیه فایل‌ها و دیتابیس ارسال شده‌اند). خودِ فایل‌ها روی دیسک سر جایشان هستند.\n"
        "برای حل مشکل، فایل را کوچک‌تر کنید (فشرده‌سازی یا کاهش کیفیت) یا از پوشه سفارش بیرون ببرید؛ "
        "بعد از آن این فهرست و وضعیت قرمز خودکار برطرف می‌شود."
    )


def split_rel(rel: str):
    """مسیر نسبی → (نام پوشه سفارش، نام فایل)"""
    parts = rel.split("/")
    return (parts[0] if len(parts) > 1 else "—"), parts[-1]


class UnsyncedTable(QTableWidget):
    HEADERS = ["سفارش", "نام فایل", "حجم"]

    def __init__(self, parent=None):
        super().__init__(0, len(self.HEADERS), parent)
        self.setHorizontalHeaderLabels(self.HEADERS)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)

    def fill(self, items):
        """items: [(مسیر نسبی، حجم به بایت)]"""
        self.setRowCount(0)
        for rel, size in items:
            order, name = split_rel(rel)
            r = self.rowCount()
            self.insertRow(r)
            for c, text in enumerate([order, name, human_size(size)]):
                it = QTableWidgetItem(text)
                it.setToolTip(rel)
                if c == 2:
                    it.setForeground(QColor(SYNC_RED))
                self.setItem(r, c, it)


class UnsyncedFilesDialog(QDialog):
    def __init__(self, items, parent=None):
        super().__init__(parent)
        self.setWindowTitle("فایل‌های همگام‌نشده")
        self.resize(760, 380)
        head = QLabel(f"خطا: {len(items)} فایل همگام نشد")
        head.setStyleSheet(f"color: {SYNC_RED}; font-weight: bold; font-size: 12pt;")
        why = QLabel(reason_text())
        why.setWordWrap(True)
        table = UnsyncedTable()
        table.fill(items)
        ok = QPushButton("متوجه شدم")
        ok.setProperty("role", "primary")
        ok.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(ok)
        lay = QVBoxLayout(self)
        lay.addWidget(head)
        lay.addWidget(why)
        lay.addWidget(table, 1)
        lay.addLayout(row)
