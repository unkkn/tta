"""پنجره‌های سفارش، آیتم و حساب."""
import shutil

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout,
)

from config import KIND_IN, KIND_LABELS, KIND_OUT
from database import Database
from export_ui import ExportButton
from recycle import DeletedItemsDialog
from report_builders import order_summary_report
from storage import Storage
from utils import (
    ask_buttons, confirm, currency_label, fmt, fmt_signed, make_form, money, open_path,
    order_no, today_str,
)
from widgets import AttachmentsWidget, DateEdit, MoneyEdit, StatCard


# ------------------------------------------------------------------ دیالوگ آیتم سفارش
class PurchaseDialog(QDialog):
    def __init__(self, parent, accounts, data=None, existing_files=None):
        """data: (id, no, date, account_id, account_name, amount, description, kind)"""
        super().__init__(parent)
        self.setWindowTitle("آیتم سفارش")
        self.resize(660, 660)
        self.setSizeGripEnabled(True)

        self.date_edit = DateEdit(data[2] if data else today_str())
        self.kind = QComboBox()
        for k in (KIND_OUT, KIND_IN):
            self.kind.addItem(KIND_LABELS[k], k)
        if data:
            self.kind.setCurrentIndex(max(0, self.kind.findData(data[7])))
        self.lbl_account = QLabel()
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.account = QComboBox()
        for aid, name in accounts:
            self.account.addItem(name, aid)
        self.amount = MoneyEdit(data[5] if data else 0)
        self.desc = QPlainTextEdit(data[6] if data else "")
        self.desc.setMinimumHeight(70)
        if data:
            i = self.account.findData(data[3])
            if i >= 0:
                self.account.setCurrentIndex(i)

        form = make_form()
        form.addRow("نوع:", self.kind)
        form.addRow("تاریخ:", self.date_edit)
        form.addRow(self.lbl_account, self.account)
        form.addRow(f"مبلغ ({currency_label()}):", self.amount)
        form.addRow("شرح:", self.desc)
        self._kind_changed()

        self.files = AttachmentsWidget("فایل‌های این آیتم (عکس، فیش، فاکتور، ...)")
        self.files.set_existing(existing_files or [])

        ok = QPushButton("ذخیره")
        ok.setProperty("role", "primary")
        ok.setDefault(True)
        cancel = QPushButton("انصراف")
        ok.clicked.connect(self._accept)
        cancel.clicked.connect(self.reject)
        btns = QHBoxLayout()
        btns.addStretch()
        btns.addWidget(cancel)
        btns.addWidget(ok)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.files, 1)
        lay.addLayout(btns)

    def _kind_changed(self, *_):
        self.lbl_account.setText("از حساب:" if self.kind.currentData() == KIND_OUT else "به حساب:")

    def _accept(self):
        if self.amount.value() <= 0:
            QMessageBox.warning(self, "خطا", "مبلغ را وارد کنید.")
            return
        self.accept()

    def result_data(self):
        return (
            self.date_edit.text().strip(),
            self.account.currentData(),
            self.amount.value(),
            self.desc.toPlainText().strip(),
            self.kind.currentData(),
        )


# ------------------------------------------------------------------ پروفایل سفارش
class OrderDialog(QDialog):
    def __init__(self, db: Database, storage: Storage, order_id=None, parent=None):
        super().__init__(parent)
        self.db = db
        self.storage = storage
        self.order_id = order_id
        self._dirty = False
        self.p_rows = {}
        self.resize(1100, 900)
        self.setSizeGripEnabled(True)

        # --- اطلاعات سفارش
        self.company = QLineEdit()
        self.company.setPlaceholderText("مثلاً: شرکت ایکس")
        self.title = QLineEdit()
        self.title.setPlaceholderText("عنوان سفارش / شماره مناقصه")
        self.date_edit = DateEdit(today_str())
        self.status = QComboBox()
        self.status.addItems(db.status_names())
        self.income = MoneyEdit()
        self.income_acc = QComboBox()
        self.income_acc.addItem("— بدون حساب (روی موجودی حساب‌ها اثر نکند) —", None)
        for aid, aname in db.list_accounts():
            self.income_acc.addItem(aname, aid)
        self.deposit_on = db.deposit_enabled()
        self.deposit = MoneyEdit()
        self._stored_deposit = 0
        self.notes = QPlainTextEdit()
        self.notes.setMinimumHeight(60)

        info = QGroupBox("اطلاعات سفارش")
        form = make_form(info)
        form.addRow("سفارش‌دهنده:", self.company)
        form.addRow("عنوان:", self.title)
        form.addRow("تاریخ:", self.date_edit)
        form.addRow("وضعیت:", self.status)
        form.addRow(f"درآمد - مبلغ سفارش ({currency_label()}):", self.income)
        form.addRow("واریز مبلغ سفارش به حساب:", self.income_acc)
        self.lbl_deposit = QLabel(f"بیعانه ({currency_label()}):")
        form.addRow(self.lbl_deposit, self.deposit)
        self.lbl_deposit.setVisible(self.deposit_on)
        self.deposit.setVisible(self.deposit_on)
        form.addRow("توضیحات:", self.notes)

        # --- فایل‌های سفارش
        self.files = AttachmentsWidget("فایل‌های سفارش (عکس، فیش واریزی، ...)")

        top = QHBoxLayout()
        top.addWidget(info, 1)
        top.addWidget(self.files, 1)

        self.save_btn = QPushButton("ذخیره اطلاعات و فایل‌های سفارش")
        self.save_btn.setProperty("role", "primary")
        self.save_btn.clicked.connect(self.save_info)
        self.folder_btn = QPushButton("باز کردن پوشه سفارش")
        self.folder_btn.clicked.connect(self.open_folder)
        self.export_btn = ExportButton(self._build_summary_report, lambda: f"خلاصه سفارش {order_no(self.order_id)}",
                                       formats=("pdf",), text="خروجی PDF خلاصه سفارش",
                                       guard=self._before_export)
        self.saved_lbl = QLabel("")
        self.saved_lbl.setStyleSheet("color: #0a8f3c;")
        save_row = QHBoxLayout()
        save_row.addWidget(self.save_btn)
        save_row.addWidget(self.folder_btn)
        save_row.addWidget(self.export_btn)
        save_row.addWidget(self.saved_lbl)
        save_row.addStretch()

        # --- آیتم‌ها
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["#", "نوع", "تاریخ", "حساب", f"مبلغ ({currency_label()})", "شرح", "فایل"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.doubleClicked.connect(self.edit_purchase)

        self.add_btn = QPushButton("＋ افزودن آیتم")
        self.add_btn.setProperty("role", "accent")
        self.edit_btn = QPushButton("ویرایش")
        self.del_btn = QPushButton("حذف")
        self.trash_btn = QPushButton("آیتم‌های حذف‌شده")
        self.trash_btn.clicked.connect(self.show_deleted_items)
        self.add_btn.clicked.connect(self.add_purchase)
        self.edit_btn.clicked.connect(self.edit_purchase)
        self.del_btn.clicked.connect(self.delete_purchase)
        pbtns = QHBoxLayout()
        for b in (self.add_btn, self.edit_btn, self.del_btn):
            pbtns.addWidget(b)
        pbtns.addStretch()
        pbtns.addWidget(self.trash_btn)

        self.purchases_box = QGroupBox("آیتم‌های این سفارش")
        self.purchases_box.setMinimumHeight(190)
        pl = QVBoxLayout(self.purchases_box)
        pl.addLayout(pbtns)
        pl.addWidget(self.table)

        # --- خلاصه مالی
        self.card_income = StatCard("درآمد کل")
        self.card_cost = StatCard("جمع پرداخت‌ها")
        self.card_deposit = StatCard("بیعانه دریافتی")
        self.card_rest = StatCard("مانده مبلغ سفارش")
        self.card_profit = StatCard("سود / زیان خالص", big=True)
        self.card_deposit.setVisible(self.deposit_on)
        self.card_rest.setVisible(self.deposit_on)
        cards = QHBoxLayout()
        cards.setSpacing(10)
        for card, stretch in ((self.card_income, 3), (self.card_cost, 2), (self.card_deposit, 2),
                              (self.card_rest, 2), (self.card_profit, 3)):
            cards.addWidget(card, stretch)

        self.acc_table = QTableWidget(0, 4)
        self.acc_table.setHorizontalHeaderLabels(["حساب", "واریز", "پرداخت", "خالص"])
        self.acc_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.acc_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.acc_table.setAlternatingRowColors(True)
        self.acc_table.verticalHeader().setVisible(False)
        self.acc_table.verticalHeader().setDefaultSectionSize(28)
        self.acc_table.horizontalHeader().setFixedHeight(32)
        self.acc_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.acc_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)

        summary = QGroupBox("خلاصه مالی")
        sl = QVBoxLayout(summary)
        sl.setSpacing(10)
        sl.addLayout(cards)
        sl.addWidget(self.acc_table)

        close = QPushButton("بستن")
        close.clicked.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addLayout(save_row)
        lay.addWidget(self.purchases_box, 1)
        lay.addWidget(summary)
        lay.addWidget(close)

        # --- بارگذاری
        if order_id is not None:
            c, t, d, s, inc, n = db.get_order(order_id)
            self.company.setText(c)
            self.title.setText(t)
            self.date_edit.setText(d)
            if self.status.findText(s) < 0:  # وضعیتی که دیگر در لیست نیست، از دست نرود
                self.status.addItem(s)
            self.status.setCurrentText(s)
            self.income.setText(fmt(inc) if inc else "")
            acc_id, dep = db.order_extra(order_id)
            if acc_id is not None:
                i = self.income_acc.findData(acc_id)
                if i >= 0:
                    self.income_acc.setCurrentIndex(i)
            self._stored_deposit = dep
            self.deposit.setText(fmt(dep) if dep else "")
            self.notes.setPlainText(n)
            self.reload_order_files()
        self.load_purchases()
        self._update_state()

        self.income.textChanged.connect(self.refresh_summary)
        self.deposit.textChanged.connect(self.refresh_summary)
        self.income_acc.currentIndexChanged.connect(self.refresh_summary)
        self.income_acc.currentIndexChanged.connect(self._mark_dirty)
        for w in (self.company, self.title, self.date_edit, self.income, self.deposit):
            w.textChanged.connect(self._mark_dirty)
        self.notes.textChanged.connect(self._mark_dirty)
        self.status.currentIndexChanged.connect(self._mark_dirty)
        self.files.changed.connect(self._mark_dirty)
        self._dirty = False

    # --- وضعیت فرم
    def _mark_dirty(self, *_):
        self._dirty = True
        self.saved_lbl.setText("")

    def _update_state(self):
        saved = self.order_id is not None
        self.purchases_box.setEnabled(saved)
        self.folder_btn.setEnabled(saved)
        self.export_btn.setEnabled(saved)
        self.purchases_box.setTitle(
            "آیتم‌های این سفارش" if saved
            else "آیتم‌های این سفارش (اول اطلاعات سفارش را ذخیره کنید)"
        )
        if saved:
            c = self.company.text().strip()
            self.setWindowTitle(f"سفارش {order_no(self.order_id)} - {c}")
        else:
            self.setWindowTitle("سفارش جدید")

    def reload_order_files(self):
        self.files.set_existing(self.storage.list_attachments(self.order_id, None))

    def reject(self):
        if self._dirty:
            r = ask_buttons(
                self, "تغییرات ذخیره نشده",
                "تغییرات این سفارش ذخیره نشده. ذخیره شود؟",
                ["ذخیره", "ذخیره نکن", "انصراف"], 0,
            )
            if r == 2 or r == -1:
                return
            if r == 0 and not self.save_info():
                return
        super().reject()

    def open_folder(self):
        if self.order_id is None:
            return
        folder = self.storage.order_dir(self.order_id)
        if not folder.exists():
            try:
                self.storage.write_summary(self.order_id)
            except OSError as e:
                QMessageBox.critical(self, "خطا", f"ساخت پوشه ممکن نشد:\n{e}")
                return
        open_path(folder)

    # --- ذخیره سفارش
    def _confirm_reused_number(self) -> bool:
        """سفارش جدید شماره‌ای می‌گیرد که شاید پوشه‌اش (از سفارش حذف‌شده‌ی قبلی) هنوز روی دیسک مانده باشد."""
        oid = self.db.next_order_id()
        old = self.storage.folders_with_number(oid)
        if not old:
            return True
        names = "\n".join(f"• {p.name}" for p in old[:5]) + ("\n…" if len(old) > 5 else "")
        c = ask_buttons(
            self, "شماره سفارش قبلاً استفاده شده",
            f"سفارش جدید شماره {order_no(oid)} می‌گیرد، ولی در پوشه ذخیره از قبل پوشه‌ای با همین شماره هست "
            f"(احتمالاً از یک سفارش حذف‌شده):\n\n{names}\n\n"
            "• پوشه قدیمی پاک شود: پوشه قدیمی از روی دیسک پاک می‌شود.\n"
            "• نگه دار و ادامه بده: پوشه قدیمی می‌ماند و سفارش جدید ذخیره می‌شود.\n"
            "• انصراف: سفارش ذخیره نمی‌شود.",
            ["پوشه قدیمی پاک شود", "نگه دار و ادامه بده", "انصراف"], 2,
        )
        if c in (2, -1):
            return False
        if c == 0:
            failed = []
            for p in old:
                try:
                    shutil.rmtree(p)
                except OSError as e:
                    failed.append(f"{p.name} ({e})")
            if failed:
                QMessageBox.warning(self, "پاک نشد", "این پوشه‌ها پاک نشدند:\n" + "\n".join(failed))
        return True

    def save_info(self) -> bool:
        company = self.company.text().strip()
        if not company:
            QMessageBox.warning(self, "خطا", "نام سفارش‌دهنده را وارد کنید.")
            return False
        income = self.income.value()
        deposit = self.deposit.value() if self.deposit_on else self._stored_deposit
        if self.deposit_on and deposit > income:
            QMessageBox.warning(self, "خطا", "بیعانه نمی‌تواند از مبلغ سفارش بیشتر باشد.")
            return False
        if self.order_id is None and not self._confirm_reused_number():
            return False
        old_name = self.storage.order_dir_name(self.order_id) if self.order_id else None
        self.order_id = self.db.save_order(
            self.order_id, company, self.title.text().strip(),
            self.date_edit.text().strip(), self.status.currentText(),
            income, self.notes.toPlainText().strip(),
            self.income_acc.currentData(), deposit,
        )
        self._stored_deposit = deposit
        ok = True
        try:
            if old_name:
                self.storage.rename_order_folder(self.order_id, old_name)
                if old_name != self.storage.order_dir_name(self.order_id):
                    self.storage.normalize_files(self.order_id)   # عنوان عوض شده: نام فایل‌ها هم به‌روز شود
            adds, removes = self.files.pending()
            self.storage.apply_attachments(self.order_id, None, adds, removes)
            self.storage.write_summary(self.order_id)
        except OSError as e:
            ok = False
            QMessageBox.critical(
                self, "خطا در ذخیره فایل‌ها",
                "اطلاعات سفارش ذخیره شد، اما کار با فایل‌ها/پوشه با خطا روبه‌رو شد.\n"
                "پوشه ذخیره را در «تنظیمات» بررسی کنید.\n\n" + str(e),
            )
        self.reload_order_files()
        self._update_state()
        self.refresh_summary()
        if ok:
            self._dirty = False
            self.saved_lbl.setText("✓ ذخیره شد")
            QTimer.singleShot(3000, lambda: self.saved_lbl.setText(""))
        return ok

    # --- خریدها
    def load_purchases(self):
        self.table.setRowCount(0)
        self.p_rows = {}
        n_del = self.db.trashed_purchase_count(self.order_id) if self.order_id is not None else 0
        self.trash_btn.setText(f"آیتم‌های حذف‌شده ({n_del})" if n_del else "آیتم‌های حذف‌شده")
        self.trash_btn.setEnabled(n_del > 0)
        if self.order_id is not None:
            counts = self.db.attachment_counts(self.order_id)
            for p in self.db.purchases(self.order_id):
                pid, no, d, _aid, aname, amt, desc, kind = p
                self.p_rows[pid] = p
                r = self.table.rowCount()
                self.table.insertRow(r)
                n_files = counts.get(pid, 0)
                vals = [str(no), KIND_LABELS.get(kind, ""), d, aname, fmt(amt), desc,
                        str(n_files) if n_files else ""]
                for c, v in enumerate(vals):
                    it = QTableWidgetItem(v)
                    if c == 0:
                        it.setData(Qt.UserRole, pid)
                    if c == 4:
                        it.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
                    if c in (1, 4):  # واریزی سبز، پرداختی قرمز
                        it.setForeground(QColor("#0a8f3c" if kind == KIND_IN else "#d11a2a"))
                    self.table.setItem(r, c, it)
            self.table.resizeColumnsToContents()
            self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        self.refresh_summary()

    def _selected_pid(self):
        r = self.table.currentRow()
        if r < 0:
            return None
        return self.table.item(r, 0).data(Qt.UserRole)

    def _finish_purchase(self, pid, dlg):
        """فایل‌های آیتم را اعمال می‌کند و خلاصه سفارش را به‌روز می‌کند."""
        try:
            adds, removes = dlg.files.pending()
            self.storage.apply_attachments(self.order_id, pid, adds, removes)
            self.storage.write_summary(self.order_id)
        except OSError as e:
            QMessageBox.critical(
                self, "خطا در ذخیره فایل‌ها",
                "آیتم ذخیره شد، اما کار با فایل‌ها با خطا روبه‌رو شد.\n\n" + str(e),
            )
        self.load_purchases()

    def add_purchase(self):
        accounts = self.db.list_accounts()
        if not accounts:
            QMessageBox.warning(self, "حساب ندارید", "اول از «تنظیمات» حداقل یک حساب اضافه کنید.")
            return
        dlg = PurchaseDialog(self, accounts)
        if dlg.exec():
            pid = self.db.save_purchase(None, self.order_id, *dlg.result_data())
            self._finish_purchase(pid, dlg)

    def edit_purchase(self, *_):
        pid = self._selected_pid()
        if pid is None:
            QMessageBox.information(self, "انتخاب", "یک آیتم را انتخاب کنید.")
            return
        dlg = PurchaseDialog(
            self, self.db.list_accounts(), self.p_rows[pid],
            self.storage.list_attachments(self.order_id, pid),
        )
        if dlg.exec():
            self.db.save_purchase(pid, self.order_id, *dlg.result_data())
            self._finish_purchase(pid, dlg)

    def delete_purchase(self):
        pid = self._selected_pid()
        if pid is None:
            return
        msg = "این آیتم حذف شود؟\n(به «آیتم‌های حذف‌شده» می‌رود و هر وقت خواستید بازیابی می‌شود؛ فایل‌هایش دست‌نخورده می‌ماند)"
        if confirm(self, "حذف آیتم", msg):
            self.db.trash_purchase(pid)
            try:
                self.storage.write_summary(self.order_id)
            except OSError as e:
                QMessageBox.critical(self, "خطا", str(e))
            self.load_purchases()

    def show_deleted_items(self):
        if self.order_id is None:
            return
        dlg = DeletedItemsDialog(self.db, self.storage, self.order_id, self)
        dlg.exec()
        if dlg.changed:
            self.load_purchases()

    # --- خروجی
    def _build_summary_report(self):
        return order_summary_report(self.db, self.order_id)

    def _before_export(self) -> bool:
        if self.order_id is None:
            return False
        if self._dirty:
            c = ask_buttons(
                self, "تغییرات ذخیره نشده",
                "خروجی از اطلاعات ذخیره‌شده ساخته می‌شود و تغییرات ذخیره‌نشده در آن نیست. اول ذخیره شود؟",
                ["ذخیره و ادامه", "ادامه بدون ذخیره", "انصراف"], 0,
            )
            if c in (2, -1) or (c == 0 and not self.save_info()):
                return False
        return True

    def refresh_summary(self):
        GREEN, RED = "#0a8f3c", "#d11a2a"
        income = self.income.value()
        deposit = self.deposit.value()
        acc_id = self.income_acc.currentData()
        names = dict(self.db.list_accounts())
        per = {}   # نام حساب → [واریز، پرداخت] برای همین سفارش
        total = received = 0
        if acc_id is not None and income:
            per[names.get(acc_id, "؟")] = [income, 0]
        if self.order_id is not None:
            for p in self.db.purchases(self.order_id):
                e = per.setdefault(p[4], [0, 0])
                if p[7] == KIND_IN:
                    received += p[5]
                    e[0] += p[5]
                else:
                    total += p[5]
                    e[1] += p[5]
        all_income = income + received
        profit = all_income - total
        pcolor = GREEN if profit >= 0 else RED

        self.card_income.set_value(money(all_income), sub=f"مبلغ سفارش {fmt(income)}  +  واریزی‌ها {fmt(received)}")
        self.card_cost.set_value(money(total), color=RED if total else None)
        if self.deposit_on:
            self.card_deposit.set_value(money(deposit), color=GREEN if deposit else None)
            rest = income - deposit
            self.card_rest.set_value(money(rest), color=RED if rest > 0 else GREEN,
                                     sub="تسویه کامل" if income and rest == 0 else "")
        self.card_profit.set_value(f"\u200e{fmt_signed(profit)} {currency_label()}", color=pcolor)
        self.card_profit.set_tone(pcolor)

        unit = currency_label()
        self.acc_table.setHorizontalHeaderLabels(
            ["حساب", f"واریز ({unit})", f"پرداخت ({unit})", f"خالص ({unit})"]
        )
        self.acc_table.setRowCount(0)
        for name, (got, spent) in per.items():
            if not got and not spent:
                continue
            r = self.acc_table.rowCount()
            self.acc_table.insertRow(r)
            net = got - spent
            cells = [(name, None, False), (fmt(got), GREEN if got else None, True),
                     (fmt(spent), RED if spent else None, True),
                     (fmt_signed(net), GREEN if net >= 0 else RED, True)]
            for c, (text, color, num) in enumerate(cells):
                it = QTableWidgetItem(text)
                if num:
                    it.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
                if color:
                    it.setForeground(QColor(color))
                if c == 3:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self.acc_table.setItem(r, c, it)
        rows = self.acc_table.rowCount()
        self.acc_table.setVisible(rows > 0)
        self.acc_table.setFixedHeight(32 + 28 * min(rows, 6) + 4)


# ------------------------------------------------------------------ مدیریت حساب‌ها
class AccountDialog(QDialog):
    def __init__(self, parent, name="", opening=0, new=True):
        super().__init__(parent)
        self.setWindowTitle("حساب جدید" if new else "ویرایش حساب")
        self.resize(420, 150)
        self.setSizeGripEnabled(True)
        self.name = QLineEdit(name)
        self.name.setPlaceholderText("مثلاً: بانک مهر - کارت دوم")
        self.opening = MoneyEdit(opening)
        form = make_form()
        form.addRow("نام حساب:", self.name)
        form.addRow(f"موجودی اولیه ({currency_label()}):", self.opening)
        ok = QPushButton("ذخیره")
        ok.setProperty("role", "primary")
        ok.setDefault(True)
        cancel = QPushButton("انصراف")
        ok.clicked.connect(self._accept)
        cancel.clicked.connect(self.reject)
        btns = QHBoxLayout()
        btns.addStretch()
        btns.addWidget(cancel)
        btns.addWidget(ok)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addLayout(btns)

    def _accept(self):
        if not self.name.text().strip():
            QMessageBox.warning(self, "خطا", "نام حساب را وارد کنید.")
            return
        self.accept()

    def result_data(self):
        return self.name.text().strip(), self.opening.value()
