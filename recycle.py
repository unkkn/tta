"""سطل بازیافت: پنجره سفارش‌های حذف‌شده و پنجره آیتم‌های حذف‌شده‌ی یک سفارش."""
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from config import GRAY, KIND_IN, KIND_LABELS
from database import Database
from storage import Storage
from utils import ask_buttons, confirm, currency_label, fmt, fmt_dt, order_no


def fmt_deleted_at(ts: str) -> str:
    """زمان حذف (ذخیره‌شده به‌صورت میلادی) → تاریخ و ساعت شمسی."""
    try:
        return fmt_dt(datetime.fromisoformat(ts))
    except (ValueError, TypeError):
        return ts or ""


def _setup(table: QTableWidget):
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setAlternatingRowColors(True)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)


class TrashDialog(QDialog):
    """سفارش‌های حذف‌شده: بازیابی، حذف نهایی و خالی کردن سطل."""
    HEADERS = ["شماره", "سفارش‌دهنده", "عنوان", "تاریخ سفارش", "وضعیت", "تاریخ حذف"]

    def __init__(self, db: Database, storage: Storage, parent=None):
        super().__init__(parent)
        self.db, self.storage = db, storage
        self.changed = False
        self.setWindowTitle("سطل بازیافت")
        self.resize(900, 460)

        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        _setup(self.table)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)

        restore_btn = QPushButton("بازیابی")
        restore_btn.setProperty("role", "primary")
        purge_btn = QPushButton("حذف نهایی")
        empty_btn = QPushButton("خالی کردن سطل")
        close_btn = QPushButton("بستن")
        restore_btn.clicked.connect(self.restore_selected)
        purge_btn.clicked.connect(self.purge_selected)
        empty_btn.clicked.connect(self.empty_all)
        close_btn.clicked.connect(self.accept)
        self.table.doubleClicked.connect(self.restore_selected)
        btns = QHBoxLayout()
        for b in (restore_btn, purge_btn, empty_btn):
            btns.addWidget(b)
        btns.addStretch()
        btns.addWidget(close_btn)

        hint = QLabel(
            "سفارش‌های حذف‌شده در لیست‌ها، داشبورد و موجودی حساب‌ها حساب نمی‌شوند و فایل‌هایشان روی دیسک "
            "دست‌نخورده می‌ماند. سطل خودکار خالی نمی‌شود؛ شماره سفارش‌های داخل سطل تا حذف نهایی رزرو است."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {GRAY};")

        lay = QVBoxLayout(self)
        lay.addWidget(self.table, 1)
        lay.addWidget(hint)
        lay.addLayout(btns)
        self.load()

    def load(self):
        rows = self.db.trashed_orders()
        self.table.setRowCount(0)
        for oid, company, title, d, status, deleted_at in rows:
            r = self.table.rowCount()
            self.table.insertRow(r)
            for c, v in enumerate([order_no(oid), company, title, d, status, fmt_deleted_at(deleted_at)]):
                it = QTableWidgetItem(v)
                if c == 0:
                    it.setData(Qt.UserRole, oid)
                self.table.setItem(r, c, it)
        if rows:
            self.table.selectRow(0)
        self.setWindowTitle(f"سطل بازیافت ({len(rows)} سفارش)" if rows else "سطل بازیافت (خالی)")

    def _selected(self):
        r = self.table.currentRow()
        it = self.table.item(r, 0) if r >= 0 else None
        return it.data(Qt.UserRole) if it else None

    def restore_selected(self, *_):
        oid = self._selected()
        if oid is None:
            QMessageBox.information(self, "انتخاب", "یک سفارش را انتخاب کنید.")
            return
        self.db.restore_order(oid)
        try:
            self.storage.write_summary(oid)
        except OSError:
            pass
        self.changed = True
        self.load()

    def purge_selected(self):
        oid = self._selected()
        if oid is None:
            QMessageBox.information(self, "انتخاب", "یک سفارش را انتخاب کنید.")
            return
        if not confirm(self, "حذف نهایی",
                       "این سفارش و همه آیتم‌هایش برای همیشه از برنامه حذف می‌شود و دیگر قابل بازیابی نیست. مطمئنی؟"):
            return
        folder = self.storage.order_dir(oid)
        delete_files = False
        if folder.exists():
            delete_files = confirm(
                self, "پوشه فایل‌ها",
                "پوشه فایل‌های این سفارش هم از روی دیسک پاک شود؟\n"
                f"(اگر «خیر» بزنید، فایل‌ها سر جایشان می‌مانند)\n\n{folder}",
            )
        self.storage.purge_order(oid, delete_files)
        self.changed = True
        self.load()

    def empty_all(self):
        rows = self.db.trashed_orders()
        if not rows:
            QMessageBox.information(self, "سطل بازیافت", "سطل خالی است.")
            return
        if not confirm(self, "خالی کردن سطل",
                       f"{len(rows)} سفارش برای همیشه از برنامه حذف می‌شود و دیگر قابل بازیابی نیست. مطمئنی؟"):
            return
        has_folders = any(self.storage.order_dir(r[0]).exists() for r in rows)
        delete_files = False
        if has_folders:
            c = ask_buttons(
                self, "پوشه فایل‌ها",
                "پوشه فایل‌های این سفارش‌ها هم از روی دیسک پاک شود؟\n"
                "(اگر «پوشه‌ها بماند» را بزنید، فایل‌ها سر جایشان می‌مانند)",
                ["پوشه‌ها هم پاک شود", "پوشه‌ها بماند", "انصراف"], 1,
            )
            if c in (2, -1):
                return
            delete_files = c == 0
        for r in rows:
            self.storage.purge_order(r[0], delete_files)
        self.changed = True
        self.load()


class DeletedItemsDialog(QDialog):
    """آیتم‌های حذف‌شده‌ی یک سفارش: بازیابی یا حذف نهایی."""
    HEADERS = ["#", "نوع", "تاریخ", "حساب", "مبلغ", "شرح", "تاریخ حذف"]

    def __init__(self, db: Database, storage: Storage, order_id: int, parent=None):
        super().__init__(parent)
        self.db, self.storage, self.order_id = db, storage, order_id
        self.changed = False
        self.setWindowTitle(f"آیتم‌های حذف‌شده — سفارش {order_no(order_id)}")
        self.resize(900, 420)

        self.table = QTableWidget(0, len(self.HEADERS))
        _setup(self.table)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)

        restore_btn = QPushButton("بازیابی")
        restore_btn.setProperty("role", "primary")
        purge_btn = QPushButton("حذف نهایی")
        close_btn = QPushButton("بستن")
        restore_btn.clicked.connect(self.restore_selected)
        purge_btn.clicked.connect(self.purge_selected)
        close_btn.clicked.connect(self.accept)
        self.table.doubleClicked.connect(self.restore_selected)
        btns = QHBoxLayout()
        btns.addWidget(restore_btn)
        btns.addWidget(purge_btn)
        btns.addStretch()
        btns.addWidget(close_btn)

        hint = QLabel("آیتم‌های حذف‌شده در جمع‌ها و موجودی حساب‌ها حساب نمی‌شوند و فایل‌هایشان روی دیسک می‌ماند.")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {GRAY};")

        lay = QVBoxLayout(self)
        lay.addWidget(self.table, 1)
        lay.addWidget(hint)
        lay.addLayout(btns)
        self.load()

    def load(self):
        heads = list(self.HEADERS)
        heads[4] += f" ({currency_label()})"
        self.table.setHorizontalHeaderLabels(heads)
        rows = self.db.trashed_purchases(self.order_id)
        self.table.setRowCount(0)
        for pid, no, d, _aid, aname, amt, desc, kind, deleted_at in rows:
            r = self.table.rowCount()
            self.table.insertRow(r)
            vals = [str(no), KIND_LABELS.get(kind, ""), d, aname, fmt(amt), desc, fmt_deleted_at(deleted_at)]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 0:
                    it.setData(Qt.UserRole, pid)
                if c == 4:
                    it.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
                if c in (1, 4):
                    it.setForeground(QColor("#0a8f3c" if kind == KIND_IN else "#d11a2a"))
                self.table.setItem(r, c, it)
        if rows:
            self.table.selectRow(0)

    def _selected(self):
        r = self.table.currentRow()
        it = self.table.item(r, 0) if r >= 0 else None
        return it.data(Qt.UserRole) if it else None

    def restore_selected(self, *_):
        pid = self._selected()
        if pid is None:
            QMessageBox.information(self, "انتخاب", "یک آیتم را انتخاب کنید.")
            return
        self.db.restore_purchase(pid)
        try:
            self.storage.write_summary(self.order_id)
        except OSError:
            pass
        self.changed = True
        self.load()

    def purge_selected(self):
        pid = self._selected()
        if pid is None:
            QMessageBox.information(self, "انتخاب", "یک آیتم را انتخاب کنید.")
            return
        if not confirm(self, "حذف نهایی", "این آیتم برای همیشه حذف می‌شود و دیگر قابل بازیابی نیست. مطمئنی؟"):
            return
        n = len(self.db.attachments(self.order_id, pid))
        delete_files = False
        if n:
            delete_files = confirm(
                self, "فایل‌های آیتم",
                f"{n} فایل پیوست این آیتم هم از روی دیسک پاک شود؟\n"
                "(اگر «خیر» بزنید، فایل‌ها سر جایشان می‌مانند)",
            )
        self.storage.purge_purchase(self.order_id, pid, delete_files)
        self.changed = True
        self.load()
