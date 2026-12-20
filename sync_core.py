"""هسته همگام‌سازی با گیت‌هاب: رمزنگاری، API گیت‌هاب، ارسال و دریافت."""
import base64
import hashlib
import hmac
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QEventLoop, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import QProgressDialog

from config import (
    DB_PATH, DEFAULT_FILES_DIR, SYNC_BACKUP_DIR, SYNC_CHECK_TEXT, SYNC_CONFIG_PATH,
    SYNC_MAX_FILE, SYNC_STAGING_DIR, SYNC_VERSION_RE,
)


class SyncError(Exception):
    pass


class ConflictError(SyncError):
    def __init__(self, remote_n, local_n):
        super().__init__(f"روی گیت‌هاب نسخه جدیدتری (نسخه {remote_n}) وجود دارد.")
        self.remote_n, self.local_n = remote_n, local_n


def err_text(e) -> str:
    return str(e) if isinstance(e, SyncError) else f"خطای غیرمنتظره: {type(e).__name__}: {e}"


class SyncConfig:
    DEFAULTS = {
        "repo": "", "token": "", "keep": 10, "auto": True, "delay": 30,
        "key": "", "last_version": 0, "current_version": 0, "last_sig": "", "last_time": "",
    }

    def __init__(self, path: Path = SYNC_CONFIG_PATH):
        self.path = path
        self.data = dict(self.DEFAULTS)
        try:
            self.data.update(json.loads(path.read_text("utf-8")))
        except (OSError, ValueError):
            pass

    def __getitem__(self, k):
        return self.data[k]

    def __setitem__(self, k, v):
        self.data[k] = v

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), "utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)

    @property
    def configured(self) -> bool:
        return bool(self.data["repo"] and self.data["token"] and self.data["key"])


# --- رمزنگاری
def _aes():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise SyncError("پکیج cryptography نصب نیست. در ترمینال بزنید: pip install cryptography requests")
    return AESGCM


def derive_key(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 15, r=8, p=1,
                          maxmem=128 * 1024 * 1024, dklen=32)


def encrypt_bytes(key: bytes, data: bytes) -> bytes:
    nonce = os.urandom(12)
    return b"A1" + nonce + _aes()(key).encrypt(nonce, data, None)


def decrypt_bytes(key: bytes, blob: bytes) -> bytes:
    if blob[:2] != b"A1" or len(blob) < 30:
        raise SyncError("فایل رمزشده معتبر نیست.")
    try:
        return _aes()(key).decrypt(blob[2:14], blob[14:], None)
    except SyncError:
        raise
    except Exception:
        raise SyncError("رمزگشایی ناموفق بود (رمز اشتباه است یا فایل خراب شده).")


def content_id(key: bytes, data: bytes) -> str:
    return hmac.new(key, data, hashlib.sha256).hexdigest()


# --- فایل‌های محلی
def scan_files(root: Path):
    out = []
    if not root.is_dir():
        return out
    for dirpath, _dirs, names in os.walk(root):
        for nm in names:
            if nm == ".arvin_write_test":
                continue
            p = Path(dirpath) / nm
            try:
                st = p.stat()
            except OSError:
                continue
            out.append((p.relative_to(root).as_posix(), p, st.st_size, st.st_mtime_ns))
    out.sort(key=lambda x: x[0])
    return out


def oversized(files):
    """از خروجی scan_files: [(مسیر نسبی، حجم)] فایل‌هایی که از حد همگام‌سازی بزرگ‌ترند."""
    return [(rel, size) for rel, _p, size, _mt in files if size > SYNC_MAX_FILE]


def compute_sig(root: Path, files=None) -> str:
    """اثر انگشت سریع از وضعیت دیتابیس و فایل‌ها (فقط برای تشخیص «شاید تغییر کرده»)."""
    h = hashlib.sha1()
    try:
        st = os.stat(DB_PATH)
        h.update(f"db{st.st_size}:{st.st_mtime_ns}".encode())
    except OSError:
        h.update(b"nodb")
    for rel, _p, size, mt in (files if files is not None else scan_files(root)):
        h.update(f"|{rel}:{size}:{mt}".encode("utf-8"))
    return h.hexdigest()


def snapshot_db(conn):
    """(بایت‌های یک کپی سازگار از دیتابیس، هش منطقی محتوا). فقط در ترد اصلی صدا زده شود."""
    fd, tmp = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        dst = sqlite3.connect(tmp)
        try:
            conn.backup(dst)
        finally:
            dst.close()
        data = Path(tmp).read_bytes()
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    h = hashlib.sha256()
    for line in conn.iterdump():
        h.update(line.encode("utf-8"))
        h.update(b"\n")
    return data, h.hexdigest()


def _safe_join(root: Path, rel: str) -> Path:
    parts = rel.split("/")
    if rel.startswith("/") or any(p in ("", "..") for p in parts) or ":" in parts[0]:
        raise SyncError(f"مسیر نامعتبر در بکاپ: {rel}")
    return root.joinpath(*parts)


def parse_repo(text: str):
    t = (text or "").strip()
    t = re.sub(r"^git@github\.com:", "", t)
    t = re.sub(r"^(https?://)?(www\.)?github\.com/", "", t)
    t = t.rstrip("/")
    if t.endswith(".git"):
        t = t[:-4]
    m = re.fullmatch(r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", t)
    if not m:
        raise SyncError("آدرس مخزن درست نیست. نمونه: username/repo")
    return m.group(1), m.group(2)


# --- ارتباط با گیت‌هاب (REST API؛ نیازی به نصب git نیست)
class GitHub:
    API = "https://api.github.com"

    def __init__(self, repo: str, token: str):
        try:
            import requests
        except ImportError:
            raise SyncError("پکیج requests نصب نیست. در ترمینال بزنید: pip install cryptography requests")
        self.requests = requests
        self.owner, self.name = parse_repo(repo)
        self.s = requests.Session()
        self.s.headers.update({
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "arvin-accounting-sync",
        })
        self.branch = "main"
        self.private = True

    @staticmethod
    def _error(r) -> SyncError:
        try:
            msg = r.json().get("message", "")
        except ValueError:
            msg = ""
        if r.status_code == 401:
            return SyncError("توکن نامعتبر یا منقضی شده است.")
        if r.status_code == 403:
            return SyncError("دسترسی توکن کافی نیست (باید Contents: Read and write داشته باشد) "
                             "یا محدودیت تعداد درخواست گیت‌هاب فعال شده است. " + msg)
        if r.status_code == 404:
            return SyncError("مخزن پیدا نشد یا توکن به آن دسترسی ندارد.")
        return SyncError(f"خطای گیت‌هاب ({r.status_code}): {msg}")

    def _call(self, method, path, ok=(200, 201), **kw):
        url = f"{self.API}/repos/{self.owner}/{self.name}{path}"
        last = None
        for attempt in range(3):
            try:
                r = self.s.request(method, url, timeout=(15, 180), **kw)
            except self.requests.RequestException:
                last = SyncError("ارتباط با گیت‌هاب برقرار نشد. اینترنت را بررسی کنید.")
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code >= 500:
                last = SyncError(f"خطای سرور گیت‌هاب ({r.status_code}).")
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code in ok:
                return r
            raise self._error(r)
        raise last

    def info(self):
        return self._call("GET", "").json()

    def head(self):
        r = self._call("GET", f"/git/ref/heads/{self.branch}", ok=(200, 404, 409))
        return r.json()["object"]["sha"] if r.status_code == 200 else None

    def tree_of(self, commit_sha):
        c = self._call("GET", f"/git/commits/{commit_sha}").json()
        tree_sha = c["tree"]["sha"]
        t = self._call("GET", f"/git/trees/{tree_sha}?recursive=1").json()
        if t.get("truncated"):
            raise SyncError("تعداد فایل‌های مخزن بیش از حد زیاد شده است.")
        return tree_sha, {e["path"]: e["sha"] for e in t["tree"] if e["type"] == "blob"}

    def put_blob(self, data: bytes) -> str:
        r = self._call("POST", "/git/blobs",
                       json={"content": base64.b64encode(data).decode(), "encoding": "base64"})
        return r.json()["sha"]

    def get_blob(self, sha: str) -> bytes:
        return self._call("GET", f"/git/blobs/{sha}",
                          headers={"Accept": "application/vnd.github.raw+json"}).content

    def create_first_file(self, path: str, data: bytes):
        self._call("PUT", f"/contents/{path}",
                   json={"message": "init", "content": base64.b64encode(data).decode()})

    def commit(self, parent, base_tree, entries, message):
        t = self._call("POST", "/git/trees", json={"base_tree": base_tree, "tree": entries}).json()
        c = self._call("POST", "/git/commits",
                       json={"message": message, "tree": t["sha"], "parents": [parent]}).json()
        r = self._call("PATCH", f"/git/refs/heads/{self.branch}", json={"sha": c["sha"]}, ok=(200, 422))
        if r.status_code == 422:
            raise SyncError("همزمان نسخه دیگری روی مخزن ثبت شد؛ چند لحظه بعد دوباره تلاش کنید.")


def _blob_entry(path, sha):
    return {"path": path, "mode": "100644", "type": "blob", "sha": sha}


# --- موتور همگام‌سازی (در ترد پس‌زمینه اجرا می‌شود؛ به ویجت یا دیتابیس دست نمی‌زند)
class SyncEngine:
    def __init__(self, cfg: SyncConfig):
        self.cfg = cfg
        self._manifests = {}
        self._hash_cache = {}

    def _gh(self) -> GitHub:
        gh = GitHub(self.cfg["repo"], self.cfg["token"])
        info = gh.info()
        perms = info.get("permissions") or {}
        if perms and not perms.get("push"):
            raise SyncError("توکن اجازه نوشتن روی این مخزن را ندارد.")
        gh.branch = info.get("default_branch") or "main"
        gh.private = bool(info.get("private", True))
        return gh

    def _key(self) -> bytes:
        if not self.cfg["key"]:
            raise SyncError("رمز رمزنگاری هنوز تنظیم نشده است (تنظیمات ← گیت‌هاب).")
        return base64.b64decode(self.cfg["key"])

    def connect(self, password=None, allow_init=True) -> dict:
        """اتصال را تست می‌کند و رمز را با مخزن تطبیق می‌دهد (یا برای مخزن خالی راه‌اندازی می‌کند)."""
        gh = self._gh()
        head = gh.head()
        meta = None
        if head:
            _t, files = gh.tree_of(head)
            if "meta.json" in files:
                try:
                    meta = json.loads(gh.get_blob(files["meta.json"]))
                except ValueError:
                    raise SyncError("فایل meta.json مخزن خراب است.")
        if meta:
            salt = base64.b64decode(meta["salt"])
            if password:
                key = derive_key(password, salt)
            else:
                key = self._key()
            try:
                ok = decrypt_bytes(key, base64.b64decode(meta["check"])) == SYNC_CHECK_TEXT
            except SyncError:
                ok = False
            if not ok:
                raise SyncError("این رمز با رمزی که این مخزن با آن ساخته شده یکی نیست. "
                                "(برای انتخاب رمز جدید باید از یک مخزن خالی استفاده کنید.)")
            created = False
        else:
            if not allow_init:
                raise SyncError("در این مخزن بکاپی پیدا نشد.")
            if not password:
                raise SyncError("برای راه‌اندازی مخزن، رمز رمزنگاری را وارد کنید.")
            salt = os.urandom(16)
            key = derive_key(password, salt)
            meta = {"v": 1, "salt": base64.b64encode(salt).decode(),
                    "check": base64.b64encode(encrypt_bytes(key, SYNC_CHECK_TEXT)).decode()}
            data = json.dumps(meta).encode()
            if head is None:
                gh.create_first_file("meta.json", data)
            else:
                tree, _f = gh.tree_of(head)
                gh.commit(head, tree, [_blob_entry("meta.json", gh.put_blob(data))], "init")
            created = True
        self.cfg["key"] = base64.b64encode(key).decode()
        self.cfg.save()
        return {"private": gh.private, "created": created}

    # --- خواندن وضعیت مخزن
    def remote_state(self, gh):
        head = gh.head()
        if not head:
            raise SyncError("مخزن هنوز راه‌اندازی نشده؛ در تنظیمات ← گیت‌هاب «ذخیره و تست اتصال» را بزنید.")
        base_tree, files = gh.tree_of(head)
        versions = []
        for path, sha in files.items():
            m = SYNC_VERSION_RE.match(path)
            if m:
                versions.append({
                    "n": int(m.group(1)), "size": int(m.group(3)), "path": path, "sha": sha,
                    "time": datetime.strptime(m.group(2), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc),
                })
        versions.sort(key=lambda v: v["n"])
        return head, base_tree, files, versions

    def _manifest(self, gh, v, key):
        if v["sha"] not in self._manifests:
            self._manifests[v["sha"]] = json.loads(decrypt_bytes(key, gh.get_blob(v["sha"])))
        return self._manifests[v["sha"]]

    def list_versions(self):
        self._key()
        gh = self._gh()
        return self.remote_state(gh)[3]

    # --- ارسال
    def sync(self, db_bytes, db_dump, root: Path, progress, overwrite=False) -> dict:
        key = self._key()
        gh = self._gh()
        head, base_tree, files, versions = self.remote_state(gh)
        latest = versions[-1] if versions else None
        if latest and latest["n"] > self.cfg["last_version"] and not overwrite:
            raise ConflictError(latest["n"], self.cfg["last_version"])

        progress("در حال بررسی فایل‌ها…")
        entries, skipped, skipped_info = [], [], []
        for rel, p, size, mt in scan_files(root):
            if size > SYNC_MAX_FILE:
                skipped.append(rel)
                skipped_info.append((rel, size))
                continue
            ck = (rel, size, mt)
            h = self._hash_cache.get(ck)
            if h is None:
                try:
                    h = content_id(key, p.read_bytes())
                except OSError:
                    continue
                self._hash_cache[ck] = h
            entries.append({"p": rel, "h": h, "s": size, "_ck": ck})

        if latest:
            m = self._manifest(gh, latest, key)
            same_files = {(e["p"], e["h"]) for e in m["files"]} == {(e["p"], e["h"]) for e in entries}
            if m.get("dbd") == db_dump and same_files:
                return {"changed": False, "n": latest["n"], "versions": versions,
                        "skipped": skipped, "skipped_info": skipped_info}

        # آپلود بلاب‌های جدید (فایل‌های تغییرنکرده دوباره آپلود نمی‌شوند)
        have = set(files)
        queued = set()
        tree_entries = []
        todo = []
        for e in entries:
            path = f"blobs/{e['h']}.enc"
            if path not in have and path not in queued:
                queued.add(path)
                todo.append(e)
        db_h = content_id(key, db_bytes)
        db_path = f"blobs/{db_h}.enc"
        total = len(todo) + 1
        for i, e in enumerate(todo, 1):
            progress(f"در حال ارسال فایل‌ها ({i} از {total})…")
            data = (root / e["p"]).read_bytes()
            h2 = content_id(key, data)
            if h2 != e["h"]:  # فایل حین همگام‌سازی عوض شد
                e["h"] = h2
                e["s"] = len(data)
            path = f"blobs/{e['h']}.enc"
            tree_entries.append(_blob_entry(path, gh.put_blob(encrypt_bytes(key, data))))
        if db_path not in have:
            progress("در حال ارسال دیتابیس…")
            tree_entries.append(_blob_entry(db_path, gh.put_blob(encrypt_bytes(key, db_bytes))))
        for e in entries:
            e.pop("_ck", None)

        n = (latest["n"] if latest else 0) + 1
        now = datetime.now(timezone.utc)
        manifest = {"v": 1, "time": now.isoformat(), "dbd": db_dump, "db": db_h,
                    "files": entries, "skipped": skipped}
        total_size = len(db_bytes) + sum(e["s"] for e in entries)
        vpath = f"versions/{n:06d}_{now:%Y%m%dT%H%M%SZ}_{total_size}.enc"
        msha = gh.put_blob(encrypt_bytes(key, json.dumps(manifest, ensure_ascii=False).encode("utf-8")))
        tree_entries.append(_blob_entry(vpath, msha))
        new_v = {"n": n, "size": total_size, "path": vpath, "sha": msha, "time": now}
        self._manifests[msha] = manifest
        all_versions = versions + [new_v]

        # حذف نسخه‌های قدیمی‌تر از تعداد مجاز + فایل‌هایی که دیگر هیچ نسخه‌ای لازمشان ندارد
        keep = max(1, int(self.cfg["keep"]))
        if len(all_versions) > keep:
            kept, dropped = all_versions[-keep:], all_versions[:-keep]
            try:
                refs = set()
                for v in kept:
                    mm = self._manifest(gh, v, key)
                    refs.add(mm["db"])
                    refs.update(e["h"] for e in mm["files"])
                dels = [_blob_entry(v["path"], None) for v in dropped]
                dels += [_blob_entry(p, None) for p in files
                         if p.startswith("blobs/") and p[6:-4] not in refs]
                tree_entries.extend(dels)
                all_versions = kept
            except SyncError:
                pass  # اگر مانیفستی خوانده نشد، چیزی پاک نمی‌شود
        progress("در حال ثبت نسخه جدید…")
        gh.commit(head, base_tree, tree_entries, f"sync {n}")
        return {"changed": True, "n": n, "versions": all_versions,
                "skipped": skipped, "skipped_info": skipped_info}

    # --- دریافت
    def _local_hash(self, key, rel, p: Path):
        try:
            st = p.stat()
            ck = (rel, st.st_size, st.st_mtime_ns)
            h = self._hash_cache.get(ck)
            if h is None:
                h = content_id(key, p.read_bytes())
                self._hash_cache[ck] = h
            return h
        except OSError:
            return None

    def fetch(self, n, root: Path, progress) -> dict:
        """نسخه n (یا آخرین نسخه) را دانلود، رمزگشایی و در پوشه موقت آماده می‌کند."""
        key = self._key()
        gh = self._gh()
        head, _bt, files, versions = self.remote_state(gh)
        if not versions:
            raise SyncError("هنوز هیچ نسخه‌ای روی مخزن نیست.")
        v = versions[-1] if n is None else next((x for x in versions if x["n"] == n), None)
        if v is None:
            raise SyncError(f"نسخه {n} دیگر روی مخزن وجود ندارد.")
        m = self._manifest(gh, v, key)
        shutil.rmtree(SYNC_STAGING_DIR, ignore_errors=True)
        (SYNC_STAGING_DIR / "files").mkdir(parents=True)

        progress("در حال دریافت دیتابیس…")
        sha = files.get(f"blobs/{m['db']}.enc")
        if not sha:
            raise SyncError("فایل دیتابیس این نسخه روی مخزن نیست.")
        data = decrypt_bytes(key, gh.get_blob(sha))
        if content_id(key, data) != m["db"]:
            raise SyncError("دیتابیس دریافت‌شده خراب است.")
        (SYNC_STAGING_DIR / "db.sqlite").write_bytes(data)

        todo = []
        for e in m["files"]:
            _safe_join(root, e["p"])  # فقط اعتبارسنجی مسیر
            local = root / e["p"]
            if local.is_file() and local.stat().st_size == e["s"] and self._local_hash(key, e["p"], local) == e["h"]:
                continue  # همین فایل از قبل روی این سیستم هست
            todo.append(e)
        for i, e in enumerate(todo, 1):
            progress(f"در حال دریافت فایل‌ها ({i} از {len(todo)})…")
            sha = files.get(f"blobs/{e['h']}.enc")
            if not sha:
                raise SyncError(f"فایل «{e['p']}» روی مخزن پیدا نشد.")
            data = decrypt_bytes(key, gh.get_blob(sha))
            if content_id(key, data) != e["h"]:
                raise SyncError(f"فایل «{e['p']}» خراب است.")
            dest = _safe_join(SYNC_STAGING_DIR / "files", e["p"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        return {"staging": str(SYNC_STAGING_DIR), "manifest": m, "n": v["n"], "head": versions[-1]["n"]}


def apply_restore(info: dict, db=None) -> Path:
    """دیتای دریافت‌شده را جایگزین دیتای محلی می‌کند. از دیتای قبلی کپی ایمنی می‌ماند.
    پوشه ذخیره فایل‌های همین سیستم (storage_root) دست‌نخورده می‌ماند. مسیر پوشه ذخیره را برمی‌گرداند."""
    staging = Path(info["staging"])
    m = info["manifest"]
    safety = SYNC_BACKUP_DIR / time.strftime("%Y%m%d-%H%M%S")
    local_root_setting = ""
    if db is not None:
        try:
            local_root_setting = db.get_setting("storage_root", "") or ""
        except sqlite3.Error:
            pass
        db.conn.close()
    safety.mkdir(parents=True, exist_ok=True)
    if Path(DB_PATH).exists():
        shutil.copy2(DB_PATH, safety / "arvin_accounting.db")
    for suffix in ("-journal", "-wal", "-shm"):
        try:
            os.remove(DB_PATH + suffix)
        except OSError:
            pass
    shutil.copy2(staging / "db.sqlite", DB_PATH)
    con = sqlite3.connect(DB_PATH)
    try:
        if local_root_setting:
            con.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('storage_root',?)", (local_root_setting,))
        else:
            con.execute("DELETE FROM settings WHERE key='storage_root'")
        con.commit()
    except sqlite3.Error:
        pass
    finally:
        con.close()

    root = Path(local_root_setting) if local_root_setting else DEFAULT_FILES_DIR
    root.mkdir(parents=True, exist_ok=True)
    wanted = {e["p"] for e in m["files"]}
    protected = set(m.get("skipped", []))

    def move_aside(src: Path, rel: str):
        dest = safety / "files" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest.unlink()
        shutil.move(str(src), str(dest))

    for rel, p, _s, _t in scan_files(root):
        if rel not in wanted and rel not in protected:
            move_aside(p, rel)
    for e in m["files"]:
        src = staging / "files" / e["p"]
        if not src.exists():
            continue  # همین فایل از قبل سر جایش بود
        dest = _safe_join(root, e["p"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            move_aside(dest, e["p"])
        shutil.move(str(src), str(dest))
    for dirpath, _d, _n in os.walk(root, topdown=False):
        if Path(dirpath) != root:
            try:
                os.rmdir(dirpath)  # فقط پوشه‌های خالی حذف می‌شوند
            except OSError:
                pass
    shutil.rmtree(staging, ignore_errors=True)
    old = sorted(p for p in SYNC_BACKUP_DIR.iterdir() if p.is_dir())
    for p in old[:-5]:
        shutil.rmtree(p, ignore_errors=True)
    return root


# --- اجرای کارها در پس‌زمینه
class Job(QThread):
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(object)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            res = self.fn(self.progress.emit)
        except Exception as e:  # noqa: BLE001
            self.failed.emit(e)
            return
        self.done.emit(res)


_ORPHAN_JOBS = []


def run_blocking(parent, fn, text="لطفاً صبر کنید…", timeout_ms=None, title="همگام‌سازی"):
    """کار را در پس‌زمینه اجرا می‌کند و با پنجره «صبر کنید» منتظر می‌ماند. (موفق؟، نتیجه یا خطا)"""
    dlg = QProgressDialog(text, None, 0, 0, parent)
    dlg.setWindowTitle(title)
    dlg.setWindowModality(Qt.WindowModal)
    dlg.setMinimumDuration(0)
    dlg.setCancelButton(None)
    dlg.show()
    loop = QEventLoop()
    box = {}
    job = Job(fn)
    job.progress.connect(dlg.setLabelText)
    job.done.connect(lambda r: (box.update(ok=True, val=r), loop.quit()))
    job.failed.connect(lambda e: (box.update(ok=False, val=e), loop.quit()))
    if timeout_ms:
        QTimer.singleShot(timeout_ms, loop.quit)
    job.start()
    loop.exec()
    dlg.close()
    if not box:
        _ORPHAN_JOBS.append(job)
        return False, SyncError("زمان همگام‌سازی تمام شد.")
    job.wait(3000)
    return box["ok"], box["val"]
