"""بروزرسانی برنامه از یک مخزن گیت‌هاب (REST API؛ نیازی به نصب git نیست).

مخزن بروزرسانی باید در ریشه‌اش فایل‌های برنامه (accounting_app.py و ...) و فایل version.py را داشته باشد.
برنامه شماره نسخه version.py را در شاخه پیش‌فرض مخزن می‌خواند و اگر از نسخه فعلی بزرگ‌تر بود،
همان نسخه را دانلود و نصب می‌کند. دیتابیس، تنظیمات و فایل‌های کاربر هرگز دست نمی‌خورند.
"""
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

from config import APP_DIR, UPDATE_BACKUP_DIR, UPDATE_CONFIG_PATH, UPDATE_KEEP_BACKUPS
from sync_core import parse_repo, SyncError
from version import APP_VERSION

API = "https://api.github.com"
MAX_ZIP = 200 * 1024 * 1024

# چیزهایی که بروزرسانی هیچ‌وقت نباید بنویسد یا بازنویسی کند (داده و تنظیمات کاربر)
SKIP_DIRS = {".git", ".github", "__pycache__", "arvin files", "sync_backups", ".sync_staging",
             "update_backups", ".idea", ".vscode", "venv", ".venv"}
SKIP_FILES = {"sync_config.json", "update_config.json", "license", "license.txt"}
SKIP_SUFFIXES = (".db", ".db-wal", ".db-shm", ".db-journal", ".sqlite", ".sqlite3",
                 ".pyc", ".pyo", ".tmp", ".md")


class UpdateError(Exception):
    pass


# ------------------------------------------------------------------ تنظیمات
class UpdateConfig:
    DEFAULTS = {"repo": "", "token": ""}

    def __init__(self, path: Path = UPDATE_CONFIG_PATH):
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
            os.chmod(tmp, 0o600)   # ممکن است توکن داشته باشد
        except OSError:
            pass
        os.replace(tmp, self.path)

    @property
    def configured(self) -> bool:
        return bool(self.data["repo"].strip())


# ------------------------------------------------------------------ نسخه
def parse_version(text: str) -> tuple:
    nums = [int(x) for x in re.findall(r"\d+", text or "")]
    return tuple(nums) or (0,)


def is_newer(remote: str, local: str) -> bool:
    a, b = parse_version(remote), parse_version(local)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


# ------------------------------------------------------------------ ارتباط با گیت‌هاب
def _session(token: str):
    try:
        import requests
    except ImportError:
        raise UpdateError("پکیج requests نصب نیست. در ترمینال بزنید: pip install requests")
    s = requests.Session()
    s.headers.update({
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "arvin-accounting-updater",
    })
    if token.strip():
        s.headers["Authorization"] = f"Bearer {token.strip()}"
    return s, requests


def _error(r, has_token: bool) -> UpdateError:
    try:
        msg = r.json().get("message", "")
    except ValueError:
        msg = ""
    if r.status_code == 401:
        return UpdateError("توکن نامعتبر یا منقضی شده است.")
    if r.status_code == 403:
        return UpdateError("دسترسی رد شد یا محدودیت تعداد درخواست گیت‌هاب فعال شده؛ چند دقیقه بعد دوباره "
                           "امتحان کنید. " + msg)
    if r.status_code == 404:
        if has_token:
            return UpdateError("مخزن پیدا نشد یا توکن به آن دسترسی ندارد (توکن باید مجوز Contents: Read-only "
                               "روی همین مخزن را داشته باشد).")
        return UpdateError("مخزن پیدا نشد. اگر مخزن خصوصی (Private) است، توکن را هم در تنظیمات بروزرسانی وارد کنید.")
    return UpdateError(f"خطای گیت‌هاب ({r.status_code}): {msg}")


def _get(s, requests, url, has_token, ok=(200,), **kw):
    last = None
    for attempt in range(3):
        try:
            r = s.get(url, timeout=(10, 30), **kw)
        except requests.RequestException:
            last = UpdateError("ارتباط با گیت‌هاب برقرار نشد. اینترنت (و در صورت نیاز فیلترشکن) را بررسی کنید.")
            time.sleep(1.2 * (attempt + 1))
            continue
        if r.status_code >= 500:
            last = UpdateError(f"خطای سرور گیت‌هاب ({r.status_code}).")
            time.sleep(1.2 * (attempt + 1))
            continue
        if r.status_code in ok:
            return r
        raise _error(r, has_token)
    raise last


def _repo_parts(cfg: UpdateConfig):
    try:
        return parse_repo(cfg["repo"])
    except SyncError as e:
        raise UpdateError(str(e))


def check_update(cfg: UpdateConfig, progress=None) -> dict:
    """آخرین نسخه مخزن را می‌خواند. خروجی: version, sha, branch, note, newer, current"""
    owner, name = _repo_parts(cfg)
    s, rq = _session(cfg["token"])
    tok = bool(cfg["token"].strip())
    base = f"{API}/repos/{owner}/{name}"

    repo = _get(s, rq, base, tok).json()
    branch = repo.get("default_branch") or "main"
    r = _get(s, rq, f"{base}/commits/{branch}", tok, ok=(200, 404, 409))
    if r.status_code != 200:
        raise UpdateError("مخزن خالی است؛ هنوز فایلی در آن قرار داده نشده.")
    commit = r.json()
    sha = commit["sha"]
    note = (commit.get("commit", {}).get("message") or "").strip().splitlines()
    note = note[0] if note else ""

    # نسخه را از همان کامیتی می‌خوانیم که بعداً دانلود می‌شود (تا بین بررسی و دانلود ناسازگاری پیش نیاید)
    r = _get(s, rq, f"{base}/contents/version.py", tok, ok=(200, 404),
             params={"ref": sha}, headers={"Accept": "application/vnd.github.raw+json"})
    if r.status_code == 404:
        raise UpdateError("فایل version.py در ریشه مخزن پیدا نشد. این فایل (با خط APP_VERSION = \"…\") "
                          "باید کنار accounting_app.py در مخزن باشد.")
    m = re.search(r"^\s*APP_VERSION\s*=\s*[\"']([^\"']+)[\"']", r.content.decode("utf-8-sig", "replace"), re.M)
    if not m:
        raise UpdateError("داخل version.py مقدار APP_VERSION پیدا نشد.")
    version = m.group(1).strip()
    return {
        "version": version, "sha": sha, "branch": branch, "note": note,
        "newer": is_newer(version, APP_VERSION), "current": APP_VERSION,
    }


# ------------------------------------------------------------------ نصب
def _download(s, requests, url, dest: Path, tok, progress):
    try:
        r = s.get(url, stream=True, timeout=(15, 60))
    except requests.RequestException:
        raise UpdateError("ارتباط با گیت‌هاب برقرار نشد. اینترنت (و در صورت نیاز فیلترشکن) را بررسی کنید.")
    with r:
        if r.status_code != 200:
            raise _error(r, tok)
        total = int(r.headers.get("Content-Length") or 0)
        got, last = 0, 0.0
        try:
            with open(dest, "wb") as f:
                for chunk in r.iter_content(64 * 1024):
                    f.write(chunk)
                    got += len(chunk)
                    if got > MAX_ZIP:
                        raise UpdateError("حجم فایل دانلودی غیرعادی است؛ دانلود متوقف شد.")
                    now = time.monotonic()
                    if progress and now - last > 0.25:
                        last = now
                        pct = f" ({got * 100 // total}٪)" if total else ""
                        progress(f"در حال دانلود…{pct}  {got / 1048576:.1f} مگابایت")
        except requests.RequestException:
            raise UpdateError("دانلود نیمه‌کاره قطع شد. دوباره امتحان کنید.")


def _extract(zpath: Path, dest: Path) -> Path:
    """زیپ را امن باز می‌کند و پوشه ریشه برنامه (جایی که accounting_app.py است) را برمی‌گرداند."""
    dest.mkdir(parents=True)
    base = dest.resolve()
    try:
        z = zipfile.ZipFile(zpath)
    except zipfile.BadZipFile:
        raise UpdateError("فایل دانلودشده سالم نیست.")
    with z:
        infos = z.infolist()
        if sum(i.file_size for i in infos) > 2 * MAX_ZIP:
            raise UpdateError("حجم فایل‌های مخزن غیرعادی است.")
        for i in infos:
            if i.is_dir():
                continue
            if ((i.external_attr >> 16) & 0o170000) == 0o120000:   # لینک نمادین
                continue
            name = i.filename
            parts = name.split("/")
            if name.startswith("/") or "\\" in name or any(p in ("", "..") for p in parts) or ":" in parts[0]:
                raise UpdateError(f"مسیر نامعتبر داخل فایل دانلودی: {name}")
            target = dest.joinpath(*parts)
            if base not in target.resolve().parents:
                raise UpdateError(f"مسیر نامعتبر داخل فایل دانلودی: {name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(i) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
    tops = [p for p in dest.iterdir()]
    root = tops[0] if len(tops) == 1 and tops[0].is_dir() else dest
    if not (root / "accounting_app.py").is_file():
        raise UpdateError("فایل accounting_app.py در ریشه مخزن نیست؛ فایل‌های برنامه باید مستقیماً "
                          "در ریشه مخزن باشند (نه داخل یک پوشه دیگر).")
    return root


def _skipped(rel: PurePosixPath) -> bool:
    parts = [p.lower() for p in rel.parts]
    if any(p in SKIP_DIRS for p in parts[:-1]):
        return True
    name = parts[-1]
    return name.startswith(".") or name in SKIP_FILES or name.endswith(SKIP_SUFFIXES)


def _same(a: Path, b: Path) -> bool:
    if a.stat().st_size != b.stat().st_size:
        return False
    ha, hb = hashlib.sha256(a.read_bytes()).digest(), hashlib.sha256(b.read_bytes()).digest()
    return ha == hb


def install_update(cfg: UpdateConfig, info: dict, progress=None) -> dict:
    """نسخه info را دانلود و روی فایل‌های برنامه می‌نویسد. اگر خطایی شد همه چیز به حالت قبل برمی‌گردد."""
    say = progress or (lambda _t: None)
    if getattr(sys, "frozen", False):
        raise UpdateError("این برنامه به‌صورت فایل اجرایی (exe) بسته‌بندی شده و بروزرسانی خودکار فقط "
                          "برای اجرای مستقیم از روی فایل‌های پایتون ممکن است.")
    owner, name = _repo_parts(cfg)
    s, rq = _session(cfg["token"])
    tok = bool(cfg["token"].strip())

    tmp = Path(tempfile.mkdtemp(prefix="arvin_update_"))
    try:
        zpath = tmp / "src.zip"
        _download(s, rq, f"{API}/repos/{owner}/{name}/zipball/{info['sha']}", zpath, tok, say)

        say("در حال بررسی فایل‌های دانلودشده…")
        root = _extract(zpath, tmp / "x")
        m = re.search(r"^\s*APP_VERSION\s*=\s*[\"']([^\"']+)[\"']",
                      (root / "version.py").read_text("utf-8-sig", "replace") if (root / "version.py").is_file() else "",
                      re.M)
        if not m or m.group(1).strip() != info["version"]:
            raise UpdateError("نسخه داخل فایل‌های دانلودشده با نسخه اعلام‌شده نمی‌خواند؛ نصب انجام نشد.")

        files = []
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            rel = PurePosixPath(p.relative_to(root).as_posix())
            if _skipped(rel):
                continue
            if rel.suffix == ".py":   # قبل از نصب مطمئن شویم فایل خراب (خطای نوشتاری) نیست
                try:
                    compile(p.read_bytes(), str(rel), "exec")
                except (SyntaxError, ValueError) as e:
                    raise UpdateError(f"فایل {rel} در مخزن خطای نوشتاری دارد و نصب نشد:\n{e}")
            files.append((rel, p))

        # فقط فایل‌هایی که واقعاً فرق دارند؛ version.py آخر نوشته می‌شود تا نصب نیمه‌کاره «نسخه جدید» وانمود نشود
        plan = []
        for rel, src in files:
            dst = APP_DIR.joinpath(*rel.parts)
            if dst.is_dir():
                raise UpdateError(f"به‌جای فایل {rel} در پوشه برنامه یک پوشه وجود دارد.")
            if dst.exists() and _same(src, dst):
                continue
            plan.append((rel, src, dst, dst.exists()))
        plan.sort(key=lambda x: x[0].name == "version.py" and x[0].parent == PurePosixPath("."))
        if not plan:
            return {"changed": 0, "backup": "", "version": info["version"]}

        say("در حال پشتیبان‌گیری از فایل‌های فعلی…")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        bdir = UPDATE_BACKUP_DIR / f"v{APP_VERSION}_{stamp}"
        try:
            for rel, _src, dst, existed in plan:
                if existed:
                    b = bdir.joinpath(*rel.parts)
                    b.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(dst, b)
        except OSError as e:
            raise UpdateError(f"ساخت پشتیبان ممکن نشد و چیزی تغییر نکرد: {e}")

        say("در حال نصب…")
        done = []
        try:
            for rel, src, dst, existed in plan:
                dst.parent.mkdir(parents=True, exist_ok=True)
                part = dst.with_name(dst.name + ".update_tmp")
                shutil.copyfile(src, part)
                os.replace(part, dst)
                done.append((rel, dst, existed))
        except Exception as e:  # noqa: BLE001
            failed_back = []
            for rel, dst, existed in reversed(done):
                try:
                    if existed:
                        shutil.copyfile(bdir.joinpath(*rel.parts), dst)
                    else:
                        dst.unlink()
                except OSError:
                    failed_back.append(str(rel))
            for p in APP_DIR.rglob("*.update_tmp"):
                try:
                    p.unlink()
                except OSError:
                    pass
            extra = (f"\n\nبرگرداندن این فایل‌ها هم نشد، از پوشه {bdir} کپی کنید:\n" + "\n".join(failed_back)
                     if failed_back else "\n\nهمه فایل‌ها به حالت قبل برگردانده شد.")
            raise UpdateError(f"نصب ناموفق بود: {e}{extra}")

        olds = sorted((p for p in UPDATE_BACKUP_DIR.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime)
        for p in olds[:-UPDATE_KEEP_BACKUPS]:
            shutil.rmtree(p, ignore_errors=True)
        return {"changed": len(plan), "backup": str(bdir), "version": info["version"]}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
