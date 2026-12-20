"""صفحه مدیریت حساب‌ها."""
import sqlite3

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from config import GRAY, KIND_IN, KIND_LABELS
from database import Database
from dialogs import AccountDialog, OrderDialog
from export_ui import ExportButton
from report_builders import account_report
from storage import Storage
from theme import logo_label
from utils import confirm, currency_label, fmt, fmt_signed, order_no


class AccountsPage(QWidget):
    """موجودی اولیه + گردش و موجودی لحظه‌ای هر حساب (بر اساس آیتم‌های سفارش‌ها)."""
    back = Signal()
    ACC_HEADERS = ["حساب", "موجودی اولیه", "جمع واریزی‌ها", "جمع پرداختی‌ها", "موجودی فعلی"]
    MOV_HEADERS = ["تاریخ", "سفارش", "آیتم", "شرح", "تغییر موجودی", "موجودی بعد از آن"]
    GREEN, RED = "#0a8f3c", "#d11a2a"

    def __init__(self, db: Database, storage: Storage):
        super().__init__()
        self.db = db
        self.storage = storage

        back_btn = QPushButton("→ صفحه اصلی")
        back_btn.clicked.connect(self.back.emit)
        title = QLabel("مدیریت حساب‌ها")
        tf = QFont()
        tf.setPointSize(14)
        tf.setBold(True)
        title.setFont(tf)
        head = QHBoxLayout()
        head.addWidget(back_btn)
        head.addWidget(title)
        head.addStretch()
        head.addWidget(logo_label())

        new_btn = QPushButton("＋ حساب جدید")
        new_btn.setProperty("role", "accent")
        edit_btn = QPushButton("ویرایش نام / موجودی اولیه")
        del_btn = QPushButton("حذف حساب")
        new_btn.clicked.connect(self.add_account)
        edit_btn.clicked.connect(self.edit_account)
        del_btn.clicked.connect(self.delete_account)
        top = QHBoxLayout()
        top.addWidget(new_btn)
        top.addWidget(edit_btn)
        top.addWidget(del_btn)
        top.addStretch()
        self.export_btn = ExportButton(self._build_report, self._export_name, text="خروجی گردش حساب")
        top.addWidget(self.export_btn)
        self._mov = None   # (aid, نام، موجودی اولیه، ردیف‌های گردش قدیمی→جدید)

        self.acc_table = QTableWidget(0, len(self.ACC_HEADERS))
        self._setup_table(self.acc_table)
        self.acc_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.acc_table.currentCellChanged.connect(lambda *_: self.load_movements())
        self.acc_table.doubleClicked.connect(self.edit_account)

        self.total_lbl = QLabel()
        bf = QFont()
        bf.setBold(True)
        self.total_lbl.setFont(bf)

        self.mov_box = QGroupBox("گردش حساب")
        self.mov_table = QTableWidget(0, len(self.MOV_HEADERS))
        self._setup_table(self.mov_table)
        self.mov_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.mov_table.doubleClicked.connect(self.open_order)
        hint = QLabel("برای دیدن یا ویرایش یک سفارش، روی ردیف آن دوبار کلیک کنید.")
        hint.setStyleSheet(f"color: {GRAY};")
        ml = QVBoxLayout(self.mov_box)
        ml.addWidget(self.mov_table)
        ml.addWidget(hint)

        lay = QVBoxLayout(self)
        lay.addLayout(head)
        lay.addLayout(top)
        lay.addWidget(self.acc_table, 2)
        lay.addWidget(self.total_lbl)
        lay.addWidget(self.mov_box, 3)

    @staticmethod
    def _setup_table(t: QTableWidget):
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.SingleSelection)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setVisible(False)

    @staticmethod
    def _cell(text, num=False, color=None, bold=False):
        it = QTableWidgetItem(text)
        if num:
            it.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        if color:
            it.setForeground(QColor(color))
        if bold:
            f = it.font()
            f.setBold(True)
            it.setFont(f)
        return it

    def _color(self, n):
        return self.GREEN if n >= 0 else self.RED

    # --- بارگذاری
    def refresh(self):
        self.load_accounts()

    def load_accounts(self, select_id=None):
        keep = select_id if select_id is not None else self._selected_id()
        unit = currency_label()
        heads = list(self.ACC_HEADERS)
        for i in range(1, 5):
            heads[i] += f" ({unit})"
        self.acc_table.setHorizontalHeaderLabels(heads)
        totals = self.db.account_totals()
        self.acc_table.blockSignals(True)
        self.acc_table.setRowCount(0)
        grand = 0
        for aid, name, opening in self.db.accounts_full():
            got, spent = totals.get(aid, (0, 0))
            live = opening + got - spent
            grand += live
            r = self.acc_table.rowCount()
            self.acc_table.insertRow(r)
            first = self._cell(name)
            first.setData(Qt.UserRole, aid)
            first.setData(Qt.UserRole + 1, opening)
            self.acc_table.setItem(r, 0, first)
            self.acc_table.setItem(r, 1, self._cell(fmt_signed(opening), num=True))
            self.acc_table.setItem(r, 2, self._cell(fmt_signed(got), num=True, color=self.GREEN if got else None))
            self.acc_table.setItem(r, 3, self._cell(fmt_signed(spent), num=True, color=self.RED if spent else None))
            self.acc_table.setItem(r, 4, self._cell(fmt_signed(live), num=True, color=self._color(live), bold=True))
        self.total_lbl.setText(f"جمع موجودی همه حساب‌ها: \u200e{fmt(grand)} {unit}")
        row = 0
        for r in range(self.acc_table.rowCount()):
            if self.acc_table.item(r, 0).data(Qt.UserRole) == keep:
                row = r
                break
        if self.acc_table.rowCount():
            self.acc_table.setCurrentCell(row, 0)
        self.acc_table.blockSignals(False)
        self.load_movements()

    def _selected_id(self):
        r = self.acc_table.currentRow()
        if r < 0 or self.acc_table.item(r, 0) is None:
            return None
        return self.acc_table.item(r, 0).data(Qt.UserRole)

    def load_movements(self):
        self.mov_table.setRowCount(0)
        aid = self._selected_id()
        self._mov = None
        self.export_btn.setEnabled(aid is not None)
        if aid is None:
            self.mov_box.setTitle("گردش حساب")
            return
        r = self.acc_table.currentRow()
        name = self.acc_table.item(r, 0).text()
        opening = self.acc_table.item(r, 0).data(Qt.UserRole + 1)
        self.mov_box.setTitle(f"گردش حساب «{name}» — موجودی لحظه‌ای ({currency_label()})")
        heads = list(self.MOV_HEADERS)
        heads[4] += f" ({currency_label()})"
        heads[5] += f" ({currency_label()})"
        self.mov_table.setHorizontalHeaderLabels(heads)

        rows = []   # قدیمی → جدید، با موجودی پس از هر ردیف
        bal = opening
        for pid, oid, company, otitle, no, d, kind, amt, desc in self.db.account_movements(aid):
            delta = amt if kind == KIND_IN else -amt
            bal += delta
            label = " - ".join(x for x in (order_no(oid), company, otitle) if x)
            kind_txt = KIND_LABELS.get(kind, "")
            item_txt = f"مبلغ سفارش ({kind_txt})" if no == 0 else f"{no} ({kind_txt})"
            rows.append((oid, d, label, item_txt, desc, delta, bal))
        self._mov = (aid, name, opening,
                     [(d, label, item_txt, desc, delta, bal) for _o, d, label, item_txt, desc, delta, bal in rows])
        # جدیدترین بالا؛ ردیف «موجودی اولیه» پایین
        for oid, d, label, item_txt, desc, delta, bal in reversed(rows):
            r = self.mov_table.rowCount()
            self.mov_table.insertRow(r)
            first = self._cell(d)
            first.setData(Qt.UserRole, oid)
            self.mov_table.setItem(r, 0, first)
            self.mov_table.setItem(r, 1, self._cell(label))
            self.mov_table.setItem(r, 2, self._cell(item_txt))
            self.mov_table.setItem(r, 3, self._cell(desc))
            self.mov_table.setItem(r, 4, self._cell(fmt_signed(delta, plus=True), num=True, color=self._color(delta)))
            self.mov_table.setItem(r, 5, self._cell(fmt_signed(bal), num=True, color=self._color(bal), bold=True))
        r = self.mov_table.rowCount()
        self.mov_table.insertRow(r)
        self.mov_table.setItem(r, 0, self._cell("—"))
        self.mov_table.setItem(r, 1, self._cell("موجودی اولیه", bold=True))
        for c in (2, 3, 4):
            self.mov_table.setItem(r, c, self._cell(""))
        self.mov_table.setItem(r, 5, self._cell(fmt_signed(opening), num=True, color=self._color(opening), bold=True))

    # --- خروجی گردش حساب انتخاب‌شده (قدیمی‌ترین اول)
    def _build_report(self):
        _aid, name, opening, rows = self._mov
        return account_report(name, opening, rows)

    def _export_name(self):
        return f"گردش حساب {self._mov[1]}" if self._mov else "گردش حساب"

    # --- عملیات
    def open_order(self, *_):
        r = self.mov_table.currentRow()
        it = self.mov_table.item(r, 0) if r >= 0 else None
        oid = it.data(Qt.UserRole) if it else None
        if oid is None:
            return
        OrderDialog(self.db, self.storage, oid, self).exec()
        self.load_accounts()

    def add_account(self):
        dlg = AccountDialog(self, new=True)
        if not dlg.exec():
            return
        name, opening = dlg.result_data()
        try:
            aid = self.db.add_account(name, opening)
        except sqlite3.IntegrityError:
            QMessageBox.warning(self, "تکراری", "حسابی با این نام وجود دارد.")
            return
        self.load_accounts(select_id=aid)

    def edit_account(self, *_):
        aid = self._selected_id()
        if aid is None:
            QMessageBox.information(self, "انتخاب", "یک حساب را انتخاب کنید.")
            return
        r = self.acc_table.currentRow()
        old_name = self.acc_table.item(r, 0).text()
        old_open = self.acc_table.item(r, 0).data(Qt.UserRole + 1)
        dlg = AccountDialog(self, old_name, old_open, new=False)
        if not dlg.exec():
            return
        name, opening = dlg.result_data()
        try:
            if name != old_name:
                self.db.rename_account(aid, name)
            self.db.set_account_opening(aid, opening)
        except sqlite3.IntegrityError:
            QMessageBox.warning(self, "تکراری", "حسابی با این نام وجود دارد.")
            return
        self.storage.refresh_all_summaries()
        self.load_accounts(select_id=aid)

    def delete_account(self):
        aid = self._selected_id()
        if aid is None:
            return
        name = self.acc_table.item(self.acc_table.currentRow(), 0).text()
        n = self.db.account_usage().get(aid, 0)
        if n:
            QMessageBox.warning(
                self, "قابل حذف نیست",
                f"حساب «{name}» در {n} آیتم/سفارش استفاده شده و حذف نمی‌شود.\n"
                "می‌توانید نام آن را ویرایش کنید.",
            )
            return
        if confirm(self, "حذف حساب", f"حساب «{name}» حذف شود؟"):
            self.db.delete_account(aid)
            self.load_accounts()
