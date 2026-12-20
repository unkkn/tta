"""صفحه و پنجره‌های همگام‌سازی."""
from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from config import DEFAULT_FILES_DIR, GRAY, NAVY, STATUS_COLORS, SYNC_GREEN, SYNC_ORANGE, SYNC_RED
from sync_core import (
    apply_restore, compute_sig, err_text, parse_repo, run_blocking, SyncConfig, SyncEngine,
    SyncError,
)
from sync_manager import SyncManager
from theme import logo_label
from unsynced import reason_text, UnsyncedTable
from utils import ask_buttons, confirm, fmt_dt, human_size, make_form


class ConnectDialog(QDialog):
    """گرفتن آدرس مخزن، توکن و رمز (برای دریافت دیتا روی سیستم جدید)."""

    def __init__(self, cfg: SyncConfig, parent=None):
        super().__init__(parent)
        self.setWindowTitle("دریافت از گیت‌هاب")
        self.setMinimumWidth(460)
        self.setSizeGripEnabled(True)
        self.repo = QLineEdit(cfg["repo"])
        self.token = QLineEdit(cfg["token"])
        self.token.setEchoMode(QLineEdit.Password)
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        for w in (self.repo, self.token, self.pw):
            w.setLayoutDirection(Qt.LeftToRight)
        self.repo.setPlaceholderText("username/repo")
        form = make_form()
        form.addRow("آدرس مخزن:", self.repo)
        form.addRow("توکن:", self.token)
        form.addRow("رمز رمزنگاری:", self.pw)
        ok = QPushButton("اتصال")
        ok.setProperty("role", "primary")
        cancel = QPushButton("انصراف")
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(ok)
        row.addWidget(cancel)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addLayout(row)

    def values(self):
        return self.repo.text().strip(), self.token.text().strip(), self.pw.text()


class VersionPickDialog(QDialog):
    def __init__(self, versions, parent=None):
        super().__init__(parent)
        self.setWindowTitle("انتخاب نسخه")
        self.setMinimumWidth(420)
        self.setSizeGripEnabled(True)
        self.lst = QListWidget()
        for v in reversed(versions):
            it = QListWidgetItem(f"نسخه {v['n']}   —   {fmt_dt(v['time'])}   —   {human_size(v['size'])}")
            it.setData(Qt.UserRole, v["n"])
            self.lst.addItem(it)
        self.lst.setCurrentRow(0)
        ok = QPushButton("دریافت این نسخه")
        ok.setProperty("role", "primary")
        cancel = QPushButton("انصراف")
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        self.lst.itemDoubleClicked.connect(lambda *_: self.accept())
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(ok)
        row.addWidget(cancel)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("کدام نسخه دریافت شود؟"))
        lay.addWidget(self.lst)
        lay.addLayout(row)

    def selected(self):
        it = self.lst.currentItem()
        return it.data(Qt.UserRole) if it else None


def startup_restore_flow():
    """اگر دیتابیس محلی نیست، پیشنهاد دریافت از گیت‌هاب. قبل از ساخته شدن پنجره اصلی صدا زده می‌شود."""
    cfg = SyncConfig()
    engine = SyncEngine(cfg)
    c = ask_buttons(
        None, "دیتابیس پیدا نشد",
        "روی این سیستم هنوز دیتابیسی وجود ندارد.\nمی‌خواهید دیتای ذخیره‌شده را از گیت‌هاب دریافت کنید؟",
        ["دریافت از گیت‌هاب", "شروع با دیتای خالی"], 0)
    if c != 0:
        return
    dlg = ConnectDialog(cfg)
    while True:
        if dlg.exec() != QDialog.Accepted:
            return
        repo, token, pw = dlg.values()
        try:
            parse_repo(repo)
        except SyncError as e:
            QMessageBox.warning(None, "خطا", str(e))
            continue
        cfg["repo"], cfg["token"], cfg["key"] = repo, token, ""
        ok, res = run_blocking(None, lambda p: engine.connect(pw, allow_init=False), "در حال اتصال…")
        if ok:
            break
        QMessageBox.warning(None, "خطا", err_text(res))
    ok, versions = run_blocking(None, lambda p: engine.list_versions(), "در حال دریافت لیست نسخه‌ها…")
    if not ok or not versions:
        QMessageBox.warning(None, "خطا", err_text(versions) if not ok else "هنوز هیچ نسخه‌ای روی مخزن نیست.")
        return
    pick = VersionPickDialog(versions)
    if pick.exec() != QDialog.Accepted or pick.selected() is None:
        return
    n = pick.selected()
    ok, info = run_blocking(None, lambda p: engine.fetch(n, DEFAULT_FILES_DIR, p), "در حال دریافت…")
    if not ok:
        QMessageBox.warning(None, "خطا", err_text(info))
        return
    try:
        root = apply_restore(info, None)
    except Exception as e:  # noqa: BLE001
        QMessageBox.warning(None, "خطا در بازگردانی", err_text(e))
        return
    cfg["last_version"], cfg["current_version"] = versions[-1]["n"], n
    cfg["last_sig"] = compute_sig(root)
    cfg["last_time"] = datetime.now().isoformat(timespec="seconds")
    cfg.save()


class SyncPage(QWidget):
    """صفحه همگام‌سازی: دکمه ارسال، وضعیت و لیست نسخه‌ها."""
    back = Signal()

    def __init__(self, sync: SyncManager):
        super().__init__()
        self.sync = sync
        back_btn = QPushButton("→ صفحه اصلی")
        back_btn.clicked.connect(self.back.emit)
        title = QLabel("همگام‌سازی با گیت‌هاب")
        tf = QFont()
        tf.setPointSize(14)
        tf.setBold(True)
        title.setFont(tf)
        head = QHBoxLayout()
        head.addWidget(back_btn)
        head.addWidget(title)
        head.addStretch()
        head.addWidget(logo_label())

        self.status = QLabel()
        self.status.setWordWrap(True)
        sf = QFont()
        sf.setPointSize(11)
        self.status.setFont(sf)
        self.sync_btn = QPushButton("همگام‌سازی الان")
        self.sync_btn.setProperty("role", "accent")
        bf = QFont()
        bf.setPointSize(13)
        bf.setBold(True)
        self.sync_btn.setFont(bf)
        self.sync_btn.setMinimumHeight(54)
        self.sync_btn.setMinimumWidth(220)
        self.sync_btn.clicked.connect(lambda: self.sync.sync_now(manual=True))
        top = QHBoxLayout()
        top.addWidget(self.sync_btn)
        top.addSpacing(16)
        top.addWidget(self.status, 1)

        # --- فایل‌های همگام‌نشده (فقط وقتی هست)
        self.unsynced_box = QGroupBox("فایل‌های همگام‌نشده (خطا)")
        self.unsynced_box.setStyleSheet(
            f"QGroupBox {{ border: 1px solid {SYNC_RED}; }} QGroupBox::title {{ color: {SYNC_RED}; }}")
        self.unsynced_why = QLabel()
        self.unsynced_why.setWordWrap(True)
        self.unsynced_table = UnsyncedTable()
        self.unsynced_table.setMaximumHeight(190)
        ul = QVBoxLayout(self.unsynced_box)
        ul.addWidget(self.unsynced_why)
        ul.addWidget(self.unsynced_table)
        self.unsynced_box.setVisible(False)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["نسخه", "تاریخ و ساعت", "حجم", "وضعیت"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.itemDoubleClicked.connect(lambda *_: self.restore_selected())

        self.restore_btn = QPushButton("بازگردانی نسخه انتخاب‌شده")
        self.restore_btn.setProperty("role", "primary")
        self.older_btn = QPushButton("◀ یک نسخه عقب‌تر")
        self.newer_btn = QPushButton("یک نسخه جلوتر ▶")
        self.reload_btn = QPushButton("به‌روزرسانی لیست")
        self.restore_btn.clicked.connect(self.restore_selected)
        self.older_btn.clicked.connect(lambda: self.step(-1))
        self.newer_btn.clicked.connect(lambda: self.step(1))
        self.reload_btn.clicked.connect(self.sync.refresh_versions)
        brow = QHBoxLayout()
        for b in (self.restore_btn, self.older_btn, self.newer_btn, self.reload_btn):
            brow.addWidget(b)
        brow.addStretch()
        hint = QLabel(
            "هر همگام‌سازی یک نسخه جدید می‌سازد. با بازگردانی یک نسخه، نسخه‌های دیگر پاک نمی‌شوند "
            "و می‌توانید دوباره به جلو بروید. قبل از هر بازگردانی از دیتای فعلی یک کپی ایمنی در پوشه "
            "sync_backups ذخیره می‌شود.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray;")
        box = QGroupBox("نسخه‌های روی گیت‌هاب")
        bl = QVBoxLayout(box)
        bl.addLayout(brow)
        bl.addWidget(self.table, 1)
        bl.addWidget(hint)

        lay = QVBoxLayout(self)
        lay.addLayout(head)
        lay.addLayout(top)
        lay.addWidget(self.unsynced_box)
        lay.addWidget(box, 1)

        sync.status.connect(self.set_status)
        sync.unsynced_changed.connect(self.fill_unsynced)
        sync.versions_loaded.connect(self.fill)
        sync.busy_changed.connect(self._busy)

    def set_status(self, kind, text):
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {STATUS_COLORS.get(kind, GRAY)};")

    def _busy(self, busy):
        for b in (self.sync_btn, self.restore_btn, self.older_btn, self.newer_btn, self.reload_btn):
            b.setEnabled(not busy)

    def fill_unsynced(self, items):
        self.unsynced_box.setVisible(bool(items))
        if items:
            self.unsynced_why.setText(reason_text())
            self.unsynced_table.fill(items)

    def refresh(self):
        self.set_status(*self.sync.last_status)
        self.fill_unsynced(self.sync.unsynced)
        self.fill(self.sync.versions)
        if self.sync.cfg.configured:
            self.sync.refresh_versions()
        else:
            self.sync.emit_status()

    def fill(self, versions):
        cur = self.sync.cfg["current_version"]
        self.table.setRowCount(0)
        for v in reversed(versions):
            r = self.table.rowCount()
            self.table.insertRow(r)
            cells = [f"نسخه {v['n']}", fmt_dt(v["time"]), human_size(v["size"]),
                     "● فعلی" if v["n"] == cur else ""]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setTextAlignment(Qt.AlignCenter)
                it.setData(Qt.UserRole, v["n"])
                self.table.setItem(r, c, it)
        if self.table.rowCount():
            self.table.selectRow(0)

    def _selected_n(self):
        row = self.table.currentRow()
        it = self.table.item(row, 0) if row >= 0 else None
        return it.data(Qt.UserRole) if it else None

    def restore_selected(self):
        n = self._selected_n()
        if n is None:
            QMessageBox.information(self, "همگام‌سازی", "یک نسخه را از لیست انتخاب کنید.")
            return
        self.ask_restore(n)

    def step(self, delta):
        ns = sorted(v["n"] for v in self.sync.versions)
        cur = self.sync.cfg["current_version"]
        cand = [n for n in ns if n < cur] if delta < 0 else [n for n in ns if n > cur]
        if not cand:
            QMessageBox.information(self, "همگام‌سازی",
                                    "نسخه قدیمی‌تری وجود ندارد." if delta < 0 else "نسخه جدیدتری وجود ندارد.")
            return
        self.ask_restore(cand[-1] if delta < 0 else cand[0])

    def ask_restore(self, n):
        if not self.sync.cfg.configured:
            QMessageBox.information(self, "همگام‌سازی", "ابتدا در تنظیمات ← گیت‌هاب اتصال را برقرار کنید.")
            return
        if confirm(self, "بازگردانی",
                   f"دیتای فعلی با نسخه {n} جایگزین می‌شود و برنامه دوباره باز می‌شود.\n"
                   "از دیتای فعلی یک کپی ایمنی ذخیره می‌شود. ادامه می‌دهید؟"):
            self.sync.restore(n)


class SyncSettingsTab(QWidget):
    """تب «گیت‌هاب» در تنظیمات."""

    def __init__(self, sync: SyncManager):
        super().__init__()
        self.sync = sync
        self.repo = QLineEdit()
        self.repo.setPlaceholderText("username/repo  یا  https://github.com/username/repo")
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.Password)
        self.token.setPlaceholderText("github_pat_…")
        self.show_tok = QCheckBox("نمایش توکن")
        self.show_tok.toggled.connect(
            lambda on: self.token.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.Password)
        for w in (self.repo, self.token, self.pw, self.pw2):
            w.setLayoutDirection(Qt.LeftToRight)
        self.keep = QSpinBox()
        self.keep.setRange(1, 100)
        self.auto = QCheckBox("همگام‌سازی خودکار بعد از هر تغییر")
        self.delay = QSpinBox()
        self.delay.setRange(5, 600)
        self.delay.setSuffix(" ثانیه")
        self.key_state = QLabel()
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        self.save_btn = QPushButton("ذخیره و تست اتصال")
        self.save_btn.setProperty("role", "primary")
        self.save_btn.clicked.connect(self.save)

        def hint(text):
            lb = QLabel(text)
            lb.setWordWrap(True)
            lb.setStyleSheet("color: gray;")
            return lb

        conn_box = QGroupBox("اتصال به گیت‌هاب")
        cf = make_form()
        cf.addRow("آدرس مخزن:", self.repo)
        cf.addRow("توکن (Token):", self.token)
        cf.addRow("", self.show_tok)
        cl = QVBoxLayout(conn_box)
        cl.addLayout(cf)
        cl.addWidget(hint(
            "مخزن حتماً باید «Private» باشد. توکن را از GitHub ← Settings ← Developer settings ← "
            "Fine-grained tokens بسازید، فقط به همین مخزن دسترسی بدهید و مجوز Contents را روی "
            "Read and write بگذارید."))

        enc_box = QGroupBox("رمزنگاری")
        ef = make_form()
        ef.addRow("وضعیت:", self.key_state)
        ef.addRow("رمز:", self.pw)
        ef.addRow("تکرار رمز:", self.pw2)
        el = QVBoxLayout(enc_box)
        el.addLayout(ef)
        el.addWidget(hint(
            "همه چیز (دیتابیس، فایل‌ها و حتی لیست فایل‌ها) قبل از ارسال با AES-256 رمز می‌شود. رمز فقط روی "
            "همین سیستم ذخیره می‌شود و هیچ‌وقت ارسال نمی‌شود. اگر رمز را گم کنید، بکاپ قابل بازیابی نیست! "
            "برای سیستم جدید همان رمز را وارد کنید. اگر وضعیت «تنظیم‌شده» است و رمز را خالی بگذارید، "
            "همان رمز قبلی استفاده می‌شود."))

        auto_box = QGroupBox("تاریخچه و همگام‌سازی خودکار")
        af = make_form()
        af.addRow("تعداد نسخه‌های نگه‌داری‌شده:", self.keep)
        af.addRow("", self.auto)
        af.addRow("صبر بعد از آخرین تغییر:", self.delay)
        al = QVBoxLayout(auto_box)
        al.addLayout(af)
        al.addWidget(hint(
            "نسخه‌های قدیمی‌تر از این تعداد از لیست حذف می‌شوند. اگر همگام‌سازی خودکار روشن باشد، "
            "برنامه تغییرات را تشخیص می‌دهد و بعد از مدتی که چیزی عوض نشد، خودش ارسال می‌کند "
            "(و موقع بستن برنامه هم یک بار)."))

        row = QHBoxLayout()
        row.addWidget(self.save_btn)
        row.addStretch()
        lay = QVBoxLayout(self)
        lay.addWidget(conn_box)
        lay.addWidget(enc_box)
        lay.addWidget(auto_box)
        lay.addLayout(row)
        lay.addWidget(self.msg)
        lay.addStretch(1)
        sync.busy_changed.connect(lambda b: self.save_btn.setEnabled(not b))

    def load(self):
        c = self.sync.cfg
        self.repo.setText(c["repo"])
        self.token.setText(c["token"])
        self.keep.setValue(int(c["keep"]))
        self.auto.setChecked(bool(c["auto"]))
        self.delay.setValue(int(c["delay"]))
        self.pw.clear()
        self.pw2.clear()
        self._key_state()

    def _key_state(self):
        ok = bool(self.sync.cfg["key"])
        self.key_state.setText("✓ رمز تنظیم و تأیید شده" if ok else "✗ هنوز رمزی تنظیم نشده")
        self.key_state.setStyleSheet(f"color: {SYNC_GREEN if ok else SYNC_RED};")

    def _say(self, text, color):
        self.msg.setText(text)
        self.msg.setStyleSheet(f"color: {color};")

    def save(self):
        repo, token = self.repo.text().strip(), self.token.text().strip()
        try:
            new = parse_repo(repo)
        except SyncError as e:
            self._say(str(e), SYNC_RED)
            return
        if not token:
            self._say("توکن را وارد کنید.", SYNC_RED)
            return
        pw = self.pw.text()
        if pw and pw != self.pw2.text():
            self._say("رمز و تکرار آن یکی نیست.", SYNC_RED)
            return
        c = self.sync.cfg
        try:
            old = parse_repo(c["repo"]) if c["repo"] else None
        except SyncError:
            old = None
        c["repo"], c["token"] = repo, token
        c["keep"], c["auto"], c["delay"] = self.keep.value(), self.auto.isChecked(), self.delay.value()
        if new != old:  # مخزن عوض شد: وضعیت قبلی معتبر نیست
            c["key"], c["last_version"], c["current_version"], c["last_sig"] = "", 0, 0, ""
            self.sync.versions = []
        if not pw and not c["key"]:
            c.save()
            self._key_state()
            self._say("رمز رمزنگاری را وارد کنید.", SYNC_RED)
            return
        c.save()
        self._say("در حال اتصال…", NAVY)
        self.sync.connect_repo(pw, self._after)

    def _after(self, ok, res):
        self._key_state()
        if not ok:
            self._say(res, SYNC_RED)
            return
        self.pw.clear()
        self.pw2.clear()
        text = "اتصال برقرار شد." + (" مخزن برای بکاپ راه‌اندازی شد." if res["created"] else " رمز با مخزن مطابقت دارد.")
        if not res["private"]:
            self._say(text + " ⚠ این مخزن عمومی (Public) است! دیتا رمز می‌شود، ولی بهتر است مخزن را Private کنید.",
                      SYNC_ORANGE)
        else:
            self._say(text, SYNC_GREEN)
        self.sync.refresh_versions()
