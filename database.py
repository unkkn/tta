"""دیتابیس SQLite (حساب‌ها، وضعیت‌ها، سفارش‌ها، آیتم‌ها، پیوست‌ها)."""
import sqlite3
import time
from datetime import datetime

from config import DEFAULT_ACCOUNTS, DEFAULT_STATUSES, KIND_IN, KIND_OUT, SYNC_BACKUP_DIR
from utils import parse_ymd


# ------------------------------------------------------------------ دیتابیس
PURCHASES_SQL = """
CREATE TABLE IF NOT EXISTS purchases(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    no INTEGER NOT NULL DEFAULT 1,
    date TEXT NOT NULL DEFAULT '',
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
    amount INTEGER NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'out'
)
"""


class Database:
    def __init__(self, path: str):
        self.path = path
        self.conn = sqlite3.connect(path)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._backup_before_migration()
        self._init_schema()

    def _backup_before_migration(self):
        """قبل از افزودن ستون‌های جدید (حساب واریز، بیعانه، سطل بازیافت) یک نسخه ایمنی از دیتابیس می‌گیرد."""
        try:
            tables = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "orders" not in tables:
                return
            cols = [r[1] for r in self.conn.execute("PRAGMA table_info(orders)")]
            pcols = [r[1] for r in self.conn.execute("PRAGMA table_info(purchases)")]
            if "income_account_id" in cols and "deposit" in cols and "deleted_at" in cols and (
                not pcols or "deleted_at" in pcols
            ):
                return
            dest = SYNC_BACKUP_DIR / (time.strftime("%Y%m%d-%H%M%S") + "-premigrate")
            dest.mkdir(parents=True, exist_ok=True)
            out = sqlite3.connect(str(dest / "arvin_accounting.db"))
            try:
                self.conn.backup(out)
            finally:
                out.close()
        except (sqlite3.Error, OSError):
            pass

    def _init_schema(self):
        c = self.conn
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings(
                key TEXT PRIMARY KEY, value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS accounts(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS orders(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                date TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'در حال انجام',
                income INTEGER NOT NULL DEFAULT 0,
                notes TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS statuses(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                sort INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        if "opening" not in [r[1] for r in c.execute("PRAGMA table_info(accounts)")]:
            c.execute("ALTER TABLE accounts ADD COLUMN opening INTEGER NOT NULL DEFAULT 0")
        ocols = [r[1] for r in c.execute("PRAGMA table_info(orders)")]
        if "income_account_id" not in ocols:   # حسابی که مبلغ سفارش به آن واریز شده
            c.execute("ALTER TABLE orders ADD COLUMN income_account_id INTEGER REFERENCES accounts(id) ON DELETE RESTRICT")
        if "deposit" not in ocols:             # بیعانه (بخشی از مبلغ سفارش؛ فقط برای نمایش مانده)
            c.execute("ALTER TABLE orders ADD COLUMN deposit INTEGER NOT NULL DEFAULT 0")
        if "deleted_at" not in ocols:          # سطل بازیافت: زمان حذف (NULL = حذف نشده)
            c.execute("ALTER TABLE orders ADD COLUMN deleted_at TEXT")
        self._migrate_old_purchases()
        c.executescript(PURCHASES_SQL + ";")
        if "kind" not in [r[1] for r in c.execute("PRAGMA table_info(purchases)")]:
            # out = پرداخت از حساب (هزینه)،  in = واریز به حساب (درآمد)
            c.execute("ALTER TABLE purchases ADD COLUMN kind TEXT NOT NULL DEFAULT 'out'")
        if "deleted_at" not in [r[1] for r in c.execute("PRAGMA table_info(purchases)")]:
            c.execute("ALTER TABLE purchases ADD COLUMN deleted_at TEXT")
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS attachments(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                purchase_id INTEGER REFERENCES purchases(id) ON DELETE CASCADE,
                filename TEXT NOT NULL
            );
            """
        )
        if self.get_setting("accounts_seeded") != "1":
            for name in DEFAULT_ACCOUNTS:
                c.execute("INSERT OR IGNORE INTO accounts(name) VALUES(?)", (name,))
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('accounts_seeded','1')")
        if self.get_setting("statuses_seeded") != "1":
            names = list(DEFAULT_STATUSES)
            # وضعیت‌هایی که سفارش‌های قبلی دارند هم نگه داشته می‌شوند تا چیزی از دست نرود
            used = [r[0] for r in c.execute("SELECT status FROM orders GROUP BY status ORDER BY MIN(id)").fetchall()]
            names += [s for s in used if s and s not in names]
            for i, n in enumerate(names):
                c.execute("INSERT OR IGNORE INTO statuses(name, sort) VALUES(?,?)", (n, i))
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('statuses_seeded','1')")
        c.commit()

    def _migrate_old_purchases(self):
        """نسخه قبلی نام حساب را به‌صورت متن نگه می‌داشت؛ به account_id تبدیل می‌شود."""
        c = self.conn
        cols = [r[1] for r in c.execute("PRAGMA table_info(purchases)")]
        if "account" not in cols:
            return
        for (name,) in c.execute("SELECT DISTINCT account FROM purchases").fetchall():
            c.execute("INSERT OR IGNORE INTO accounts(name) VALUES(?)", (name,))
        c.execute("ALTER TABLE purchases RENAME TO purchases_old")
        c.execute(PURCHASES_SQL)
        rows = c.execute(
            "SELECT o.id, o.order_id, o.date, a.id, o.amount, o.description "
            "FROM purchases_old o JOIN accounts a ON a.name = o.account ORDER BY o.id"
        ).fetchall()
        counters = {}
        for pid, oid, d, aid, amt, desc in rows:
            counters[oid] = counters.get(oid, 0) + 1
            c.execute(
                "INSERT INTO purchases(id,order_id,no,date,account_id,amount,description) "
                "VALUES(?,?,?,?,?,?,?)",
                (pid, oid, counters[oid], d, aid, amt, desc),
            )
        c.execute("DROP TABLE purchases_old")
        c.commit()

    # --- تنظیمات
    def get_setting(self, key, default=None):
        r = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r[0] if r else default

    def set_setting(self, key, value):
        self.conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, value))
        self.conn.commit()

    # --- حساب‌ها
    def list_accounts(self):
        return self.conn.execute("SELECT id, name FROM accounts ORDER BY id").fetchall()

    def account_usage(self):
        rows = self.conn.execute(
            "SELECT account_id, COUNT(*) FROM purchases GROUP BY account_id"
        ).fetchall()
        usage = dict(rows)
        for aid, n in self.conn.execute(
            "SELECT income_account_id, COUNT(*) FROM orders WHERE income_account_id IS NOT NULL GROUP BY income_account_id"
        ):
            usage[aid] = usage.get(aid, 0) + n
        return usage

    def deposit_enabled(self) -> bool:
        return self.get_setting("deposit_enabled", "1") == "1"

    def add_account(self, name, opening=0):
        cur = self.conn.execute("INSERT INTO accounts(name, opening) VALUES(?,?)", (name, opening))
        self.conn.commit()
        return cur.lastrowid

    def accounts_full(self):
        """(id, name, موجودی اولیه) — موجودی اولیه به تومان ذخیره می‌شود."""
        return self.conn.execute("SELECT id, name, opening FROM accounts ORDER BY id").fetchall()

    def set_account_opening(self, aid, amount):
        self.conn.execute("UPDATE accounts SET opening=? WHERE id=?", (amount, aid))
        self.conn.commit()

    def account_totals(self):
        """{account_id: (جمع واریزی‌ها، جمع پرداختی‌ها)} از روی آیتم‌های سفارش‌ها."""
        rows = self.conn.execute(
            "SELECT p.account_id, "
            "COALESCE(SUM(CASE WHEN p.kind='in' THEN p.amount END), 0), "
            "COALESCE(SUM(CASE WHEN p.kind='out' THEN p.amount END), 0) "
            "FROM purchases p JOIN orders o ON o.id = p.order_id "
            "WHERE p.deleted_at IS NULL AND o.deleted_at IS NULL GROUP BY p.account_id"
        ).fetchall()
        totals = {aid: (i, o) for aid, i, o in rows}
        # مبلغ سفارش‌هایی که به یک حساب واریز شده‌اند
        for aid, s_ in self.conn.execute(
            "SELECT income_account_id, COALESCE(SUM(income), 0) FROM orders "
            "WHERE income_account_id IS NOT NULL AND deleted_at IS NULL GROUP BY income_account_id"
        ):
            i, o = totals.get(aid, (0, 0))
            totals[aid] = (i + s_, o)
        return totals

    def account_movements(self, aid):
        """گردش یک حساب، قدیمی‌ترین اول:
        (purchase_id, order_id, company, title, no, date, kind, amount, description)"""
        rows = self.conn.execute(
            "SELECT p.id, p.order_id, o.company, o.title, p.no, p.date, p.kind, p.amount, p.description "
            "FROM purchases p JOIN orders o ON o.id = p.order_id "
            "WHERE p.account_id=? AND p.deleted_at IS NULL AND o.deleted_at IS NULL",
            (aid,),
        ).fetchall()
        rows = list(rows)
        # مبلغ سفارش‌هایی که به این حساب واریز شده (شماره آیتم 0 = خودِ مبلغ سفارش)
        for oid, company, title, d, inc in self.conn.execute(
            "SELECT id, company, title, date, income FROM orders "
            "WHERE income_account_id=? AND income<>0 AND deleted_at IS NULL",
            (aid,),
        ):
            rows.append((0, oid, company, title, 0, d, KIND_IN, inc, ""))
        rows.sort(key=lambda r: (parse_ymd(r[5]) or (0, 0, 0), r[1], r[4], r[0]))
        return rows

    def rename_account(self, aid, name):
        self.conn.execute("UPDATE accounts SET name=? WHERE id=?", (name, aid))
        self.conn.commit()

    def delete_account(self, aid):
        self.conn.execute("DELETE FROM accounts WHERE id=?", (aid,))
        self.conn.commit()

    # --- وضعیت‌ها
    def list_statuses(self):
        return self.conn.execute("SELECT id, name FROM statuses ORDER BY sort, id").fetchall()

    def status_names(self):
        return [n for _, n in self.list_statuses()]

    def status_usage(self):
        return dict(self.conn.execute("SELECT status, COUNT(*) FROM orders GROUP BY status").fetchall())

    def add_status(self, name):
        nxt = self.conn.execute("SELECT COALESCE(MAX(sort), -1) + 1 FROM statuses").fetchone()[0]
        self.conn.execute("INSERT INTO statuses(name, sort) VALUES(?,?)", (name, nxt))
        self.conn.commit()

    def rename_status(self, sid, new):
        """نام وضعیت و وضعیت همه سفارش‌هایی که از آن استفاده می‌کنند را عوض می‌کند."""
        old = self.conn.execute("SELECT name FROM statuses WHERE id=?", (sid,)).fetchone()[0]
        with self.conn:
            self.conn.execute("UPDATE statuses SET name=? WHERE id=?", (new, sid))
            self.conn.execute("UPDATE orders SET status=? WHERE status=?", (new, old))

    def delete_status(self, sid):
        self.conn.execute("DELETE FROM statuses WHERE id=?", (sid,))
        self.conn.commit()

    def move_status(self, sid, delta):
        ids = [i for i, _ in self.list_statuses()]
        if sid not in ids:
            return
        i = ids.index(sid)
        j = i + delta
        if not 0 <= j < len(ids):
            return
        ids[i], ids[j] = ids[j], ids[i]
        with self.conn:
            for pos, x in enumerate(ids):
                self.conn.execute("UPDATE statuses SET sort=? WHERE id=?", (pos, x))

    # --- سفارش‌ها
    def orders_summary(self, search: str = ""):
        q = """
            SELECT o.id, o.company, o.title, o.date, o.status,
                   o.income + COALESCE(SUM(CASE WHEN p.kind = 'in' THEN p.amount END), 0),
                   COALESCE(SUM(CASE WHEN p.kind = 'out' THEN p.amount END), 0)
            FROM orders o LEFT JOIN purchases p ON p.order_id = o.id AND p.deleted_at IS NULL
            WHERE o.deleted_at IS NULL AND (o.company LIKE :s OR o.title LIKE :s OR o.status LIKE :s)
            GROUP BY o.id ORDER BY o.id DESC
        """
        return self.conn.execute(q, {"s": f"%{search}%"}).fetchall()

    def orders_with_base_date(self):
        """برای داشبورد: (id, company, title, status, income, cost, base)

        base = قدیمی‌ترین تاریخ معتبر بین تاریخ سفارش و تاریخ همه آیتم‌هایش،
        به‌صورت (سال, ماه, روز)؛ اگر هیچ تاریخ معتبری نباشد None.
        """
        orders = self.conn.execute(
            "SELECT o.id, o.company, o.title, o.date, o.status, "
            "o.income + COALESCE((SELECT SUM(p.amount) FROM purchases p WHERE p.order_id = o.id AND p.kind = 'in' AND p.deleted_at IS NULL), 0), "
            "COALESCE((SELECT SUM(p.amount) FROM purchases p WHERE p.order_id = o.id AND p.kind = 'out' AND p.deleted_at IS NULL), 0) "
            "FROM orders o WHERE o.deleted_at IS NULL"
        ).fetchall()
        pdates = {}
        for oid, d in self.conn.execute("SELECT order_id, date FROM purchases WHERE deleted_at IS NULL"):
            pdates.setdefault(oid, []).append(d)
        out = []
        for oid, company, title, d, status, income, cost in orders:
            cands = [t for t in map(parse_ymd, [d] + pdates.get(oid, [])) if t]
            out.append((oid, company, title, status, income, cost, min(cands) if cands else None))
        return out

    def all_order_ids(self):
        """همه سفارش‌ها، با سفارش‌های داخل سطل (برای کار با پوشه‌ها روی دیسک)."""
        return [r[0] for r in self.conn.execute("SELECT id FROM orders ORDER BY id")]

    def active_order_ids(self):
        return [r[0] for r in self.conn.execute("SELECT id FROM orders WHERE deleted_at IS NULL ORDER BY id")]

    def is_order_deleted(self, oid: int) -> bool:
        r = self.conn.execute("SELECT deleted_at FROM orders WHERE id=?", (oid,)).fetchone()
        return bool(r and r[0])

    def get_order(self, oid: int):
        return self.conn.execute(
            "SELECT company, title, date, status, income, notes FROM orders WHERE id=?",
            (oid,),
        ).fetchone()

    def order_names(self, oid: int):
        r = self.conn.execute("SELECT company, title FROM orders WHERE id=?", (oid,)).fetchone()
        return r if r else ("", "")

    def next_order_id(self) -> int:
        """کوچک‌ترین شماره سفارشِ آزاد (۱، ۲، ۳، …). شماره سفارش‌های داخل سطل رزرو است و
        فقط بعد از حذف نهایی آزاد می‌شود."""
        used = {r[0] for r in self.conn.execute("SELECT id FROM orders")}
        n = 1
        while n in used:
            n += 1
        return n

    def order_extra(self, oid: int):
        """(income_account_id یا None، بیعانه)"""
        r = self.conn.execute("SELECT income_account_id, deposit FROM orders WHERE id=?", (oid,)).fetchone()
        return (r[0], r[1]) if r else (None, 0)

    def save_order(self, oid, company, title, date_, status, income, notes,
                   income_account_id=None, deposit=0) -> int:
        if oid is None:
            oid = self.next_order_id()
            self.conn.execute(
                "INSERT INTO orders(id,company,title,date,status,income,notes,income_account_id,deposit) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (oid, company, title, date_, status, income, notes, income_account_id, deposit),
            )
        else:
            self.conn.execute(
                "UPDATE orders SET company=?,title=?,date=?,status=?,income=?,notes=?,"
                "income_account_id=?,deposit=? WHERE id=?",
                (company, title, date_, status, income, notes, income_account_id, deposit, oid),
            )
        self.conn.commit()
        return oid

    # --- سطل بازیافت (سفارش‌ها)
    @staticmethod
    def _now() -> str:
        return datetime.now().isoformat(sep=" ", timespec="seconds")

    def trash_order(self, oid: int):
        """حذف نرم: فقط علامت می‌خورد؛ هیچ ردیف و فایلی پاک نمی‌شود."""
        self.conn.execute("UPDATE orders SET deleted_at=? WHERE id=? AND deleted_at IS NULL", (self._now(), oid))
        self.conn.commit()

    def restore_order(self, oid: int):
        self.conn.execute("UPDATE orders SET deleted_at=NULL WHERE id=?", (oid,))
        self.conn.commit()

    def trashed_orders(self):
        """[(id, company, title, date, status, deleted_at)] جدیدترین حذف اول."""
        return self.conn.execute(
            "SELECT id, company, title, date, status, deleted_at FROM orders "
            "WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC, id DESC"
        ).fetchall()

    def purge_order(self, oid: int):
        """حذف نهایی سفارش و آیتم‌ها و پیوست‌هایش از دیتابیس."""
        self.conn.execute("DELETE FROM orders WHERE id=?", (oid,))
        # شمارنده خودکار هم به بزرگ‌ترین شماره موجود برگردد (برای ابزارهای دیگر مثل اپ موبایل)
        self.conn.execute(
            "UPDATE sqlite_sequence SET seq=(SELECT COALESCE(MAX(id), 0) FROM orders) WHERE name='orders'"
        )
        self.conn.commit()

    # --- آیتم‌ها: (id, no, date, account_id, account_name, amount, description, kind)
    def purchases(self, oid: int):
        return self.conn.execute(
            "SELECT p.id, p.no, p.date, p.account_id, a.name, p.amount, p.description, p.kind "
            "FROM purchases p JOIN accounts a ON a.id = p.account_id "
            "WHERE p.order_id=? AND p.deleted_at IS NULL ORDER BY p.no, p.id",
            (oid,),
        ).fetchall()

    def trashed_purchases(self, oid: int):
        """آیتم‌های حذف‌شده یک سفارش: (id, no, date, account_id, account_name, amount, description, kind, deleted_at)"""
        return self.conn.execute(
            "SELECT p.id, p.no, p.date, p.account_id, a.name, p.amount, p.description, p.kind, p.deleted_at "
            "FROM purchases p JOIN accounts a ON a.id = p.account_id "
            "WHERE p.order_id=? AND p.deleted_at IS NOT NULL ORDER BY p.deleted_at DESC, p.no",
            (oid,),
        ).fetchall()

    def trashed_purchase_count(self, oid: int) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) FROM purchases WHERE order_id=? AND deleted_at IS NOT NULL", (oid,)
        ).fetchone()[0]

    def trash_purchase(self, pid: int):
        self.conn.execute("UPDATE purchases SET deleted_at=? WHERE id=? AND deleted_at IS NULL", (self._now(), pid))
        self.conn.commit()

    def restore_purchase(self, pid: int):
        self.conn.execute("UPDATE purchases SET deleted_at=NULL WHERE id=?", (pid,))
        self.conn.commit()

    def all_attachments(self, oid: int):
        """همه پیوست‌های یک سفارش: [(id, purchase_id یا None، filename)] به ترتیب ثبت."""
        return self.conn.execute(
            "SELECT id, purchase_id, filename FROM attachments WHERE order_id=? ORDER BY id", (oid,)
        ).fetchall()

    def rename_attachment(self, att_id: int, filename: str):
        self.conn.execute("UPDATE attachments SET filename=? WHERE id=?", (filename, att_id))
        self.conn.commit()

    def purchase_no(self, pid: int) -> int:
        r = self.conn.execute("SELECT no FROM purchases WHERE id=?", (pid,)).fetchone()
        return r[0] if r else 0

    def save_purchase(self, pid, oid, date_, account_id, amount, desc, kind=KIND_OUT) -> int:
        if pid is None:
            no = self.conn.execute(
                "SELECT COALESCE(MAX(no), 0) + 1 FROM purchases WHERE order_id=?", (oid,)
            ).fetchone()[0]
            cur = self.conn.execute(
                "INSERT INTO purchases(order_id,no,date,account_id,amount,description,kind) "
                "VALUES(?,?,?,?,?,?,?)",
                (oid, no, date_, account_id, amount, desc, kind),
            )
            pid = cur.lastrowid
        else:
            self.conn.execute(
                "UPDATE purchases SET date=?,account_id=?,amount=?,description=?,kind=? WHERE id=?",
                (date_, account_id, amount, desc, kind, pid),
            )
        self.conn.commit()
        return pid

    def purge_purchase(self, pid: int):
        self.conn.execute("DELETE FROM purchases WHERE id=?", (pid,))
        self.conn.commit()

    # --- پیوست‌ها (purchase_id=None یعنی فایل خود سفارش)
    def attachments(self, oid: int, pid=None):
        return self.conn.execute(
            "SELECT id, filename FROM attachments WHERE order_id=? AND purchase_id IS ? ORDER BY id",
            (oid, pid),
        ).fetchall()

    def attachment_counts(self, oid: int):
        rows = self.conn.execute(
            "SELECT purchase_id, COUNT(*) FROM attachments "
            "WHERE order_id=? AND purchase_id IS NOT NULL GROUP BY purchase_id",
            (oid,),
        ).fetchall()
        return dict(rows)

    def get_attachment(self, att_id: int):
        return self.conn.execute(
            "SELECT order_id, purchase_id, filename FROM attachments WHERE id=?", (att_id,)
        ).fetchone()

    def add_attachment(self, oid, pid, filename) -> int:
        cur = self.conn.execute(
            "INSERT INTO attachments(order_id,purchase_id,filename) VALUES(?,?,?)",
            (oid, pid, filename),
        )
        self.conn.commit()
        return cur.lastrowid

    def delete_attachment(self, att_id: int):
        self.conn.execute("DELETE FROM attachments WHERE id=?", (att_id,))
        self.conn.commit()
