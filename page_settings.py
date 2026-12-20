"""صفحه تنظیمات."""
import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QGroupBox, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QTabWidget,
    QVBoxLayout, QWidget,
)

from database import Database
from storage import Storage
from sync_manager import SyncManager
from sync_ui import SyncSettingsTab
from theme import logo_label
from update_ui import UpdateSettingsTab
from utils import (
    ask_buttons, check_writable, confirm, CURRENCY_LABELS, current_currency, open_path,
    set_currency,
)
from widgets import scroll_wrap


class SettingsPage(QWidget):
    back = Signal()

    def __init__(self, db: Database, storage: Storage, sync: SyncManager):
        super().__init__()
        self.db = db
        self.storage = storage

        back_btn = QPushButton("→ صفحه اصلی")
        back_btn.clicked.connect(self.back.emit)
        title = QLabel("تنظیمات")
        tf = QFont()
        tf.setPointSize(14)
        tf.setBold(True)
        title.setFont(tf)
        head = QHBoxLayout()
        head.addWidget(back_btn)
        head.addWidget(title)
        head.addStretch()
        head.addWidget(logo_label())

        # --- دایرکتوری ذخیره فایل‌ها
        self.path_edit = QLineEdit()
        self.path_edit.setReadOnly(True)
        self.path_edit.setLayoutDirection(Qt.LeftToRight)
        choose_btn = QPushButton("انتخاب پوشه")
        choose_btn.setProperty("role", "primary")
        open_btn = QPushButton("باز کردن پوشه")
        choose_btn.clicked.connect(self.choose_dir)
        open_btn.clicked.connect(self.open_dir)
        prow = QHBoxLayout()
        prow.addWidget(self.path_edit, 1)
        prow.addWidget(choose_btn)
        prow.addWidget(open_btn)
        hint = QLabel(
            "برای هر سفارش داخل این پوشه یک فولدر به اسم «شماره - نام سفارش‌دهنده - عنوان» ساخته می‌شود. "
            "داخل آن خلاصه سفارش و یک پوشه «فایل‌های سفارش» است که همه فایل‌ها (سفارش و آیتم‌ها) با نام "
            "«عنوان سفارش + عدد» ذخیره می‌شوند."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray;")
        dir_box = QGroupBox("دایرکتوری ذخیره فایل‌ها")
        dl = QVBoxLayout(dir_box)
        dl.addLayout(prow)
        dl.addWidget(hint)

        # --- حساب‌ها
        self.acc_list = QListWidget()
        add_btn = QPushButton("＋ افزودن حساب")
        add_btn.setProperty("role", "accent")
        edit_btn = QPushButton("ویرایش نام")
        del_btn = QPushButton("حذف")
        add_btn.clicked.connect(self.add_account)
        edit_btn.clicked.connect(self.edit_account)
        del_btn.clicked.connect(self.delete_account)
        self.acc_list.itemDoubleClicked.connect(lambda *_: self.edit_account())
        arow = QHBoxLayout()
        arow.addWidget(add_btn)
        arow.addWidget(edit_btn)
        arow.addWidget(del_btn)
        arow.addStretch()
        acc_hint = QLabel("حسابی که در آیتم‌ها استفاده شده را نمی‌شود حذف کرد، ولی نامش قابل ویرایش است.")
        acc_hint.setStyleSheet("color: gray;")
        acc_hint.setWordWrap(True)
        acc_box = QGroupBox("حساب‌ها (کارت/حساب‌های پرداخت)")
        al = QVBoxLayout(acc_box)
        al.addLayout(arow)
        al.addWidget(self.acc_list)
        al.addWidget(acc_hint)

        # --- واحد پول
        self.cur_combo = QComboBox()
        for key, label in CURRENCY_LABELS.items():
            self.cur_combo.addItem(label, key)
        self.cur_combo.currentIndexChanged.connect(self.change_currency)
        cur_row = QHBoxLayout()
        cur_row.addWidget(QLabel("واحد نمایش و ورود مبالغ:"))
        cur_row.addWidget(self.cur_combo)
        cur_row.addStretch()
        cur_hint = QLabel(
            "مبالغ ثبت‌شده تغییری نمی‌کنند؛ فقط نمایش و ورود مبلغ‌ها در کل برنامه با واحد انتخابی انجام می‌شود "
            "(۱ تومان = ۱۰ ریال)."
        )
        cur_hint.setStyleSheet("color: gray;")
        cur_hint.setWordWrap(True)
        cur_box = QGroupBox("واحد پول")
        cul = QVBoxLayout(cur_box)
        cul.addLayout(cur_row)
        cul.addWidget(cur_hint)

        # --- فیلدهای اختیاری
        self.chk_deposit = QCheckBox("فعال‌سازی فیلد «بیعانه» در پروفایل سفارش")
        self.chk_deposit.toggled.connect(self.change_deposit)
        opt_hint = QLabel(
            "بیعانه بخشی از مبلغ سفارش است و روی درآمد و سود اثری ندارد؛ فقط «بیعانه دریافتی» و «مانده مبلغ سفارش» "
            "را نشان می‌دهد. با غیرفعال کردن، مقدارهای ثبت‌شده پاک نمی‌شوند و فقط پنهان می‌مانند."
        )
        opt_hint.setStyleSheet("color: gray;")
        opt_hint.setWordWrap(True)
        opt_box = QGroupBox("فیلدهای اختیاری")
        ol = QVBoxLayout(opt_box)
        ol.addWidget(self.chk_deposit)
        ol.addWidget(opt_hint)

        # --- وضعیت‌های سفارش
        self.st_list = QListWidget()
        st_add = QPushButton("＋ افزودن")
        st_add.setProperty("role", "accent")
        st_edit = QPushButton("ویرایش نام")
        st_del = QPushButton("حذف")
        st_up = QPushButton("▲")
        st_down = QPushButton("▼")
        for b in (st_up, st_down):
            b.setFixedWidth(40)
        st_add.clicked.connect(self.add_status)
        st_edit.clicked.connect(self.edit_status)
        st_del.clicked.connect(self.delete_status)
        st_up.clicked.connect(lambda: self.move_status(-1))
        st_down.clicked.connect(lambda: self.move_status(1))
        self.st_list.itemDoubleClicked.connect(lambda *_: self.edit_status())
        srow = QHBoxLayout()
        for b in (st_add, st_edit, st_del, st_up, st_down):
            srow.addWidget(b)
        srow.addStretch()
        st_hint = QLabel(
            "تغییر نام یک وضعیت در سفارش‌های موجود هم اعمال می‌شود. وضعیتی که در سفارشی استفاده شده "
            "حذف نمی‌شود. ترتیب این لیست در کشویی‌ها و داشبورد رعایت می‌شود."
        )
        st_hint.setStyleSheet("color: gray;")
        st_hint.setWordWrap(True)
        st_box = QGroupBox("وضعیت‌های سفارش")
        stl = QVBoxLayout(st_box)
        stl.addLayout(srow)
        stl.addWidget(self.st_list)
        stl.addWidget(st_hint)

        mid = QHBoxLayout()
        mid.addWidget(acc_box, 1)
        mid.addWidget(st_box, 1)

        general = QWidget()
        gl = QVBoxLayout(general)
        gl.setContentsMargins(0, 8, 0, 0)
        gl.addWidget(dir_box)
        gl.addWidget(cur_box)
        gl.addWidget(opt_box)
        gl.addLayout(mid, 1)
        self.sync_tab = SyncSettingsTab(sync)
        self.update_tab = UpdateSettingsTab()
        self.tabs = QTabWidget()
        self.tabs.addTab(general, "عمومی")
        self.tabs.addTab(scroll_wrap(self.sync_tab), "گیت‌هاب")
        self.tabs.addTab(scroll_wrap(self.update_tab), "بروزرسانی")

        lay = QVBoxLayout(self)
        lay.addLayout(head)
        lay.addWidget(self.tabs, 1)
        self.refresh()

    def show_update_tab(self):
        self.tabs.setCurrentWidget(self.tabs.widget(2))

    def refresh(self):
        self.sync_tab.load()
        self.update_tab.load()
        self.path_edit.setText(str(self.storage.root()))
        self.load_accounts()
        self.load_statuses()
        self.cur_combo.blockSignals(True)
        self.cur_combo.setCurrentIndex(max(0, self.cur_combo.findData(current_currency())))
        self.cur_combo.blockSignals(False)
        self.chk_deposit.blockSignals(True)
        self.chk_deposit.setChecked(self.db.deposit_enabled())
        self.chk_deposit.blockSignals(False)

    # --- فیلدهای اختیاری
    def change_deposit(self, on: bool):
        self.db.set_setting("deposit_enabled", "1" if on else "0")
        self.storage.refresh_all_summaries()

    # --- واحد پول
    def change_currency(self, *_):
        unit = self.cur_combo.currentData()
        self.db.set_setting("currency", unit)
        set_currency(unit)
        self.storage.refresh_all_summaries()  # فایل‌های خلاصه سفارش با واحد جدید بازنویسی شوند

    # --- دایرکتوری
    def open_dir(self):
        root = self.storage.root()
        err = check_writable(root)
        if err:
            QMessageBox.critical(self, "خطا", f"این پوشه در دسترس نیست:\n{root}\n\n{err}")
            return
        open_path(root)

    def choose_dir(self):
        old = self.storage.root()
        new_str = QFileDialog.getExistingDirectory(self, "انتخاب دایرکتوری ذخیره فایل‌ها", str(old))
        if not new_str:
            return
        new = Path(new_str)
        if new == old:
            return
        err = check_writable(new)
        if err:
            QMessageBox.critical(self, "خطا", f"در این پوشه نمی‌شود فایل ذخیره کرد:\n{err}")
            return
        has_old = old.exists() and any(
            (old / self.storage.order_dir_name(oid)).exists() for oid in self.db.all_order_ids()
        )
        if has_old:
            r = ask_buttons(
                self, "انتقال فایل‌های قبلی",
                "فایل‌های سفارش‌های قبلی هم به پوشه جدید منتقل شوند؟",
                ["بله، منتقل کن", "نه، فقط از این به بعد", "انصراف"], 0,
            )
            if r == 2 or r == -1:
                return
        else:
            r = 1
        msg = ""
        if r == 0:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                moved, failed = self.storage.move_all(new)
            finally:
                QApplication.restoreOverrideCursor()
            msg = f"{moved} پوشه سفارش منتقل شد."
            if failed:
                msg += "\n\nاین موارد منتقل نشدند:\n" + "\n".join(failed)
        self.storage.set_root(new)
        self.refresh()
        if msg:
            QMessageBox.information(self, "انتقال فایل‌ها", msg)

    # --- وضعیت‌ها
    def load_statuses(self, select_id=None):
        self.st_list.clear()
        usage = self.db.status_usage()
        for sid, name in self.db.list_statuses():
            n = usage.get(name, 0)
            item = QListWidgetItem(f"{name}   ({n} سفارش)" if n else name)
            item.setData(Qt.UserRole, sid)
            item.setData(Qt.UserRole + 1, name)
            item.setData(Qt.UserRole + 2, n)
            self.st_list.addItem(item)
            if sid == select_id:
                self.st_list.setCurrentItem(item)

    def add_status(self):
        name, ok = QInputDialog.getText(self, "وضعیت جدید", "نام وضعیت:")
        name = name.strip()
        if not ok or not name:
            return
        try:
            self.db.add_status(name)
        except sqlite3.IntegrityError:
            QMessageBox.warning(self, "تکراری", "وضعیتی با این نام وجود دارد.")
            return
        self.load_statuses()

    def edit_status(self):
        item = self.st_list.currentItem()
        if item is None:
            QMessageBox.information(self, "انتخاب", "یک وضعیت را انتخاب کنید.")
            return
        sid, old = item.data(Qt.UserRole), item.data(Qt.UserRole + 1)
        name, ok = QInputDialog.getText(self, "ویرایش وضعیت", "نام وضعیت:", text=old)
        name = name.strip()
        if not ok or not name or name == old:
            return
        try:
            self.db.rename_status(sid, name)
        except sqlite3.IntegrityError:
            QMessageBox.warning(self, "تکراری", "وضعیتی با این نام وجود دارد.")
            return
        self.storage.refresh_all_summaries()
        self.load_statuses(sid)

    def delete_status(self):
        item = self.st_list.currentItem()
        if item is None:
            return
        sid, name, n = item.data(Qt.UserRole), item.data(Qt.UserRole + 1), item.data(Qt.UserRole + 2)
        if n:
            QMessageBox.warning(
                self, "قابل حذف نیست",
                f"وضعیت «{name}» در {n} سفارش استفاده شده و حذف نمی‌شود.\n"
                "اول وضعیت آن سفارش‌ها را عوض کنید، یا نام این وضعیت را ویرایش کنید.",
            )
            return
        if self.st_list.count() <= 1:
            QMessageBox.warning(self, "قابل حذف نیست", "حداقل یک وضعیت باید باقی بماند.")
            return
        if confirm(self, "حذف وضعیت", f"وضعیت «{name}» حذف شود؟"):
            self.db.delete_status(sid)
            self.load_statuses()

    def move_status(self, delta):
        item = self.st_list.currentItem()
        if item is None:
            return
        sid = item.data(Qt.UserRole)
        self.db.move_status(sid, delta)
        self.load_statuses(sid)

    # --- حساب‌ها
    def load_accounts(self):
        self.acc_list.clear()
        usage = self.db.account_usage()
        for aid, name in self.db.list_accounts():
            n = usage.get(aid, 0)
            item = QListWidgetItem(f"{name}   ({n} مورد)" if n else name)
            item.setData(Qt.UserRole, aid)
            item.setData(Qt.UserRole + 1, name)
            item.setData(Qt.UserRole + 2, n)
            self.acc_list.addItem(item)

    def add_account(self):
        name, ok = QInputDialog.getText(self, "حساب جدید", "نام حساب:")
        name = name.strip()
        if not ok or not name:
            return
        try:
            self.db.add_account(name)
        except sqlite3.IntegrityError:
            QMessageBox.warning(self, "تکراری", "حسابی با این نام وجود دارد.")
            return
        self.load_accounts()

    def edit_account(self):
        item = self.acc_list.currentItem()
        if item is None:
            QMessageBox.information(self, "انتخاب", "یک حساب را انتخاب کنید.")
            return
        aid, old = item.data(Qt.UserRole), item.data(Qt.UserRole + 1)
        name, ok = QInputDialog.getText(self, "ویرایش حساب", "نام حساب:", text=old)
        name = name.strip()
        if not ok or not name or name == old:
            return
        try:
            self.db.rename_account(aid, name)
        except sqlite3.IntegrityError:
            QMessageBox.warning(self, "تکراری", "حسابی با این نام وجود دارد.")
            return
        self.storage.refresh_all_summaries()
        self.load_accounts()

    def delete_account(self):
        item = self.acc_list.currentItem()
        if item is None:
            return
        aid, name, n = item.data(Qt.UserRole), item.data(Qt.UserRole + 1), item.data(Qt.UserRole + 2)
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
