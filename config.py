"""ثابت‌ها، مسیرها و رنگ‌های برنامه."""
import re
from pathlib import Path


# ------------------------------------------------------------------ تنظیمات ثابت
COMPANY_NAME = "تجربه تجارت آروین"


DEFAULT_ACCOUNTS = ["بانک مهر (حساب اصلی)", "تن‌خواه"]


DEFAULT_STATUSES = ["در حال انجام", "تحویل شده", "تسویه شده"]  # فقط برای بار اول؛ بعداً از تنظیمات


APP_DIR = Path(__file__).resolve().parent


DB_PATH = str(APP_DIR / "arvin_accounting.db")


DEFAULT_FILES_DIR = APP_DIR / "Arvin Files"


IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}


SUMMARY_NAME = "خلاصه سفارش.txt"


ORDER_FILES_DIR = "فایل‌های سفارش"      # تنها پوشه فایل‌ها داخل هر سفارش (فایل‌های سفارش + آیتم‌ها)


OLD_ORDER_FILES_DIR = "فایل سفارش"          # ساختار قبلی (برای انتقال خودکار)


PURCHASES_DIR = "آیتم‌ها"


ITEM_DIR_PREFIX = "آیتم"


OLD_PURCHASES_DIR = "خریدها"      # نام قدیمی پوشه‌ها (برای انتقال خودکار)


OLD_ITEM_DIR_PREFIX = "خرید"


KIND_OUT, KIND_IN = "out", "in"


KIND_LABELS = {KIND_OUT: "پرداخت از حساب", KIND_IN: "واریز به حساب"}


# ------------------------------------------------------------------ تم (هماهنگ با لوگو)
NAVY = "#1E2B3C"        # سرمه‌ای لوگو


GOLD = "#B29166"        # طلایی لوگو


GOLD_DARK = "#8F7248"


GOLD_SOFT = "#EBE0CC"


GRAY = "#545356"        # خاکستری چرخ‌دنده


BG = "#F2F2F3"          # زمینه روشن (هم‌رنگ زمینه لوگو)


LINE = "#D3D5D9"


LOGO_PATH = APP_DIR / "logo.png"


PAGE_LOGO_H = 128   # اندازه لوگو در بالای صفحه‌ها (به‌جز صفحه اصلی)


# ------------------------------------------------------------------ تنظیمات
# ------------------------------------------------------------------ همگام‌سازی با گیت‌هاب
SYNC_CONFIG_PATH = APP_DIR / "sync_config.json"   # توکن و کلید اینجاست (داخل دیتابیس/بکاپ نیست)


SYNC_BACKUP_DIR = APP_DIR / "sync_backups"        # نسخه ایمنی دیتای محلی قبل از هر بازگردانی


SYNC_STAGING_DIR = APP_DIR / ".sync_staging"


SYNC_MAX_FILE = 50 * 1024 * 1024                  # فایل‌های بزرگ‌تر از این آپلود نمی‌شوند


SYNC_VERSION_RE = re.compile(r"^versions/(\d{6})_(\d{8}T\d{6}Z)_(\d+)\.enc$")


SYNC_CHECK_TEXT = b"arvin-sync-check"


SYNC_GREEN, SYNC_ORANGE, SYNC_RED = "#2E7D32", "#B26A00", "#B3261E"


STATUS_COLORS = {"ok": SYNC_GREEN, "warn": SYNC_ORANGE, "error": SYNC_RED, "busy": NAVY,
                 "pending": GRAY, "idle": GRAY}


# ------------------------------------------------------------------ بروزرسانی و درباره برنامه
UPDATE_CONFIG_PATH = APP_DIR / "update_config.json"   # آدرس مخزن بروزرسانی (فقط روی همین سیستم)


UPDATE_BACKUP_DIR = APP_DIR / "update_backups"        # نسخه قبلی فایل‌های برنامه، قبل از هر بروزرسانی


UPDATE_KEEP_BACKUPS = 5


DEVELOPER_NAME = "#UnKnOwN"


DEVELOPER_URL = "https://t.me/Em_pty"
