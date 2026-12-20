"""دکمه و پنجره ذخیره خروجی (Excel / PDF)."""
import traceback
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox, QPushButton

from exports import ExportError, write_pdf, write_xlsx
from utils import ask_buttons, open_path, safe_name, today_str

_FORMATS = {
    "xlsx": ("Excel", ".xlsx", "فایل Excel (*.xlsx)", write_xlsx),
    "pdf": ("PDF", ".pdf", "فایل PDF (*.pdf)", write_pdf),
}
_last_dir = {"path": ""}


def run_export(parent, build, base_name: str, fmt: str) -> bool:
    """build() یک Report برمی‌گرداند. پنجره ذخیره را نشان می‌دهد و فایل را می‌نویسد."""
    label, ext, flt, writer = _FORMATS[fmt]
    stamp = today_str().replace("/", "-")
    default = str(Path(_last_dir["path"] or Path.home()) / (safe_name(f"{base_name} {stamp}", 120) + ext))
    path, _ = QFileDialog.getSaveFileName(parent, f"ذخیره خروجی {label}", default, flt)
    if not path:
        return False
    if not path.lower().endswith(ext):
        path += ext
    _last_dir["path"] = str(Path(path).parent)
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        writer(build(), path)
        err = None
    except ExportError as e:
        err = str(e)
    except OSError as e:
        err = f"ذخیره فایل ممکن نشد:\n{e}"
    except Exception as e:  # noqa: BLE001
        err = f"خطای غیرمنتظره در ساخت خروجی: {type(e).__name__}: {e}"
        traceback.print_exc()
    finally:
        QApplication.restoreOverrideCursor()
    if err:
        QMessageBox.critical(parent, "خطا در خروجی", err)
        return False
    if ask_buttons(parent, "خروجی", f"فایل ذخیره شد:\n{path}", ["باز کردن فایل", "بستن"], 1) == 0:
        open_path(Path(path))
    return True


class ExportButton(QPushButton):
    """دکمه «خروجی» با منوی Excel/PDF (اگر فقط یک قالب باشد، مستقیم همان را می‌سازد)."""

    def __init__(self, build, name_fn, formats=("xlsx", "pdf"), text="خروجی", guard=None, parent=None):
        """guard: تابع اختیاری که قبل از خروجی صدا زده می‌شود؛ اگر False برگرداند خروجی انجام نمی‌شود."""
        super().__init__(text, parent)
        self._build, self._name_fn, self._formats, self._guard = build, name_fn, tuple(formats), guard
        if len(self._formats) == 1:
            self.clicked.connect(lambda: self.export(self._formats[0]))
        else:
            menu = QMenu(self)
            for f in self._formats:
                menu.addAction(f"خروجی {_FORMATS[f][0]}").triggered.connect(lambda _=False, f=f: self.export(f))
            self.setMenu(menu)

    def export(self, fmt):
        if self._guard is not None and not self._guard():
            return
        run_export(self.window(), self._build, self._name_fn(), fmt)
