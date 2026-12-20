"""صفحه مدیریت (لیست سفارش‌ها)."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QTableWidget, QVBoxLayout, QWidget,
)

from database import Database
from dialogs import OrderDialog
from export_ui import ExportButton
from recycle import TrashDialog
from report_builders import orders_report
from storage import Storage
from theme import logo_label
from utils import confirm, currency_label, fmt, money, order_no, parse_ymd
from widgets import SortItem


class OrdersPage(QWidget):
    back = Signal()
    HEADERS = ["شماره", "سفارش‌دهنده", "عنوان", "تاریخ", "وضعیت", "درآمد", "جمع پرداخت‌ها", "سود خالص"]

    def __init__(self, db: Database, storage: Storage):
        super().__init__()
        self.db = db
        self.storage = storage

        back_btn = QPushButton("→ صفحه اصلی")
        back_btn.clicked.connect(self.back.emit)
        title = QLabel("لیست سفارش‌ها")
        tf = QFont()
        tf.setPointSize(14)
        tf.setBold(True)
        title.setFont(tf)
        head = QHBoxLayout()
        head.addWidget(back_btn)
        head.addWidget(title)
        head.addStretch()
        head.addWidget(logo_label())

        self.search = QLineEdit()
        self.search.setPlaceholderText("جستجو (سفارش‌دهنده، عنوان، وضعیت)...")
        self.search.textChanged.connect(self.load)
        new_btn = QPushButton("＋ سفارش جدید")
        new_btn.setProperty("role", "accent")
        open_btn = QPushButton("باز کردن")
        del_btn = QPushButton("حذف سفارش")
        self.trash_btn = QPushButton("سطل بازیافت")
        self.export_btn = ExportButton(self._build_report, lambda: "لیست سفارش‌ها")
        self.trash_btn.clicked.connect(self.open_trash)
        new_btn.clicked.connect(self.new_order)
        open_btn.clicked.connect(self.open_selected)
        del_btn.clicked.connect(self.delete_selected)
        top = QHBoxLayout()
        top.addWidget(new_btn)
        top.addWidget(open_btn)
        top.addWidget(del_btn)
        top.addWidget(self.trash_btn)
        top.addWidget(self.export_btn)
        top.addWidget(self.search, 1)

        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.doubleClicked.connect(self.open_selected)
        # مرتب‌سازی با کلیک روی عنوان ستون (کلیک اول صعودی، کلیک دوباره نزولی)
        hh = self.table.horizontalHeader()
        hh.setSectionsClickable(True)
        hh.sectionClicked.connect(self._on_header_clicked)
        self._sort_col = 0
        self._sort_desc = True  # پیش‌فرض: جدیدترین سفارش اول

        self.totals = QLabel()
        f = QFont()
        f.setBold(True)
        self.totals.setFont(f)

        lay = QVBoxLayout(self)
        lay.addLayout(head)
        lay.addLayout(top)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.totals)
        self.load()

    def _on_header_clicked(self, col: int):
        if col == self._sort_col:
            self._sort_desc = not self._sort_desc
        else:
            self._sort_col, self._sort_desc = col, False
        self._apply_sort()

    def _apply_sort(self):
        self.table.sortItems(self._sort_col, Qt.DescendingOrder if self._sort_desc else Qt.AscendingOrder)
        heads = list(self.HEADERS)
        for i in (5, 6, 7):
            heads[i] = f"{heads[i]} ({currency_label()})"
        heads[self._sort_col] += "  ▼" if self._sort_desc else "  ▲"
        self.table.setHorizontalHeaderLabels(heads)

    def load(self, *_):
        rows = self.db.orders_summary(self.search.text().strip())
        self._rows = {r[0]: r for r in rows}
        n_trash = len(self.db.trashed_orders())
        self.trash_btn.setText(f"سطل بازیافت ({n_trash})" if n_trash else "سطل بازیافت")
        sel = self._selected_id() if self.table.rowCount() else None
        self.table.setRowCount(0)
        sum_inc = sum_cost = 0
        for oid, company, title, d, status, income, cost in rows:
            profit = income - cost
            sum_inc += income
            sum_cost += cost
            r = self.table.rowCount()
            self.table.insertRow(r)
            vals = [order_no(oid), company, title, d, status, fmt(income), fmt(cost), fmt(profit)]
            sort_keys = [
                oid, company.casefold(), title.casefold(), parse_ymd(d) or (0, 0, 0),
                status.casefold(), income, cost, profit,
            ]
            for c, v in enumerate(vals):
                it = SortItem(v)
                it.setData(SortItem.SORT_ROLE, sort_keys[c])
                if c == 0:
                    it.setData(Qt.UserRole, oid)
                if c >= 5:
                    it.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
                if c == 7:
                    it.setForeground(QColor("#0a8f3c" if profit >= 0 else "#d11a2a"))
                self.table.setItem(r, c, it)
        self._apply_sort()
        if sel is not None:  # انتخاب قبلی بعد از بازخوانی حفظ شود
            for r in range(self.table.rowCount()):
                if self.table.item(r, 0).data(Qt.UserRole) == sel:
                    self.table.selectRow(r)
                    break
        net = sum_inc - sum_cost
        self.totals.setText(
            f"جمع درآمد: {money(sum_inc)}    |    جمع پرداخت‌ها: {money(sum_cost)}    |    سود خالص کل: {money(net)}"
        )

    def _selected_id(self):
        r = self.table.currentRow()
        return self.table.item(r, 0).data(Qt.UserRole) if r >= 0 else None

    def new_order(self):
        OrderDialog(self.db, self.storage, None, self).exec()
        self.load()

    def open_selected(self, *_):
        oid = self._selected_id()
        if oid is None:
            QMessageBox.information(self, "انتخاب", "یک سفارش را انتخاب کنید.")
            return
        OrderDialog(self.db, self.storage, oid, self).exec()
        self.load()

    def delete_selected(self):
        """حذف نرم: سفارش به سطل بازیافت می‌رود و فایل‌های روی دیسک دست‌نخورده می‌مانند."""
        oid = self._selected_id()
        if oid is None:
            QMessageBox.information(self, "انتخاب", "یک سفارش را انتخاب کنید.")
            return
        if not confirm(self, "حذف سفارش",
                       "این سفارش به سطل بازیافت منتقل می‌شود (فایل‌هایش روی دیسک می‌ماند و هر وقت خواستید "
                       "بازیابی می‌شود). ادامه می‌دهید؟", default_yes=True):
            return
        self.db.trash_order(oid)
        self.load()

    def open_trash(self):
        TrashDialog(self.db, self.storage, self).exec()
        self.load()

    # --- خروجی (به ترتیب فعلی جدول)
    def _build_report(self):
        rows = []
        for r in range(self.table.rowCount()):
            oid = self.table.item(r, 0).data(Qt.UserRole)
            if oid in self._rows:
                rows.append(self._rows[oid])
        return orders_report(rows, self.search.text().strip())
