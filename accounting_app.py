"""برنامه حسابداری - تجربه تجارت آروین
PySide6 + SQLite

اجرا:
    pip install PySide6 jdatetime cryptography requests openpyxl
    python accounting_app.py
(jdatetime اختیاریه، فقط برای تاریخ شمسی پیش‌فرض؛ cryptography و requests برای همگام‌سازی با گیت‌هاب
 و openpyxl برای خروجی Excel لازمه؛ خروجی PDF بسته اضافه نمی‌خواهد.)
فونت وزیر: فایل‌های Vazirmatn-Regular.ttf و Vazirmatn-Bold.ttf داخل پوشه fonts کنار برنامه.

برنامه به چند ماژول تقسیم شده؛ همه کنار همین فایل در یک پوشه‌اند:
    config.py          ثابت‌ها، مسیرها، رنگ‌ها
    utils.py           مبلغ/واحد پول، تاریخ، نام امن، پیام‌ها
    theme.py           تم، استایل، لوگو، فونت
    widgets.py         ورودی مبلغ و تاریخ، پیوست فایل، کارت آمار
    database.py        دیتابیس SQLite (شامل سطل بازیافت: ستون deleted_at)
    storage.py         پوشه‌ها و فایل‌های سفارش‌ها + «خلاصه سفارش.txt»
    recycle.py         پنجره‌های سطل بازیافت (سفارش‌ها و آیتم‌ها)
    exports.py         نویسنده‌های Excel و PDF
    report_builders.py ساخت گزارش‌ها از داده‌ها
    export_ui.py       دکمه و پنجره ذخیره خروجی
    dialogs.py         پنجره‌های سفارش، آیتم، حساب
    page_*.py          صفحه‌ها (اصلی، مدیریت، داشبورد، حساب‌ها، تنظیمات)
    sync_core.py       هسته همگام‌سازی گیت‌هاب
    sync_manager.py    هماهنگ‌کننده همگام‌سازی
    sync_ui.py         صفحه و پنجره‌های همگام‌سازی
    unsynced.py        فهرست فایل‌های بزرگ‌تر از حد همگام‌سازی
    version.py         شماره نسخه برنامه
    updater.py         بروزرسانی از مخزن گیت‌هاب
    update_ui.py       پنجره‌های بروزرسانی و درباره نسخه، تب تنظیمات بروزرسانی
    accounting_app.py  پنجره اصلی و نقطه شروع (این فایل)

ساختار پوشه فایل‌ها (داخل پوشه‌ای که در تنظیمات انتخاب می‌کنید):
    <پوشه ذخیره>/
        001 - شرکت ایکس - عنوان سفارش/
            خلاصه سفارش.txt
            فایل‌های سفارش/        ← فایل‌های خود سفارش و همه آیتم‌ها
"""
import sys
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QMainWindow, QMessageBox, QStackedWidget, QTabBar, QVBoxLayout,
    QWidget,
)

from config import COMPANY_NAME, DB_PATH
from database import Database
from page_accounts import AccountsPage
from page_dashboard import DashboardPage
from page_home import ask_dashboard_mode, HomePage
from page_orders import OrdersPage
from page_settings import SettingsPage
from storage import Storage
from sync_manager import SyncManager
from sync_ui import startup_restore_flow, SyncPage
from theme import apply_theme, load_app_fonts, load_logo
from update_ui import (
    AboutDialog, ask_about_menu, relaunch_on_exit, UpdateDialog,
)
from utils import confirm, set_currency
from version import VERSION_LABEL
from widgets import scroll_wrap


# ------------------------------------------------------------------ پنجره اصلی
class MainWindow(QMainWindow):
    TAB_LABELS = ["صفحه اصلی", "مدیریت", "داشبورد ▾", "مدیریت حساب‌ها", "همگام‌سازی", "تنظیمات",
                  "درباره برنامه ▾"]
    TAB_DASHBOARD = 2
    TAB_ABOUT = 6

    def __init__(self):
        super().__init__()
        self.db = Database(DB_PATH)
        self.storage = Storage(self.db)
        self.storage.migrate_folder_names()
        set_currency(self.db.get_setting("currency", "toman"))
        self.setWindowTitle(f"حسابداری {COMPANY_NAME} {VERSION_LABEL}")
        self.resize(1150, 700)
        self.setMinimumSize(560, 420)
        self._qs = QSettings("ArvinTrade", "Accounting")   # اندازه و جای پنجره (جدا از دیتابیس، تا همگام‌سازی را درگیر نکند)
        try:
            geo = self._qs.value("window_geometry")
            if geo:
                self.restoreGeometry(geo)
        except Exception:  # noqa: BLE001
            pass

        self.home = HomePage()
        self.orders = OrdersPage(self.db, self.storage)
        self.dashboard = DashboardPage(self.db, self.storage)
        self.accounts = AccountsPage(self.db, self.storage)
        self.sync = SyncManager(self.db, self.storage)
        self.sync_page = SyncPage(self.sync)
        self.settings = SettingsPage(self.db, self.storage, self.sync)
        self._tab_index = 0

        # هر صفحه داخل یک ناحیه اسکرول است تا با کوچک‌شدن پنجره، محتوا بریده نشود و پنجره آزادانه قابل تغییر باشد
        self.stack = QStackedWidget()
        self._wrapped = {}
        for page in (self.home, self.orders, self.dashboard, self.accounts, self.sync_page, self.settings):
            sa = scroll_wrap(page)
            self._wrapped[page] = sa
            self.stack.addWidget(sa)

        # نوار تب‌های بالای برنامه (هم‌ارز دکمه‌های صفحه اصلی)
        self.tab_bar = QTabBar()
        self.tab_bar.setObjectName("mainTabs")
        self.tab_bar.setDrawBase(False)
        self.tab_bar.setExpanding(False)
        self.tab_bar.setCursor(Qt.PointingHandCursor)
        for label in self.TAB_LABELS:
            self.tab_bar.addTab(label)
        self.tab_bar.tabBarClicked.connect(self._on_tab_clicked)

        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(8, 8, 8, 0)
        cl.setSpacing(0)
        tab_row = QHBoxLayout()
        tab_row.addWidget(self.tab_bar)
        tab_row.addStretch()
        cl.addLayout(tab_row)
        cl.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.home.manage_btn.clicked.connect(self.show_orders)
        self.home.settings_btn.clicked.connect(self.show_settings)
        self.home.sync_btn.clicked.connect(self.show_sync)
        self.home.accounts_btn.clicked.connect(self.show_accounts)
        self.home.dashboard_requested.connect(self.show_dashboard)
        self.orders.back.connect(self.show_home)
        self.dashboard.back.connect(self.show_home)
        self.accounts.back.connect(self.show_home)
        self.settings.back.connect(self.show_home)
        self.sync_page.back.connect(self.show_home)
        self.sync.status.connect(self.home.set_sync_status)
        self.sync.emit_status()

    def _select_tab(self, index: int):
        self._tab_index = index
        self.tab_bar.blockSignals(True)
        self.tab_bar.setCurrentIndex(index)
        self.tab_bar.blockSignals(False)

    def _on_tab_clicked(self, index: int):
        if index < 0:
            return
        if index == self.TAB_DASHBOARD:
            # تب داشبورد: یک منو برای انتخاب ماهانه یا سالانه
            pos = self.tab_bar.mapToGlobal(self.tab_bar.tabRect(index).bottomLeft())
            mode = ask_dashboard_mode(self, pos)
            if mode:
                self.show_dashboard(mode)
            else:  # منو بسته شد: تب قبلی فعال بماند
                self._select_tab(self._tab_index)
            return
        if index == self.TAB_ABOUT:
            # تب «درباره برنامه»: منو با دو گزینه (بروزرسانی / درباره نسخه)؛ صفحه فعلی عوض نمی‌شود
            pos = self.tab_bar.mapToGlobal(self.tab_bar.tabRect(index).bottomLeft())
            choice = ask_about_menu(self, pos)
            self._select_tab(self._tab_index)
            if choice == "update":
                self.show_update_dialog()
            elif choice == "version":
                AboutDialog(self).exec()
            return
        if index == 0:
            self.show_home()
        elif index == 1:
            self.show_orders()
        elif index == 3:
            self.show_accounts()
        elif index == 4:
            self.show_sync()
        elif index == 5:
            self.show_settings()

    def show_update_dialog(self):
        dlg = UpdateDialog(self)
        dlg.settings_requested.connect(self.show_update_settings)
        dlg.restart_requested.connect(self.restart_app)
        dlg.exec()

    def show_update_settings(self):
        self.show_settings()
        self.settings.show_update_tab()

    def restart_app(self):
        relaunch_on_exit()
        self.close()

    def show_home(self):
        self._select_tab(0)
        self.stack.setCurrentWidget(self._wrapped[self.home])

    def show_orders(self):
        self._select_tab(1)
        self.orders.load()
        self.stack.setCurrentWidget(self._wrapped[self.orders])

    def show_dashboard(self, mode: str):
        self._select_tab(self.TAB_DASHBOARD)
        self.dashboard.set_mode(mode)
        self.stack.setCurrentWidget(self._wrapped[self.dashboard])

    def show_accounts(self):
        self._select_tab(3)
        self.accounts.refresh()
        self.stack.setCurrentWidget(self._wrapped[self.accounts])

    def show_sync(self):
        self._select_tab(4)
        self.sync_page.refresh()
        self.stack.setCurrentWidget(self._wrapped[self.sync_page])

    def check_files_migration(self):
        """اگر فایل‌های سفارش‌ها هنوز با ساختار قدیمی‌اند، با تأیید کاربر به ساختار جدید منتقل می‌شوند."""
        try:
            legacy = self.storage.legacy_orders()
        except OSError:
            return
        if not legacy:
            return
        if not confirm(
            self, "ساختار جدید فایل‌ها",
            f"فایل‌های {len(legacy)} سفارش هنوز با ساختار قدیمی (پوشه «آیتم‌ها» و ...) ذخیره شده‌اند.\n\n"
            "به ساختار جدید منتقل شوند؟\nهمه فایل‌ها داخل یک پوشه «فایل‌های سفارش» می‌روند و "
            "نامشان «عنوان سفارش + عدد» می‌شود (آیتم‌ها: «عنوان آیتم N - عدد»).",
            default_yes=True,
        ):
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            moved, failed = self.storage.migrate_files_layout()
        finally:
            QApplication.restoreOverrideCursor()
        msg = f"{moved} فایل منتقل و تغییر نام داده شد."
        if failed:
            msg += "\n\nاین موارد انجام نشدند:\n" + "\n".join(failed[:15])
        QMessageBox.information(self, "انتقال فایل‌ها", msg)

    def closeEvent(self, event):
        try:
            self._qs.setValue("window_geometry", self.saveGeometry())
        except Exception:  # noqa: BLE001
            pass
        try:
            self.sync.final_sync(self)
        except Exception:  # noqa: BLE001  (خطای همگام‌سازی نباید بستن برنامه را بگیرد)
            pass
        event.accept()

    def show_settings(self):
        self._select_tab(5)
        self.settings.refresh()
        self.stack.setCurrentWidget(self._wrapped[self.settings])


def main():
    app = QApplication(sys.argv)
    apply_theme(app)
    app.setLayoutDirection(Qt.RightToLeft)
    family = load_app_fonts()  # وزیر (معمولی و بولد)؛ اگر نبود Tahoma
    app.setFont(QFont(family or "Tahoma", 10))
    icon_pm = load_logo(height=128)
    if icon_pm:
        app.setWindowIcon(QIcon(icon_pm))
    if not Path(DB_PATH).exists():
        startup_restore_flow()
    w = MainWindow()
    w.show()
    QTimer.singleShot(300, w.check_files_migration)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
