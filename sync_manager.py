"""هماهنگ‌کننده همگام‌سازی (تشخیص تغییر، ارسال خودکار/دستی، بازگردانی)."""
import sys
import time
from datetime import datetime

from PySide6.QtCore import QEventLoop, QObject, QProcess, QTimer, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from database import Database
from storage import Storage
from sync_core import (
    apply_restore, compute_sig, ConflictError, err_text, Job, oversized, run_blocking,
    scan_files, snapshot_db, SyncConfig, SyncEngine,
)
from unsynced import max_size_text, UnsyncedFilesDialog
from utils import ask_buttons, fmt_dt


class SyncManager(QObject):
    """هماهنگ‌کننده: تشخیص تغییر، همگام‌سازی خودکار/دستی، بازگردانی."""
    status = Signal(str, str)         # نوع (idle/pending/busy/ok/warn/error)، متن
    versions_loaded = Signal(list)
    busy_changed = Signal(bool)
    unsynced_changed = Signal(list)   # [(مسیر نسبی، حجم)] فایل‌های بزرگ‌تر از حد مجاز که همگام نمی‌شوند

    def __init__(self, db: Database, storage: Storage):
        super().__init__()
        self.db, self.storage = db, storage
        self.cfg = SyncConfig()
        self.engine = SyncEngine(self.cfg)
        self.job = None
        self.versions = []
        self.disabled = False
        self.blocked = False          # بعد از تداخل تا تصمیم کاربر، ارسال خودکار متوقف است
        self._pending = False
        self._seen_sig = None
        self._last_change = time.monotonic()
        self._next_try = 0.0
        self.last_status = ("idle", "")
        self.unsynced = []            # از روی دیسک؛ تا وقتی مشکل حل نشود می‌ماند
        self._shown_unsynced = None
        self._set_unsynced(oversized(scan_files(self.storage.root())))
        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self._poll)
        self.timer.start()

    @property
    def busy(self) -> bool:
        return self.job is not None

    # --- وضعیت
    def _emit(self, kind, text):
        self.last_status = (kind, text)
        self.status.emit(kind, text)

    def ok_text(self) -> str:
        if not self.cfg["last_time"]:
            return "هنوز همگام‌سازی انجام نشده است."
        try:
            t = fmt_dt(datetime.fromisoformat(self.cfg["last_time"]))
        except ValueError:
            t = self.cfg["last_time"]
        return f"آخرین همگام‌سازی: {t} (نسخه {self.cfg['current_version']})"

    def _set_unsynced(self, items) -> bool:
        items = sorted(items)
        if items == self.unsynced:
            return False
        self.unsynced = items
        self.unsynced_changed.emit(items)
        return True

    def unsynced_text(self) -> str:
        return (f"{len(self.unsynced)} فایل بزرگ‌تر از {max_size_text()} همگام نشده است "
                "(جزئیات در صفحه همگام‌سازی).")

    def emit_status(self):
        if not self.cfg.configured:
            self._emit("idle", "همگام‌سازی تنظیم نشده است (تنظیمات ← گیت‌هاب).")
            return
        if self.blocked:
            kind, text = "warn", "تداخل با نسخه گیت‌هاب؛ از صفحه همگام‌سازی تصمیم بگیرید."
        else:
            kind, text = "ok", self.ok_text()
        if self.unsynced:   # خطا (قرمز) تا وقتی فایل بزرگ مشکل‌دار هست
            kind, text = "error", f"{text} — {self.unsynced_text()}"
        self._emit(kind, text)

    def _notify_unsynced(self, manual: bool):
        """پنجره فهرست فایل‌های همگام‌نشده؛ در همگام‌سازی خودکار فقط وقتی فهرست تازه شده."""
        key = frozenset(self.unsynced)
        if not manual and key == self._shown_unsynced:
            return
        self._shown_unsynced = key
        QTimer.singleShot(0, lambda: UnsyncedFilesDialog(list(self.unsynced), QApplication.activeWindow()).exec())

    # --- اجرای کار
    def _run(self, fn, on_done, on_fail):
        job = Job(fn)
        self.job = job
        self.busy_changed.emit(True)
        job.progress.connect(lambda t: self._emit("busy", t))

        def finish(cb, arg):
            job.wait(3000)
            self.job = None
            self.busy_changed.emit(False)
            cb(arg)

        job.done.connect(lambda r: finish(on_done, r))
        job.failed.connect(lambda e: finish(on_fail, e))
        job.start()

    def _wait_idle(self, timeout_ms):
        if not self.busy:
            return
        loop = QEventLoop()
        self.busy_changed.connect(lambda b: loop.quit() if not b else None)
        QTimer.singleShot(timeout_ms, loop.quit)
        loop.exec()

    # --- اتصال
    def connect_repo(self, password, callback):
        if self.busy:
            return
        self._emit("busy", "در حال اتصال به گیت‌هاب…")

        def done(r):
            self.blocked = False
            self.emit_status()
            callback(True, r)

        def fail(e):
            self.emit_status()
            callback(False, err_text(e))

        self._run(lambda p: self.engine.connect(password or None), done, fail)

    # --- ارسال
    def sync_now(self, manual=True, overwrite=False):
        if self.disabled or self.busy:
            return
        if not self.cfg.configured:
            if manual:
                self._emit("warn", "ابتدا در تنظیمات ← گیت‌هاب اتصال را برقرار کنید.")
            return
        if manual:
            self.blocked = False
        root = self.storage.root()
        sig = compute_sig(root)
        try:
            db_bytes, dump = snapshot_db(self.db.conn)
        except Exception as e:  # noqa: BLE001
            self._emit("error", err_text(e))
            return
        self._emit("busy", "در حال همگام‌سازی…")
        self._run(lambda p: self.engine.sync(db_bytes, dump, root, p, overwrite),
                  lambda r: self._sync_done(r, sig, manual), self._sync_failed)

    def _record(self, r, sig):
        c = self.cfg
        c["last_version"] = c["current_version"] = r["n"]
        c["last_sig"] = sig
        c["last_time"] = datetime.now().isoformat(timespec="seconds")
        c.save()
        self.versions = r["versions"]
        self._pending = False

    def _sync_done(self, r, sig, manual=True):
        self._record(r, sig)
        self.versions_loaded.emit(self.versions)
        self._set_unsynced(r.get("skipped_info", []))
        if self.unsynced:
            # بقیه فایل‌ها ارسال شده‌اند ولی نتیجه «خطا» است، نه هشدار
            self.emit_status()
            self._notify_unsynced(manual)
        elif r["changed"]:
            self._emit("ok", self.ok_text())
        else:
            self._emit("ok", "تغییری برای ارسال نبود. " + self.ok_text())

    def _sync_failed(self, e):
        if isinstance(e, ConflictError):
            self.blocked = True
            self.emit_status()
            self._handle_conflict(e)
            return
        self._next_try = time.monotonic() + 120
        self._emit("error", err_text(e))

    def _handle_conflict(self, e):
        parent = QApplication.activeWindow()
        c = ask_buttons(
            parent, "نسخه جدیدتر روی گیت‌هاب",
            f"روی گیت‌هاب نسخه {e.remote_n} وجود دارد که روی این سیستم نیست "
            "(احتمالاً از سیستم دیگری ارسال شده).\n\n"
            "• دریافت: دیتای این سیستم با آخرین نسخه گیت‌هاب جایگزین می‌شود "
            "(از دیتای فعلی یک کپی ایمنی ذخیره می‌شود).\n"
            "• ارسال و رونویسی: دیتای این سیستم به‌عنوان نسخه جدید ثبت می‌شود.",
            ["دریافت نسخه گیت‌هاب", "ارسال و رونویسی", "فعلاً هیچ‌کدام"], 2)
        if c == 0:
            self.restore(None)
        elif c == 1:
            self.sync_now(manual=True, overwrite=True)

    # --- لیست نسخه‌ها
    def refresh_versions(self):
        if self.busy or not self.cfg.configured:
            return

        def done(v):
            self.versions = v
            self.versions_loaded.emit(v)
            self.emit_status()

        self._emit("busy", "در حال دریافت لیست نسخه‌ها…")
        self._run(lambda p: self.engine.list_versions(), done, lambda e: self._emit("error", err_text(e)))

    # --- بازگردانی
    def restore(self, n):
        if self.busy or not self.cfg.configured:
            return
        root = self.storage.root()
        self._emit("busy", "در حال دریافت نسخه…")
        self._run(lambda p: self.engine.fetch(n, root, p), self._restore_fetched,
                  lambda e: self._emit("error", err_text(e)))

    def _restore_fetched(self, info):
        self.disabled = True
        self.timer.stop()
        err = None
        root = self.storage.root()
        try:
            root = apply_restore(info, self.db)
        except Exception as e:  # noqa: BLE001
            err = e
        if err is None:
            c = self.cfg
            c["last_version"] = info["head"]
            c["current_version"] = info["n"]
            c["last_sig"] = compute_sig(root)
            c["last_time"] = datetime.now().isoformat(timespec="seconds")
            c.save()
            QMessageBox.information(
                QApplication.activeWindow(), "بازگردانی انجام شد",
                f"نسخه {info['n']} بازگردانی شد. برنامه دوباره باز می‌شود.\n"
                f"کپی دیتای قبلی در پوشه sync_backups کنار برنامه مانده است.")
        else:
            QMessageBox.warning(QApplication.activeWindow(), "خطا در بازگردانی",
                                f"{err_text(err)}\nبرنامه دوباره باز می‌شود. دیتای قبلی در پوشه sync_backups است.")
        self.restart_app()

    def restart_app(self):
        self.disabled = True
        args = sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv
        QProcess.startDetached(sys.executable, args)
        QApplication.quit()

    # --- تشخیص خودکار تغییر
    def _poll(self):
        if self.disabled or self.busy:
            return
        files = scan_files(self.storage.root())
        sig = compute_sig(self.storage.root(), files)
        if self._set_unsynced(oversized(files)):   # فایل بزرگ اضافه یا مشکلش حل شد
            self.emit_status()
        now = time.monotonic()
        if sig != self._seen_sig:
            self._seen_sig = sig
            self._last_change = now
        if not (self.cfg.configured and self.cfg["auto"]) or self.blocked:
            return
        if sig == self.cfg["last_sig"]:
            return
        if not self._pending:
            self._pending = True
            if self.unsynced:   # وضعیت قرمز فایل‌های بزرگ با پیام «در انتظار» پوشانده نشود
                self.emit_status()
            else:
                self._emit("pending", "تغییر جدید شناسایی شد؛ به‌زودی همگام می‌شود…")
        if now - self._last_change < self.cfg["delay"] or now < self._next_try:
            return
        self.sync_now(manual=False)

    def final_sync(self, parent):
        """موقع بستن برنامه: اگر تغییر همگام‌نشده‌ای مانده، یک بار همگام می‌کند."""
        if self.disabled:
            return
        self._wait_idle(60000)
        if not (self.cfg.configured and self.cfg["auto"]) or self.blocked:
            return
        root = self.storage.root()
        sig = compute_sig(root)
        if sig == self.cfg["last_sig"]:
            return
        try:
            db_bytes, dump = snapshot_db(self.db.conn)
        except Exception:  # noqa: BLE001
            return
        ok, res = run_blocking(parent, lambda p: self.engine.sync(db_bytes, dump, root, p, False),
                               "در حال همگام‌سازی نهایی…", 90000)
        if ok:
            self._record(res, sig)
            self._set_unsynced(res.get("skipped_info", []))
