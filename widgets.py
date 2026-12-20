"""ویجت‌های مشترک: ورودی مبلغ و تاریخ، پیوست فایل، کارت آمار."""
import calendar
import os
import re
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFileDialog, QFrame, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QListView, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QScrollArea,
    QStyle, QTableWidgetItem, QVBoxLayout, QWidget,
)

from config import GOLD, IMG_EXT, LINE, SYNC_MAX_FILE
from unsynced import max_size_text
from utils import (
    _FA_DIGITS, fmt, fmt_plain, from_display, human_size, open_path, parse_money, today_str,
)

try:
    import jdatetime
except ImportError:  # شمسی نصب نیست، میلادی استفاده می‌شود
    jdatetime = None


class MoneyEdit(QLineEdit):
    """فیلد مبلغ با جداکننده هزارگان خودکار."""

    def __init__(self, value: int = 0, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LeftToRight)
        self.setAlignment(Qt.AlignRight)
        self.setPlaceholderText("0")
        self.textEdited.connect(self._reformat)
        if value:
            self.setText(fmt(value))

    def _reformat(self, text: str):
        n = parse_money(text)
        self.setText(fmt_plain(n) if n else "")

    def value(self) -> int:
        return from_display(parse_money(self.text()))


# ------------------------------------------------------------------ انتخاب تاریخ
_JALALI_MONTHS = [
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
]


_GREG_MONTHS = [
    "ژانویه", "فوریه", "مارس", "آوریل", "مه", "ژوئن",
    "ژوئیه", "اوت", "سپتامبر", "اکتبر", "نوامبر", "دسامبر",
]


def month_names():
    return _JALALI_MONTHS if jdatetime else _GREG_MONTHS


_DATE_RE = re.compile(r"(\d+)\D+(\d+)\D+(\d+)")


def days_in_month(y: int, m: int) -> int:
    """تعداد روزهای ماه (شمسی اگر jdatetime نصب باشد، وگرنه میلادی)."""
    if jdatetime:
        if m <= 6:
            return 31
        if m <= 11:
            return 30
        try:
            jdatetime.date(y, 12, 30)  # فقط در سال کبیسه وجود دارد
            return 30
        except ValueError:
            return 29
    return calendar.monthrange(y, m)[1]


class DateEdit(QWidget):
    """انتخاب تاریخ با سه منوی کشویی قابل تایپ: سال | ماه | روز (از چپ به راست).

    مثل QLineEdit: text() رشته YYYY/MM/DD می‌دهد، setText() می‌گیرد
    و سیگنال textChanged دارد.
    """

    textChanged = Signal(str)

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LeftToRight)
        self._months = _JALALI_MONTHS if jdatetime else _GREG_MONTHS
        self._today = self._parse(today_str())
        self._y, self._m, self._d = self._today

        self.cb_year = self._make_combo(86)
        self.cb_month = self._make_combo(128)
        self.cb_day = self._make_combo(66)
        self.cb_month.addItems([f"{i + 1} - {n}" for i, n in enumerate(self._months)])

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(self.cb_year)
        lay.addWidget(self.cb_month)
        lay.addWidget(self.cb_day)
        lay.addStretch()

        self._year_lo = self._year_hi = 0
        self._apply(*(self._parse(text) if text else self._today), emit=False)

        for cb in (self.cb_year, self.cb_month, self.cb_day):
            cb.activated.connect(self._read_widgets)          # انتخاب از لیست
            cb.lineEdit().editingFinished.connect(self._read_widgets)  # تایپ + Enter/خروج

    # --- ساخت ویجت‌ها
    @staticmethod
    def _make_combo(width: int) -> QComboBox:
        cb = QComboBox()
        cb.setEditable(True)
        cb.setInsertPolicy(QComboBox.NoInsert)
        cb.setLayoutDirection(Qt.LeftToRight)
        cb.lineEdit().setAlignment(Qt.AlignCenter)
        cb.setFixedWidth(width)
        cb.setMaxVisibleItems(15)
        return cb

    # --- تبدیل
    def _parse(self, text: str):
        mt = _DATE_RE.search((text or "").translate(_FA_DIGITS))
        if not mt:
            return getattr(self, "_today", None) or self._parse(today_str())
        return int(mt.group(1)), int(mt.group(2)), int(mt.group(3))

    def _num(self, text: str):
        mt = re.match(r"\s*(\d+)", (text or "").translate(_FA_DIGITS))
        return int(mt.group(1)) if mt else None

    def _fix_year(self, y: int) -> int:
        if y < 100:  # تایپ دو رقمی: ۰۵ → ۱۴۰۵
            y += 1400 if jdatetime else 2000
        return y

    # --- اعمال تاریخ روی ویجت‌ها
    def _apply(self, y: int, m: int, d: int, emit: bool = True):
        old = (self._y, self._m, self._d)
        y = min(max(self._fix_year(y), 1000), 9000)
        m = min(max(m, 1), 12)
        maxd = days_in_month(y, m)
        d = min(max(d, 1), maxd)
        self._y, self._m, self._d = y, m, d

        widgets = (self.cb_year, self.cb_month, self.cb_day)
        for w in widgets:
            w.blockSignals(True)

        # سال‌ها: ۵ سال قبل تا ۲ سال بعد از امروز؛ سال خارج از بازه هم اضافه می‌شود
        lo = min(self._today[0] - 5, y)
        hi = max(self._today[0] + 2, y)
        if (lo, hi) != (self._year_lo, self._year_hi):
            self._year_lo, self._year_hi = lo, hi
            self.cb_year.clear()
            self.cb_year.addItems([str(i) for i in range(lo, hi + 1)])
        self.cb_year.setCurrentIndex(y - lo)
        self.cb_year.setEditText(str(y))

        self.cb_month.setCurrentIndex(m - 1)
        self.cb_month.setEditText(self.cb_month.itemText(m - 1))

        if self.cb_day.count() != maxd:
            self.cb_day.clear()
            self.cb_day.addItems([str(i) for i in range(1, maxd + 1)])
        self.cb_day.setCurrentIndex(d - 1)
        self.cb_day.setEditText(str(d))

        for w in widgets:
            w.blockSignals(False)
        if emit and (y, m, d) != old:
            self.textChanged.emit(self._fmt())

    def _read_widgets(self, *_):
        """مقدار فعلی کشویی‌ها (حتی تایپ‌شده) را بخوان و اصلاح کن."""
        y = self._num(self.cb_year.currentText())
        mtxt = self.cb_month.currentText()
        m = self._num(mtxt)
        if m is None:
            m = next((i + 1 for i, n in enumerate(self._months) if n in mtxt), None)
        d = self._num(self.cb_day.currentText())
        self._apply(
            y if y is not None else self._y,
            m if m is not None else self._m,
            d if d is not None else self._d,
        )

    def _fmt(self) -> str:
        return f"{self._y:04d}/{self._m:02d}/{self._d:02d}"

    # --- API شبیه QLineEdit
    def text(self) -> str:
        self._read_widgets()
        return self._fmt()

    def setText(self, text: str):
        self._apply(*self._parse(text))

    def ymd(self):
        """(سال, ماه, روز) فعلی، با درنظرگرفتن مقدار تایپ‌شده."""
        self._read_widgets()
        return self._y, self._m, self._d

    def set_visible_parts(self, month: bool = True, day: bool = True):
        """برای حالت‌هایی که فقط سال (یا سال و ماه) لازم است."""
        self.cb_month.setVisible(month)
        self.cb_day.setVisible(day)


# ------------------------------------------------------------------ ویجت پیوست فایل
class DropList(QListWidget):
    filesDropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DropOnly)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        paths = [p for p in paths if os.path.isfile(p)]
        if paths:
            self.filesDropped.emit(paths)
            e.acceptProposedAction()


class AttachmentsWidget(QGroupBox):
    """فایل‌ها تا زمان ذخیره‌شدن فرم فقط در لیست می‌مانند (افزودن/حذف موقت)."""

    changed = Signal()

    def __init__(self, title, parent=None):
        super().__init__(title, parent)
        self.removed = []

        self.list = DropList()
        self.list.setViewMode(QListView.IconMode)
        self.list.setIconSize(QSize(64, 64))
        self.list.setGridSize(QSize(110, 110))
        self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Static)
        self.list.setWordWrap(True)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setMinimumHeight(130)
        self.list.filesDropped.connect(self.add_paths)
        self.list.itemDoubleClicked.connect(self.open_item)

        hint = QLabel("فایل را بکشید و اینجا رها کنید، یا دکمه «افزودن» را بزنید. (دوبار کلیک = باز کردن)")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray;")

        add_btn = QPushButton("افزودن فایل")
        add_btn.setProperty("role", "accent")
        rm_btn = QPushButton("حذف")
        open_btn = QPushButton("باز کردن")
        add_btn.clicked.connect(self.pick_files)
        rm_btn.clicked.connect(self.remove_selected)
        open_btn.clicked.connect(lambda: self.open_item(self.list.currentItem()))
        row = QHBoxLayout()
        row.addWidget(add_btn)
        row.addWidget(rm_btn)
        row.addWidget(open_btn)
        row.addStretch()

        lay = QVBoxLayout(self)
        lay.addLayout(row)
        lay.addWidget(self.list, 1)
        lay.addWidget(hint)

    # --- داده
    def set_existing(self, items):
        """items: [(att_id, filename, Path)]"""
        self.list.clear()
        self.removed = []
        for att_id, name, path in items:
            self._add_item(name, Path(path), ("old", att_id, str(path)), is_new=False)

    def pending(self):
        adds = []
        for i in range(self.list.count()):
            d = self.list.item(i).data(Qt.UserRole)
            if d[0] == "new":
                adds.append(d[2])
        return adds, list(self.removed)

    def has_changes(self) -> bool:
        return bool(self.removed) or bool(self.pending()[0])

    # --- ظاهر
    def _icon(self, path: Path) -> QIcon:
        if path.suffix.lower() in IMG_EXT and path.exists():
            pm = QPixmap(str(path))
            if not pm.isNull():
                return QIcon(pm.scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        return self.style().standardIcon(QStyle.SP_FileIcon)

    def _add_item(self, name, path: Path, data, is_new):
        missing = (not is_new) and not path.exists()
        item = QListWidgetItem(self._icon(path), name + ("\n(فایل پیدا نشد)" if missing else ""))
        item.setData(Qt.UserRole, list(data))
        if is_new:
            item.setForeground(QColor("#b36b00"))
            item.setToolTip("جدید - با ذخیره‌کردن اضافه می‌شود")
        elif missing:
            item.setForeground(QColor("#d11a2a"))
            item.setToolTip(str(path))
        else:
            item.setToolTip(str(path))
        self.list.addItem(item)

    # --- عملیات
    def pick_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "انتخاب فایل‌ها", "", "همه فایل‌ها (*.*)")
        if paths:
            self.add_paths(paths)

    def add_paths(self, paths):
        have = {self.list.item(i).data(Qt.UserRole)[2] for i in range(self.list.count())}
        added = False
        big = []
        for p in paths:
            p = str(p)
            if p in have or not os.path.isfile(p):
                continue
            self._add_item(Path(p).name, Path(p), ("new", 0, p), is_new=True)
            have.add(p)
            added = True
            try:
                size = os.path.getsize(p)
            except OSError:
                size = 0
            if size > SYNC_MAX_FILE:
                big.append((Path(p).name, size))
        if added:
            self.changed.emit()
        if big:
            self._warn_big(big)

    def _warn_big(self, big):
        """فایل بزرگ‌تر از حد همگام‌سازی به سفارش اضافه می‌شود، ولی به گیت‌هاب ارسال نخواهد شد."""
        lines = "\n".join(f"• {name} — {human_size(size)}" for name, size in big)
        title = "این فایل همگام نمی‌شود" if len(big) == 1 else "این فایل‌ها همگام نمی‌شوند"
        QMessageBox.critical(
            self, "فایل بزرگ",
            f"{title}\n\n{lines}\n\n"
            f"حجم از حد مجاز همگام‌سازی ({max_size_text()}) بیشتر است. فایل به سفارش اضافه می‌شود "
            "و روی این سیستم می‌ماند، ولی به گیت‌هاب ارسال نخواهد شد. برای همگام شدن، فایل را کوچک‌تر کنید.",
        )

    def remove_selected(self):
        items = self.list.selectedItems()
        if not items:
            return
        for item in items:
            kind, att_id, _ = item.data(Qt.UserRole)
            if kind == "old":
                self.removed.append(att_id)
            self.list.takeItem(self.list.row(item))
        self.changed.emit()

    def open_item(self, item):
        if item is None:
            return
        _, _, path = item.data(Qt.UserRole)
        if not os.path.exists(path):
            QMessageBox.warning(self, "فایل پیدا نشد", f"این فایل در مسیر زیر نیست:\n{path}")
            return
        open_path(Path(path))


# ------------------------------------------------------------------ کارت آماری (خلاصه مالی)
class StatCard(QFrame):
    """کارت کوچک با عنوان خاکستری، مبلغ درشت و یک خط توضیح اختیاری؛ نوار رنگی بالای کارت قابل تنظیم است."""

    def __init__(self, title: str, big: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("statCard")
        self._big = big
        self._tone = GOLD
        self.t = QLabel(title)
        self.t.setObjectName("statTitle")
        self.v = QLabel("—")
        self.v.setObjectName("statValue")
        self.s = QLabel("")
        self.s.setObjectName("statSub")
        self.s.setVisible(False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(2)
        lay.addWidget(self.t)
        lay.addWidget(self.v)
        lay.addWidget(self.s)
        self._apply()

    def _apply(self):
        self.setStyleSheet(
            f"QFrame#statCard {{ background: white; border: 1px solid {LINE}; "
            f"border-top: 4px solid {self._tone}; border-radius: 10px; }}"
        )

    def set_value(self, text: str, color=None, sub: str = ""):
        css = ("font-size: 18pt;" if self._big else "") + (f"color: {color};" if color else "")
        self.v.setStyleSheet(css)
        self.v.setText(text)
        self.s.setText(sub)
        self.s.setVisible(bool(sub))

    def set_tone(self, color: str):
        self._tone = color
        self._apply()


# ------------------------------------------------------------------ لیست سفارش‌ها (مدیریت)
class SortItem(QTableWidgetItem):
    """آیتم جدول که بر اساس مقدار واقعی (عدد/تاریخ) مرتب می‌شود، نه بر اساس متن."""
    SORT_ROLE = Qt.UserRole + 1

    def __lt__(self, other):
        a, b = self.data(self.SORT_ROLE), other.data(self.SORT_ROLE)
        try:
            return a < b
        except TypeError:
            return super().__lt__(other)


def scroll_wrap(widget) -> QScrollArea:
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    sa.setWidget(widget)
    return sa
