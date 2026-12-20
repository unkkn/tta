"""داشبورد ماهانه و سالانه."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from database import Database
from dialogs import OrderDialog
from export_ui import ExportButton
from report_builders import dashboard_report
from storage import Storage
from theme import logo_label
from utils import currency_label, fmt, money, today_str
from widgets import DateEdit, month_names


# ------------------------------------------------------------------ داشبورد
class DashboardPage(QWidget):
    """خلاصه سفارش‌های یک ماه یا یک سال. مبنای تاریخ هر سفارش، قدیمی‌ترین تاریخ ثبت‌شده برای آن است."""
    back = Signal()
    COLS = ["سفارش‌دهنده", "عنوان", "تاریخ", "وضعیت", "درآمد", "جمع پرداخت‌ها", "سود / زیان خالص"]
    GREEN, RED = "#0a8f3c", "#d11a2a"

    def __init__(self, db: Database, storage: Storage):
        super().__init__()
        self.db = db
        self.storage = storage
        self.mode = "month"

        back_btn = QPushButton("→ صفحه اصلی")
        back_btn.clicked.connect(self.back.emit)
        self.title = QLabel()
        tf = QFont()
        tf.setPointSize(14)
        tf.setBold(True)
        self.title.setFont(tf)
        head = QHBoxLayout()
        head.addWidget(back_btn)
        head.addWidget(self.title)
        head.addStretch()
        head.addWidget(logo_label())

        # --- دوره و فیلتر وضعیت
        self.period = DateEdit(today_str())
        self.status_filter = QComboBox()
        self.status_filter.addItem("همه وضعیت‌ها")
        self.period.textChanged.connect(self.refresh)
        self.status_filter.currentIndexChanged.connect(self.refresh)
        flt = QHBoxLayout()
        flt.addWidget(QLabel("دوره:"))
        flt.addWidget(self.period)
        flt.addSpacing(24)
        flt.addWidget(QLabel("وضعیت:"))
        flt.addWidget(self.status_filter)
        flt.addStretch()
        self.export_btn = ExportButton(self._build_report, self._export_name)
        flt.addWidget(self.export_btn)
        self._snap = None

        # --- جدول سفارش‌ها
        self.table = QTableWidget(0, len(self.COLS))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.doubleClicked.connect(self.open_selected)

        # --- جدول ماه‌به‌ماه (فقط در حالت سالانه)
        self.month_table = QTableWidget(0, 5)
        self.month_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.month_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.month_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.month_table.setAlternatingRowColors(True)
        self.month_table.verticalHeader().setVisible(False)

        self.tabs = QTabWidget()
        self.tabs.addTab(self.table, "سفارش‌ها")
        self.tabs.addTab(self.month_table, "خلاصه ماه‌به‌ماه")

        # --- آمار
        self.stats_box = QGroupBox()
        sl = QVBoxLayout(self.stats_box)
        self.lbl_count = QLabel()
        self.lbl_money = QLabel()
        self.lbl_net = QLabel()
        nf = QFont()
        nf.setBold(True)
        nf.setPointSize(11)
        self.lbl_net.setFont(nf)
        self.lbl_pl = QLabel()
        self.lbl_status = QLabel()
        self.lbl_status.setWordWrap(True)
        for w in (self.lbl_count, self.lbl_money, self.lbl_net, self.lbl_pl, self.lbl_status):
            sl.addWidget(w)
        self.lbl_note = QLabel()
        self.lbl_note.setStyleSheet("color: gray;")
        self.lbl_note.setWordWrap(True)

        lay = QVBoxLayout(self)
        lay.addLayout(head)
        lay.addLayout(flt)
        lay.addWidget(self.tabs, 1)
        lay.addWidget(self.stats_box)
        lay.addWidget(self.lbl_note)

        self.set_mode("month")

    # --- ورود به صفحه
    def set_mode(self, mode: str):
        self.mode = mode
        self.title.setText("داشبورد ماهانه" if mode == "month" else "داشبورد سالانه")
        self.period.blockSignals(True)
        self.period.setText(today_str())
        self.period.blockSignals(False)
        self.period.set_visible_parts(month=(mode == "month"), day=False)
        self.status_filter.blockSignals(True)
        self.status_filter.clear()
        self.status_filter.addItem("همه وضعیت‌ها")
        self.status_filter.addItems(self.db.status_names())
        self.status_filter.setCurrentIndex(0)
        self.status_filter.blockSignals(False)
        self.tabs.setTabVisible(1, mode == "year")
        self.tabs.setCurrentIndex(0)
        self.refresh()

    @staticmethod
    def _item(text, left=False, color=None, bold=False):
        it = QTableWidgetItem(text)
        if left:
            it.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        if color:
            it.setForeground(QColor(color))
        if bold:
            f = it.font()
            f.setBold(True)
            it.setFont(f)
        return it

    def refresh(self, *_):
        y, m, _d = self.period.ymd()
        names = month_names()
        status = self.status_filter.currentText() if self.status_filter.currentIndex() > 0 else None
        unit = currency_label()

        rows, no_date = [], 0
        for r in self.db.orders_with_base_date():
            base = r[6]
            if base is None:
                no_date += 1
                continue
            if base[0] != y or (self.mode == "month" and base[1] != m):
                continue
            if status and r[3] != status:
                continue
            rows.append(r)
        rows.sort(key=lambda r: (r[6], r[0]))
        counted = rows

        # --- جدول سفارش‌ها
        heads = list(self.COLS)
        for i in (4, 5, 6):
            heads[i] = f"{heads[i]} ({unit})"
        self.table.setHorizontalHeaderLabels(heads)
        self.table.setRowCount(0)
        for oid, company, title, st, income, cost, base in rows:
            profit = income - cost
            vals = [company, title, f"{base[0]:04d}/{base[1]:02d}/{base[2]:02d}", st,
                    fmt(income), fmt(cost), fmt(profit)]
            r = self.table.rowCount()
            self.table.insertRow(r)
            for c, v in enumerate(vals):
                color = None
                if c == 6:
                    color = self.GREEN if profit >= 0 else self.RED
                it = self._item(v, left=c >= 4, color=color)
                if c == 0:
                    it.setData(Qt.UserRole, oid)
                self.table.setItem(r, c, it)

        # --- آمار
        inc = sum(r[4] for r in counted)
        cost = sum(r[5] for r in counted)
        net = inc - cost
        win = sum(1 for r in counted if r[4] - r[5] > 0)
        loss = sum(1 for r in counted if r[4] - r[5] < 0)
        even = len(counted) - win - loss
        period_name = f"{names[m - 1]} {y}" if self.mode == "month" else f"سال {y}"
        self._snap = (self.mode, period_name, status, rows, names, no_date)
        self.stats_box.setTitle(f"آمار {period_name}")
        count_txt = f"تعداد سفارش‌ها: {len(counted)}"
        self.lbl_count.setText(count_txt)
        self.lbl_money.setText(f"جمع درآمد: {money(inc)}    |    جمع پرداخت‌ها: {money(cost)}")
        self.lbl_net.setText(f"سود / زیان خالص: {money(net)}")
        self.lbl_net.setStyleSheet(f"color: {self.GREEN if net >= 0 else self.RED};")
        self.lbl_pl.setText(f"سفارش‌های سودده: {win}    |    زیان‌ده: {loss}    |    سر به سر: {even}")
        order = self.db.status_names()
        order += sorted({r[3] for r in rows} - set(order))
        counts = {s: sum(1 for r in rows if r[3] == s) for s in order}
        self.lbl_status.setText(
            "تفکیک وضعیت:  " + "    |    ".join(f"{s}: {n}" for s, n in counts.items() if n) if rows
            else "تفکیک وضعیت:  —"
        )
        self.lbl_note.setText(
            f"{no_date} سفارش هیچ تاریخ معتبری ندارد و در داشبورد نمی‌آید." if no_date else ""
        )
        self.lbl_note.setVisible(bool(no_date))

        # --- خلاصه ماه‌به‌ماه
        self.month_table.setHorizontalHeaderLabels(
            ["ماه", "تعداد سفارش", f"درآمد ({unit})", f"جمع پرداخت‌ها ({unit})", f"سود / زیان ({unit})"]
        )
        by_month = {mo: [0, 0, 0] for mo in range(1, 13)}
        for r in counted:
            b = by_month[r[6][1]]
            b[0] += 1
            b[1] += r[4]
            b[2] += r[5]
        self.month_table.setRowCount(0)
        totals = [0, 0, 0]
        for mo in list(range(1, 13)) + [None]:
            if mo is None:
                n, i, c = totals
                label, bold = "جمع سال", True
            else:
                n, i, c = by_month[mo]
                label, bold = names[mo - 1], False
                totals = [totals[0] + n, totals[1] + i, totals[2] + c]
            p = i - c
            vals = [label, str(n), fmt(i), fmt(c), fmt(p)]
            r = self.month_table.rowCount()
            self.month_table.insertRow(r)
            for col, v in enumerate(vals):
                color = (self.GREEN if p >= 0 else self.RED) if col == 4 and n else None
                self.month_table.setItem(r, col, self._item(v, left=col >= 1, color=color, bold=bold))

    # --- خروجی (جدول و آمار دوره‌ی انتخاب‌شده)
    def _build_report(self):
        return dashboard_report(*self._snap)

    def _export_name(self):
        return f"{'داشبورد ماهانه' if self.mode == 'month' else 'داشبورد سالانه'} {self._snap[1]}"

    def open_selected(self, *_):
        r = self.table.currentRow()
        if r < 0:
            return
        oid = self.table.item(r, 0).data(Qt.UserRole)
        OrderDialog(self.db, self.storage, oid, self).exec()
        self.refresh()
