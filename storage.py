"""مدیریت پوشه‌ها و فایل‌های سفارش‌ها روی دیسک و ساخت «خلاصه سفارش.txt»."""
import os
import shutil
from pathlib import Path

from config import (
    DEFAULT_FILES_DIR, ITEM_DIR_PREFIX, KIND_IN, KIND_LABELS, KIND_OUT, OLD_ITEM_DIR_PREFIX,
    OLD_ORDER_FILES_DIR, OLD_PURCHASES_DIR, ORDER_FILES_DIR, PURCHASES_DIR, SUMMARY_NAME,
)
from database import Database
from utils import money, order_no, safe_name, today_str, unique_path


# ------------------------------------------------------------------ مدیریت پوشه‌ها و فایل‌ها
class Storage:
    def __init__(self, db: Database):
        self.db = db

    # --- مسیرها
    def root(self) -> Path:
        v = self.db.get_setting("storage_root", "")
        return Path(v) if v else DEFAULT_FILES_DIR

    def set_root(self, path: Path):
        self.db.set_setting("storage_root", str(path))

    def order_dir_name(self, oid: int) -> str:
        company, title = self.db.order_names(oid)
        parts = [order_no(oid), safe_name(company, 50)]
        if title:
            parts.append(safe_name(title, 40))
        return " - ".join(p for p in parts if p)

    def order_dir(self, oid: int) -> Path:
        return self.root() / self.order_dir_name(oid)

    def migrate_folder_names(self):
        """پوشه‌های قدیمی با شماره چهاررقمی (0001 - ...) را به شماره سه‌رقمی (001 - ...) تغییر نام می‌دهد."""
        root = self.root()
        if not root.is_dir():
            return
        for oid in self.db.all_order_ids():
            if oid >= 1000:
                continue
            new_name = self.order_dir_name(oid)
            old_name = f"{oid:04d}" + new_name[len(order_no(oid)):]
            src, dst = root / old_name, root / new_name
            if old_name != new_name and src.exists() and not dst.exists():
                try:
                    shutil.move(str(src), str(dst))
                except OSError:
                    pass
            self._migrate_item_folders(dst)

    @staticmethod
    def _migrate_item_folders(order_dir: Path):
        """پوشه‌های قدیمی «خریدها/خرید 01» را به «آیتم‌ها/آیتم 01» تغییر نام می‌دهد."""
        try:
            old_parent, new_parent = order_dir / OLD_PURCHASES_DIR, order_dir / PURCHASES_DIR
            if old_parent.is_dir() and not new_parent.exists():
                shutil.move(str(old_parent), str(new_parent))
            if new_parent.is_dir():
                for sub in new_parent.iterdir():
                    prefix = OLD_ITEM_DIR_PREFIX + " "
                    if sub.is_dir() and sub.name.startswith(prefix):
                        target = new_parent / (ITEM_DIR_PREFIX + " " + sub.name[len(prefix):])
                        if not target.exists():
                            shutil.move(str(sub), str(target))
        except OSError:
            pass

    def attach_dir(self, oid: int, pid=None) -> Path:
        """همه فایل‌ها (سفارش و آیتم‌ها) داخل یک پوشه‌اند: «فایل‌های سفارش»."""
        return self.order_dir(oid) / ORDER_FILES_DIR

    # --- نام‌گذاری فایل‌ها: «عنوان 1»، و برای آیتم‌ها «عنوان آیتم 2 - 1»
    def file_base(self, oid: int) -> str:
        company, title = self.db.order_names(oid)
        return safe_name(title, 60) or safe_name(company, 60) or order_no(oid)

    def file_prefix(self, oid: int, pid=None) -> str:
        base = self.file_base(oid)
        if pid is None:
            return f"{base} "
        return f"{base} {ITEM_DIR_PREFIX} {self.db.purchase_no(pid)} - "

    def _used_stems(self, oid: int, folder: Path) -> set:
        used = {Path(fn).stem.casefold() for _i, _p, fn in self.db.all_attachments(oid)}
        if folder.is_dir():
            used |= {p.stem.casefold() for p in folder.iterdir() if p.is_file()}
        return used

    def _next_name(self, oid, pid, src_name, used: set) -> str:
        prefix = self.file_prefix(oid, pid)
        ext = Path(src_name).suffix
        n = 1
        while f"{prefix}{n}".casefold() in used:
            n += 1
        used.add(f"{prefix}{n}".casefold())
        return f"{prefix}{n}{ext}"

    def normalize_files(self, oid: int):
        """نام همه فایل‌های سفارش را به الگوی استاندارد (عنوان + عدد) برمی‌گرداند. خطاها را لیست می‌کند."""
        folder = self.attach_dir(oid)
        counters, plan, failed = {}, [], []
        for att_id, pid, fn in self.db.all_attachments(oid):
            counters[pid] = counters.get(pid, 0) + 1
            new = f"{self.file_prefix(oid, pid)}{counters[pid]}{Path(fn).suffix}"
            if new != fn and (folder / fn).is_file():
                plan.append((att_id, fn, new))
        staged = []
        for att_id, old, new in plan:   # مرحله ۱: نام موقت (برای جلوگیری از برخورد نام‌ها)
            tmp = folder / f".arvin_tmp_{att_id}{Path(old).suffix}"
            try:
                os.replace(folder / old, tmp)
                staged.append((att_id, old, tmp, new))
            except OSError as e:
                failed.append(f"{old} ({e})")
        for att_id, old, tmp, new in staged:   # مرحله ۲: نام نهایی
            dst = folder / new
            if dst.exists():
                dst = unique_path(folder, new)
            try:
                os.replace(tmp, dst)
                self.db.rename_attachment(att_id, dst.name)
            except OSError as e:
                failed.append(f"{old} ({e})")
                try:
                    os.replace(tmp, folder / old)
                except OSError:
                    pass
        return failed

    # --- انتقال از ساختار قدیمی («فایل سفارش» + «آیتم‌ها/آیتم 01») به ساختار جدید
    def legacy_orders(self):
        out = []
        if not self.root().is_dir():
            return out
        for oid in self.db.all_order_ids():
            od = self.order_dir(oid)
            if od.is_dir() and any(
                (od / d).is_dir() for d in (OLD_ORDER_FILES_DIR, PURCHASES_DIR, OLD_PURCHASES_DIR)
            ):
                out.append(oid)
        return out

    def migrate_files_layout(self):
        moved, failed = 0, []
        for oid in self.legacy_orders():
            od = self.order_dir(oid)
            self._migrate_item_folders(od)
            new_dir = self.attach_dir(oid)
            for att_id, pid, fn in self.db.all_attachments(oid):
                if pid is None:
                    src = od / OLD_ORDER_FILES_DIR / fn
                else:
                    src = od / PURCHASES_DIR / f"{ITEM_DIR_PREFIX} {self.db.purchase_no(pid):02d}" / fn
                if not src.is_file():
                    continue
                try:
                    new_dir.mkdir(parents=True, exist_ok=True)
                    dst = unique_path(new_dir, fn)
                    shutil.move(str(src), str(dst))
                    if dst.name != fn:
                        self.db.rename_attachment(att_id, dst.name)
                    moved += 1
                except OSError as e:
                    failed.append(f"{od.name} / {fn} ({e})")
            try:   # پوشه‌های قدیمیِ خالی پاک شوند
                items = od / PURCHASES_DIR
                if items.is_dir():
                    for sub in items.iterdir():
                        try:
                            sub.rmdir()
                        except OSError:
                            pass
                    items.rmdir()
            except OSError:
                pass
            try:
                (od / OLD_ORDER_FILES_DIR).rmdir()
            except OSError:
                pass
            try:
                failed += self.normalize_files(oid)
                self.write_summary(oid)
            except OSError as e:
                failed.append(f"{od.name} ({e})")
        return moved, failed

    def list_attachments(self, oid: int, pid=None):
        base = self.attach_dir(oid, pid)
        return [(aid, fn, base / fn) for aid, fn in self.db.attachments(oid, pid)]

    # --- عملیات
    def rename_order_folder(self, oid: int, old_name: str):
        """اگر نام/عنوان سفارش عوض شده، پوشه‌اش هم تغییر نام می‌دهد."""
        new_name = self.order_dir_name(oid)
        if not old_name or old_name == new_name:
            return
        src, dst = self.root() / old_name, self.root() / new_name
        if src.exists() and not dst.exists():
            shutil.move(str(src), str(dst))

    def apply_attachments(self, oid: int, pid, adds, removes):
        dest = self.attach_dir(oid, pid)
        for att_id in removes:
            row = self.db.get_attachment(att_id)
            if row:
                try:
                    (dest / row[2]).unlink()
                except FileNotFoundError:
                    pass
                self.db.delete_attachment(att_id)
        if adds:
            dest.mkdir(parents=True, exist_ok=True)
        used = self._used_stems(oid, dest)
        for src in adds:
            target = dest / self._next_name(oid, pid, Path(src).name, used)
            shutil.copy2(src, target)
            self.db.add_attachment(oid, pid, target.name)

    def purge_purchase(self, oid: int, pid: int, delete_files: bool = True):
        """حذف نهایی یک آیتم. اگر delete_files باشد فقط فایل‌های همین آیتم پاک می‌شوند (پوشه مشترک است)."""
        folder = self.attach_dir(oid)
        names = [fn for _i, fn in self.db.attachments(oid, pid)]
        self.db.purge_purchase(pid)
        if delete_files:
            for fn in names:
                try:
                    (folder / fn).unlink()
                except OSError:
                    pass

    def purge_order(self, oid: int, delete_files: bool):
        """حذف نهایی سفارش از دیتابیس؛ در صورت نیاز پوشه فایل‌هایش هم پاک می‌شود."""
        folder = self.order_dir(oid)
        self.db.purge_order(oid)
        if delete_files and folder.exists():
            shutil.rmtree(folder, ignore_errors=True)

    def folders_with_number(self, oid: int):
        """پوشه‌هایی داخل پوشه ذخیره که با شماره این سفارش شروع می‌شوند («NNN - …»)."""
        root = self.root()
        prefix = f"{order_no(oid)} - "
        try:
            return sorted(p for p in root.iterdir() if p.is_dir() and p.name.startswith(prefix))
        except OSError:
            return []

    def move_all(self, new_root: Path):
        """پوشه همه سفارش‌ها را از مسیر فعلی به مسیر جدید منتقل می‌کند."""
        old_root = self.root()
        moved, failed = 0, []
        for oid in self.db.all_order_ids():
            name = self.order_dir_name(oid)
            src, dst = old_root / name, new_root / name
            if not src.exists():
                continue
            if dst.exists():
                failed.append(f"{name} (در مقصد وجود دارد)")
                continue
            try:
                shutil.move(str(src), str(dst))
                moved += 1
            except OSError as e:
                failed.append(f"{name} ({e})")
        return moved, failed

    def write_summary(self, oid: int):
        o = self.db.get_order(oid)
        if not o or self.db.is_order_deleted(oid):   # سفارش داخل سطل: فایل‌هایش دست‌نخورده می‌ماند
            return
        company, title, date_, status, income, notes = o
        purchases = self.db.purchases(oid)
        total = sum(p[5] for p in purchases if p[7] == KIND_OUT)
        received = sum(p[5] for p in purchases if p[7] == KIND_IN)
        per_out = {name: 0 for _, name in self.db.list_accounts()}
        per_in = {}
        for p in purchases:
            bucket = per_out if p[7] == KIND_OUT else per_in
            bucket[p[4]] = bucket.get(p[4], 0) + p[5]

        L = []
        L.append(f"خلاصه سفارش شماره {order_no(oid)}")
        L.append("=" * 44)
        L.append(f"سفارش‌دهنده: {company}")
        if title:
            L.append(f"عنوان: {title}")
        L.append(f"تاریخ: {date_}")
        L.append(f"وضعیت: {status}")
        if notes:
            L.append("توضیحات:")
            L.append(notes)
        L.append("")
        L.append("--- خلاصه مالی ---")
        acc_id, deposit = self.db.order_extra(oid)
        acc_names = dict(self.db.list_accounts())
        L.append(f"درآمد سفارش: {money(income)}"
                 + (f"   (واریز به حساب: {acc_names[acc_id]})" if acc_id in acc_names else ""))
        if self.db.deposit_enabled():
            L.append(f"بیعانه دریافتی: {money(deposit)}")
            L.append(f"مانده مبلغ سفارش: {money(income - deposit)}")
        L.append(f"واریزی‌ها (واریز به حساب): {money(received)}")
        for name, v in per_in.items():
            L.append(f"   - {name}: {money(v)}")
        L.append(f"جمع کل درآمد: {money(income + received)}")
        L.append(f"جمع پرداخت‌ها (پرداخت از حساب): {money(total)}")
        for name, v in per_out.items():
            L.append(f"   - {name}: {money(v)}")
        L.append(f"سود خالص: {money(income + received - total)}")
        L.append("")
        L.append("--- آیتم‌ها ---")
        if not purchases:
            L.append("(آیتمی ثبت نشده)")
        for pid, no, d, _aid, aname, amt, desc, kind in purchases:
            L.append(f"{no}) {KIND_LABELS.get(kind, '')} | تاریخ: {d} | حساب: {aname} | مبلغ: {money(amt)}")
            if desc:
                L.append(f"    شرح: {desc}")
            files = self.db.attachments(oid, pid)
            if files:
                L.append("    فایل‌ها: " + "، ".join(f[1] for f in files))
        order_files = self.db.attachments(oid, None)
        if order_files:
            L.append("")
            L.append("--- فایل‌های سفارش ---")
            for _id, fn in order_files:
                L.append(f"  {fn}")
        L.append("")
        L.append(f"آخرین به‌روزرسانی: {today_str()}")

        folder = self.order_dir(oid)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / SUMMARY_NAME).write_text("\n".join(L) + "\n", encoding="utf-8-sig")

    def refresh_all_summaries(self):
        for oid in self.db.active_order_ids():
            try:
                self.write_summary(oid)
            except OSError:
                pass
