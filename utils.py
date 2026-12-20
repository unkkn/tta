"""ابزارهای کوچک: مبلغ و واحد پول، تاریخ، نام امن فایل، پیام‌ها."""
import re
from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFormLayout, QMessageBox

try:
    import jdatetime
except ImportError:  # شمسی نصب نیست، میلادی استفاده می‌شود
    jdatetime = None


# ------------------------------------------------------------------ ابزارها
def make_form(parent=None) -> QFormLayout:
    """فرم راست‌چین: عنوان فیلدها سمت راست و چسبیده به لبه راست.
    (AlignLeft در حالت راست‌به‌چپ یعنی «ابتدای خط» = راست؛ مقدار پیش‌فرض بعضی سیستم‌ها
    AlignRight است که در راست‌به‌چین چپ می‌افتد، پس صریح تنظیم می‌کنیم.)"""
    form = QFormLayout(parent) if parent is not None else QFormLayout()
    form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    form.setFormAlignment(Qt.AlignLeft | Qt.AlignTop)
    form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
    return form


def fmt_signed(n, plus: bool = False) -> str:
    """مبلغ با علامت؛ نشانه LRM جلوی آن علامت منفی را در متن راست‌به‌چپ سر جایش نگه می‌دارد."""
    n = int(n)
    text = fmt(n)
    if plus and n > 0:
        text = "+" + text
    return "\u200e" + text


def order_no(oid) -> str:
    """شماره سفارش سه‌رقمی: 1 → 001"""
    return f"{int(oid):03d}"


def today_str() -> str:
    if jdatetime:
        return jdatetime.date.today().strftime("%Y/%m/%d")
    return date.today().strftime("%Y/%m/%d")


# مبالغ همیشه به «تومان» ذخیره می‌شوند؛ واحد ریال فقط در نمایش و ورودی اعمال می‌شود.
CURRENCY_LABELS = {"toman": "تومان", "rial": "ریال"}


_CURRENCY = {"unit": "toman"}


def set_currency(unit: str):
    _CURRENCY["unit"] = unit if unit in CURRENCY_LABELS else "toman"


def current_currency() -> str:
    return _CURRENCY["unit"]


def currency_label() -> str:
    return CURRENCY_LABELS[_CURRENCY["unit"]]


def to_display(n) -> int:
    """مبلغ ذخیره‌شده (تومان) → مبلغ قابل نمایش در واحد انتخابی."""
    n = int(n)
    return n * 10 if _CURRENCY["unit"] == "rial" else n


def from_display(n) -> int:
    """مبلغ واردشده در واحد انتخابی → مبلغ ذخیره‌شده (تومان)."""
    n = int(n)
    return (n + 5) // 10 if _CURRENCY["unit"] == "rial" else n


def fmt_plain(n) -> str:
    return f"{int(n):,}"


def fmt(n) -> str:
    """مبلغ ذخیره‌شده را با جداکننده و در واحد انتخابی نشان می‌دهد (بدون نام واحد)."""
    return fmt_plain(to_display(n))


def money(n) -> str:
    """مثل fmt ولی با نام واحد: «1,500,000 تومان»."""
    return f"{fmt(n)} {currency_label()}"


_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def parse_money(text: str) -> int:
    digits = "".join(c for c in text.translate(_FA_DIGITS) if c.isdigit())
    return int(digits) if digits else 0


_YMD_RE = re.compile(r"(\d+)\D+(\d+)\D+(\d+)")


def parse_ymd(text: str):
    """رشته تاریخ → (سال, ماه, روز) یا None اگر معتبر نباشد."""
    mt = _YMD_RE.search((text or "").translate(_FA_DIGITS))
    if not mt:
        return None
    y, m, d = (int(x) for x in mt.groups())
    if not (1 <= m <= 12 and 1 <= d <= 31):
        return None
    if y < 100:
        y += 1400 if jdatetime else 2000
    return y, m, d


_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(s: str, limit: int = 100) -> str:
    """اسم امن برای فولدر/فایل (حذف کاراکترهای ممنوع ویندوز)."""
    s = _BAD_CHARS.sub(" ", s or "")
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit].strip(" .")


def unique_path(folder: Path, name: str) -> Path:
    p = folder / name
    if not p.exists():
        return p
    n = 1
    while True:
        q = folder / f"{p.stem} ({n}){p.suffix}"
        if not q.exists():
            return q
        n += 1


def check_writable(folder: Path):
    """None یعنی مشکلی نیست؛ در غیر این صورت متن خطا."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".arvin_write_test"
        probe.write_text("x")
        probe.unlink()
        return None
    except OSError as e:
        return str(e)


def open_path(path: Path):
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def ask_buttons(parent, title, text, labels, default=0):
    """پیام با دکمه‌های فارسی. اندیس دکمه انتخاب‌شده را برمی‌گرداند (-1 = بسته شد)."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Question)
    box.setWindowTitle(title)
    box.setText(text)
    btns = []
    for i, label in enumerate(labels):
        role = QMessageBox.RejectRole if i == len(labels) - 1 else QMessageBox.AcceptRole
        btns.append(box.addButton(label, role))
    box.setDefaultButton(btns[default])
    box.exec()
    clicked = box.clickedButton()
    for i, b in enumerate(btns):
        if b == clicked:
            return i
    return -1


def confirm(parent, title, text, default_yes=False) -> bool:
    return ask_buttons(parent, title, text, ["بله", "خیر"], 0 if default_yes else 1) == 0


def human_size(n) -> str:
    n = float(n)
    for unit in ("بایت", "کیلوبایت", "مگابایت", "گیگابایت"):
        if n < 1024 or unit == "گیگابایت":
            return f"{int(n)} {unit}" if unit == "بایت" else f"{n:.1f} {unit}"
        n /= 1024


def fmt_dt(dt) -> str:
    """زمان (UTC یا محلی) را به تاریخ و ساعت محلی (شمسی در صورت نصب بودن jdatetime) تبدیل می‌کند."""
    local = dt.astimezone() if dt.tzinfo else dt
    local = local.replace(tzinfo=None)
    if jdatetime is not None:
        try:
            return jdatetime.datetime.fromgregorian(datetime=local).strftime("%Y/%m/%d  %H:%M")
        except Exception:
            pass
    return local.strftime("%Y-%m-%d  %H:%M")
