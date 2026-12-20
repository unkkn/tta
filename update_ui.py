"""پنجره‌های «بروزرسانی» و «درباره نسخه»، منوی «درباره برنامه» و تب تنظیمات بروزرسانی."""
import subprocess
import sys

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMenu,
    QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

from config import APP_DIR, COMPANY_NAME, DEVELOPER_NAME, DEVELOPER_URL, GOLD_DARK, GRAY, STATUS_COLORS
from sync_core import _ORPHAN_JOBS, Job, run_blocking
from theme import logo_label
from updater import check_update, install_update, UpdateConfig, UpdateError
from utils import confirm, make_form
from version import APP_VERSION, VERSION_LABEL

LRM = "\u200e"   # تا «#» کنار نام لاتین، در متن راست‌به‌چپ جابه‌جا نشود


def _err(e) -> str:
    return str(e) if isinstance(e, UpdateError) else f"خطای غیرمنتظره: {type(e).__name__}: {e}"


def _hint(text):
    lb = QLabel(text)
    lb.setWordWrap(True)
    lb.setStyleSheet("color: gray;")
    return lb


# ------------------------------------------------------------------ منوی تب «درباره برنامه»
def ask_about_menu(parent, global_pos):
    """\"update\" یا \"version\" یا None (اگر منو بسته شد)."""
    menu = QMenu(parent)
    f = QFont()
    f.setPointSize(12)
    menu.setFont(f)
    a_update = menu.addAction("بروزرسانی")
    a_version = menu.addAction("درباره نسخه")
    act = menu.exec(global_pos)
    return "update" if act is a_update else "version" if act is a_version else None


def relaunch_on_exit():
    """بعد از بسته شدن کامل برنامه (و پایان همگام‌سازی آخر)، یک نمونه تازه اجرا می‌شود."""
    def _spawn():
        try:
            subprocess.Popen([sys.executable, str(APP_DIR / "accounting_app.py")], cwd=str(APP_DIR))
        except OSError:
            pass
    QApplication.instance().aboutToQuit.connect(_spawn)


# ------------------------------------------------------------------ درباره نسخه
class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("درباره نسخه")
        self.setMinimumWidth(520)

        title = QLabel(f"نرم‌افزار حسابداری {COMPANY_NAME}")
        tf = QFont()
        tf.setPointSize(15)
        tf.setBold(True)
        title.setFont(tf)
        title.setAlignment(Qt.AlignCenter)
        title.setWordWrap(True)

        ver = QLabel(f"نسخه {LRM}{VERSION_LABEL}")
        ver.setAlignment(Qt.AlignCenter)
        ver.setStyleSheet(f"color: {GRAY};")

        desc = QLabel("تجربه‌ای نوین در مدیریت امور مالی و حسابداری؛ با هدف ساده‌سازی فرآیندهای مالی، "
                      "افزایش دقت و مدیریت بهتر کسب‌وکار.")
        desc.setAlignment(Qt.AlignCenter)
        desc.setWordWrap(True)

        dev = QLabel(f'طراحی و توسعه: {LRM}<a href="{DEVELOPER_URL}" style="text-decoration:none;">'
                    f'<span style="color:{GOLD_DARK}; font-weight:bold;">{LRM}{DEVELOPER_NAME}</span></a>')
        dev.setTextFormat(Qt.RichText)
        dev.setOpenExternalLinks(True)   # با کلیک، تلگرام/مرورگر باز می‌شود
        dev.setTextInteractionFlags(Qt.TextBrowserInteraction)
        dev.setAlignment(Qt.AlignCenter)
        dev.setToolTip(DEVELOPER_URL)
        pal = dev.palette()
        pal.setColor(QPalette.Link, QColor(GOLD_DARK))
        pal.setColor(QPalette.LinkVisited, QColor(GOLD_DARK))
        dev.setPalette(pal)

        close = QPushButton("بستن")
        close.setProperty("role", "primary")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(close)
        row.addStretch()

        logo = logo_label(height=110)
        logo.setAlignment(Qt.AlignCenter)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 20, 28, 20)
        lay.setSpacing(10)
        lay.addWidget(logo)
        lay.addWidget(title)
        lay.addWidget(ver)
        lay.addSpacing(6)
        lay.addWidget(desc)
        lay.addSpacing(4)
        lay.addWidget(dev)
        lay.addSpacing(10)
        lay.addLayout(row)


# ------------------------------------------------------------------ بروزرسانی
class UpdateDialog(QDialog):
    settings_requested = Signal()
    restart_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("بروزرسانی برنامه")
        self.setMinimumWidth(520)
        self._job = None
        self._busy = False        # حین نصب پنجره بسته نمی‌شود
        self._info = None
        self._installed = False

        title = QLabel("بروزرسانی برنامه")
        tf = QFont()
        tf.setPointSize(14)
        tf.setBold(True)
        title.setFont(tf)

        self.cur_lbl = QLabel(f"{LRM}{APP_VERSION}")
        self.new_lbl = QLabel("—")
        self.repo_lbl = QLabel("—")
        for lb in (self.cur_lbl, self.new_lbl, self.repo_lbl):
            lb.setLayoutDirection(Qt.LeftToRight)
            lb.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        form = make_form()
        form.addRow("نسخه فعلی:", self.cur_lbl)
        form.addRow("آخرین نسخه:", self.new_lbl)
        form.addRow("مخزن:", self.repo_lbl)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {GRAY};")
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setMaximumHeight(8)
        self.bar.hide()

        self.check_btn = QPushButton("بررسی بروزرسانی")
        self.check_btn.setProperty("role", "primary")
        self.install_btn = QPushButton("دانلود و نصب")
        self.install_btn.setProperty("role", "accent")
        self.install_btn.setEnabled(False)
        self.settings_btn = QPushButton("تنظیمات بروزرسانی")
        self.close_btn = QPushButton("بستن")
        self.check_btn.clicked.connect(self.check)
        self.install_btn.clicked.connect(self.install)
        self.settings_btn.clicked.connect(self._open_settings)
        self.close_btn.clicked.connect(self.reject)
        row = QHBoxLayout()
        for b in (self.check_btn, self.install_btn, self.settings_btn):
            row.addWidget(b)
        row.addStretch()
        row.addWidget(self.close_btn)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(title)
        lay.addLayout(form)
        lay.addWidget(self.status)
        lay.addWidget(self.note)
        lay.addWidget(self.bar)
        lay.addSpacing(4)
        lay.addLayout(row)

        self._cfg = UpdateConfig()
        self._refresh_repo()
        if self._cfg.configured:
            self.check()
        else:
            self._say("warn", "آدرس مخزن بروزرسانی هنوز تنظیم نشده. از «تنظیمات بروزرسانی» آدرس مخزن را وارد کنید.")

    # --- کمکی‌ها
    def _say(self, kind, text):
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {STATUS_COLORS.get(kind, GRAY)}; font-weight: bold;")

    def _refresh_repo(self):
        self._cfg = UpdateConfig()
        self.repo_lbl.setText(self._cfg["repo"].strip() or "—")

    def _set_busy(self, busy: bool, lock_close=False):
        self.bar.setVisible(busy)
        self.check_btn.setEnabled(not busy)
        self.settings_btn.setEnabled(not busy)
        if busy:
            self.install_btn.setEnabled(False)
        self._busy = busy and lock_close
        self.close_btn.setEnabled(not self._busy)

    def _run(self, fn, on_done, lock_close=False):
        self._set_busy(True, lock_close)
        job = Job(fn)
        job.progress.connect(lambda t: self._say("busy", t))
        job.done.connect(on_done)
        job.failed.connect(self._on_failed)
        self._job = job
        job.start()

    def _open_settings(self):
        self.settings_requested.emit()
        self.reject()

    # --- بررسی
    def check(self):
        self._refresh_repo()
        if not self._cfg.configured:
            self._say("warn", "آدرس مخزن بروزرسانی هنوز تنظیم نشده. از «تنظیمات بروزرسانی» آدرس مخزن را وارد کنید.")
            return
        self.note.clear()
        self.new_lbl.setText("—")
        self._info = None
        self._say("busy", "در حال بررسی…")
        cfg = self._cfg
        self._run(lambda progress: check_update(cfg, progress), self._on_checked)

    def _on_checked(self, info):
        self._set_busy(False)
        self._info = info
        self.new_lbl.setText(f"{LRM}{info['version']}")
        if info["newer"]:
            self._say("ok", f"نسخه جدید {info['version']} آماده نصب است.")
            self.install_btn.setEnabled(True)
            if info["note"]:
                self.note.setText(f"توضیح آخرین تغییر: {info['note']}")
        else:
            self._say("ok", "برنامه به‌روز است؛ نسخه جدیدتری وجود ندارد.")

    def _on_failed(self, e):
        self._set_busy(False)
        self._say("error", _err(e))
        if self._info and self._info.get("newer") and not self._installed:
            self.install_btn.setEnabled(True)

    # --- نصب
    def install(self):
        if self._installed:
            self.restart_requested.emit()
            self.accept()
            return
        info, cfg = self._info, self._cfg
        if not info or not info["newer"]:
            return
        if not confirm(
            self, "نصب بروزرسانی",
            f"نسخه {info['version']} دانلود و نصب شود؟\n\n"
            "• از فایل‌های فعلی برنامه نسخه پشتیبان گرفته می‌شود.\n"
            "• دیتابیس، تنظیمات و فایل‌های سفارش‌ها دست نمی‌خورند.\n"
            "• بعد از نصب باید برنامه دوباره راه‌اندازی شود.",
            default_yes=True,
        ):
            return
        self._say("busy", "در حال دانلود…")
        self._run(lambda progress: install_update(cfg, info, progress), self._on_installed, lock_close=True)

    def _on_installed(self, res):
        self._set_busy(False)
        if not res["changed"]:
            self._say("ok", "فایل‌های برنامه از قبل با این نسخه یکی بودند؛ چیزی تغییر نکرد.")
            return
        self._installed = True
        self.cur_lbl.setText(f"{LRM}{APP_VERSION}  (بعد از راه‌اندازی مجدد: {res['version']})")
        self._say("ok", f"نسخه {res['version']} نصب شد ({res['changed']} فایل). "
                        "برای اعمال تغییرات، برنامه را دوباره راه‌اندازی کنید.")
        self.note.setText(f"نسخه قبلی فایل‌ها اینجا نگه داشته شد:\n{res['backup']}")
        self.note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.check_btn.setEnabled(False)
        self.install_btn.setText("راه‌اندازی مجدد")
        self.install_btn.setEnabled(True)
        self.close_btn.setText("بعداً")

    # --- بستن
    def reject(self):
        if self._busy:
            return
        job = self._job
        if job is not None and job.isRunning():   # بررسی نیمه‌کاره: نتیجه‌اش دور ریخته می‌شود
            for sig in (job.done, job.failed, job.progress):
                try:
                    sig.disconnect()
                except (RuntimeError, TypeError):
                    pass
            _ORPHAN_JOBS.append(job)
        super().reject()


# ------------------------------------------------------------------ تب تنظیمات «بروزرسانی»
class UpdateSettingsTab(QWidget):
    def __init__(self):
        super().__init__()
        self.repo = QLineEdit()
        self.repo.setPlaceholderText("username/repo  یا  https://github.com/username/repo")
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.Password)
        self.token.setPlaceholderText("اختیاری؛ فقط برای مخزن خصوصی (github_pat_…)")
        for w in (self.repo, self.token):
            w.setLayoutDirection(Qt.LeftToRight)
        self.show_tok = QCheckBox("نمایش توکن")
        self.show_tok.toggled.connect(
            lambda on: self.token.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        self.msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        save = QPushButton("ذخیره و تست اتصال")
        save.setProperty("role", "primary")
        save.clicked.connect(self.save)
        row = QHBoxLayout()
        row.addWidget(save)
        row.addStretch()

        box = QGroupBox("مخزن بروزرسانی برنامه")
        form = make_form()
        form.addRow("آدرس مخزن:", self.repo)
        form.addRow("توکن (اختیاری):", self.token)
        form.addRow("", self.show_tok)
        bl = QVBoxLayout(box)
        bl.addLayout(form)
        bl.addLayout(row)
        bl.addWidget(self.msg)

        how = QGroupBox("راهنما")
        hl = QVBoxLayout(how)
        hl.addWidget(_hint(
            "۱) یک مخزن گیت‌هاب برای خودِ برنامه بسازید (جدا از مخزن همگام‌سازی اطلاعات). "
            "فایل‌های برنامه (accounting_app.py، بقیه فایل‌های py، پوشه fonts و logo.png) و فایل version.py "
            "باید مستقیماً در ریشه مخزن باشند.\n"
            "۲) هر وقت تغییری دادید، عدد APP_VERSION داخل version.py را بالا ببرید (مثلاً 1.0.1) و فایل‌ها را در مخزن "
            "بگذارید. سپس از منوی «درباره برنامه ← بروزرسانی» نسخه جدید دانلود و نصب می‌شود.\n"
            "۳) فایل دیتابیس (db.*) و sync_config.json را هرگز در مخزن نگذارید؛ توکن و رمز شما داخل آن‌هاست. "
            "(بروزرسانی هم این فایل‌ها را نمی‌خواند و بازنویسی نمی‌کند.)\n"
            "۴) اگر مخزن عمومی (Public) است توکن لازم نیست؛ اگر خصوصی است، توکنی با مجوز Contents: Read-only "
            "فقط روی همین مخزن بسازید."
        ))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.addWidget(box)
        lay.addWidget(how)
        lay.addStretch(1)

    def load(self):
        cfg = UpdateConfig()
        self.repo.setText(cfg["repo"])
        self.token.setText(cfg["token"])

    def _show(self, kind, text):
        self.msg.setText(text)
        self.msg.setStyleSheet(f"color: {STATUS_COLORS.get(kind, GRAY)};")

    def save(self):
        cfg = UpdateConfig()
        cfg["repo"] = self.repo.text().strip()
        cfg["token"] = self.token.text().strip()
        if not cfg.configured:
            cfg.save()
            self._show("warn", "آدرس مخزن خالی است؛ بروزرسانی غیرفعال شد.")
            return
        try:   # قبل از ذخیره، فرمت آدرس را بررسی کن
            from updater import _repo_parts
            _repo_parts(cfg)
        except UpdateError as e:
            self._show("error", _err(e))
            return
        cfg.save()
        ok, val = run_blocking(self, lambda progress: check_update(cfg, progress),
                               "در حال تست اتصال…", title="بروزرسانی")
        if not ok:
            self._show("error", "ذخیره شد، ولی اتصال برقرار نشد: " + _err(val))
            return
        extra = "نسخه جدیدتری موجود است." if val["newer"] else "برنامه به‌روز است."
        self._show("ok", f"ذخیره شد و اتصال برقرار است. آخرین نسخه مخزن: {val['version']} "
                         f"(نسخه فعلی: {val['current']}) — {extra}")
