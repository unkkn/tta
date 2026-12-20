"""خروجی Excel و PDF.

یک «گزارش» (Report) از چند بخش (Section) ساخته می‌شود و با دو نویسنده به Excel یا PDF تبدیل می‌شود:
  • Excel با openpyxl (برگه راست‌به‌چپ، اعداد واقعی با فرمت هزارگان)
  • PDF با موتور خود Qt (QTextDocument + QPdfWriter) که فارسی و راست‌به‌چپ را درست می‌کشد.

مقدار هر خانه: str = متن، Money = مبلغ، Signed = مبلغ با رنگ سبز/قرمز، int = عدد ساده.
مبلغ‌ها باید از قبل به واحد انتخابی (تومان/ریال) تبدیل شده باشند.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from html import escape
from pathlib import Path

from PySide6.QtCore import QMarginsF, Qt
from PySide6.QtGui import QFont, QPageLayout, QPageSize, QPdfWriter, QTextDocument, QTextOption
from PySide6.QtWidgets import QApplication

from config import COMPANY_NAME, GOLD_DARK, NAVY
from utils import today_str

GREEN, RED = "#0a8f3c", "#d11a2a"


class ExportError(Exception):
    pass


class Money(int):
    """مبلغ (به واحد انتخابی)."""


class Signed(int):
    """مبلغ با علامت؛ مثبت سبز، منفی قرمز."""


@dataclass
class Section:
    heading: str = ""
    columns: list = field(default_factory=list)   # عنوان ستون‌ها؛ خالی = بدون سربرگ (جدول «عنوان: مقدار»)
    rows: list = field(default_factory=list)
    total: list | None = None                     # ردیف جمع (اختیاری)


@dataclass
class Report:
    title: str
    subtitle: list = field(default_factory=list)  # خط‌های زیر عنوان
    sections: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    landscape: bool = False
    sheet_name: str = "گزارش"


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (Money, Signed)):
        return ("\u200e" + f"{int(v):,}")
    if isinstance(v, int):
        return str(int(v))
    return str(v)


# ------------------------------------------------------------------ Excel
def write_xlsx(report: Report, path):
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
    except ImportError as e:
        raise ExportError("برای خروجی Excel باید بسته openpyxl نصب باشد:\npip install openpyxl") from e

    wb = Workbook()
    ws = wb.active
    bad = set('[]:*?/\\')
    ws.title = ("".join(c for c in report.sheet_name if c not in bad) or "گزارش")[:31]
    ws.sheet_view.rightToLeft = True

    navy = NAVY.lstrip("#")
    head_fill = PatternFill("solid", start_color=navy, end_color=navy)
    sec_font = Font(bold=True, size=12, color=GOLD_DARK.lstrip("#"))
    thin = Side(style="thin", color="D3D5D9")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    FMT_MONEY = "#,##0"
    FMT_SIGNED = "[Color10]#,##0;[Red]-#,##0;0"

    widths = {}

    def put(r, c, v, bold=False, border=True):
        cell = ws.cell(row=r, column=c)
        if isinstance(v, Signed):
            cell.value, cell.number_format = int(v), FMT_SIGNED
            cell.alignment = Alignment(horizontal="right")
        elif isinstance(v, Money):
            cell.value, cell.number_format = int(v), FMT_MONEY
            cell.alignment = Alignment(horizontal="right")
        elif isinstance(v, int):
            cell.value, cell.number_format = int(v), "0"
            cell.alignment = Alignment(horizontal="right")
        else:
            cell.value = "" if v is None else str(v)
            cell.alignment = Alignment(horizontal="right", vertical="top", wrap_text=False)
        if bold:
            cell.font = Font(bold=True)
        if border:
            cell.border = box
        n = len(_text(v)) + 2
        widths[c] = max(widths.get(c, 8), min(n, 60))
        return cell

    r = 1
    ws.cell(row=r, column=1, value=report.title).font = Font(bold=True, size=15, color=navy)
    r += 1
    ws.cell(row=r, column=1, value=COMPANY_NAME).font = Font(color=GOLD_DARK.lstrip("#"))
    r += 1
    for line in report.subtitle:
        ws.cell(row=r, column=1, value=line)
        r += 1
    ws.cell(row=r, column=1, value=f"تاریخ گزارش: {today_str()}")
    r += 2

    for sec in report.sections:
        if sec.heading:
            ws.cell(row=r, column=1, value=sec.heading).font = sec_font
            r += 1
        if sec.columns:
            for c, title in enumerate(sec.columns, 1):
                cell = ws.cell(row=r, column=c, value=title)
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = head_fill
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                cell.border = box
                widths[c] = max(widths.get(c, 8), min(len(str(title)) + 4, 60))
            r += 1
        kv = not sec.columns
        for row in sec.rows:
            for c, v in enumerate(row, 1):
                put(r, c, v, bold=(kv and c == 1))
            r += 1
        if sec.total:
            for c, v in enumerate(sec.total, 1):
                put(r, c, v, bold=True)
            r += 1
        r += 1
    for line in report.notes:
        ws.cell(row=r, column=1, value=line).font = Font(italic=True, color="545356")
        r += 1

    for c, w in widths.items():
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.page_setup.orientation = "landscape" if report.landscape else "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True
    try:
        wb.save(str(path))
    except PermissionError as e:
        raise ExportError("ذخیره فایل ممکن نشد؛ احتمالاً همین فایل در Excel باز است.") from e


# ------------------------------------------------------------------ PDF
def _html_cell(v) -> tuple[str, str]:
    """(متن HTML، هم‌ترازی)"""
    if isinstance(v, Signed):
        color = GREEN if int(v) >= 0 else RED
        return f'<span style="color:{color}; font-weight:bold">{escape(_text(v))}</span>', "left"
    if isinstance(v, (Money, int)):
        return escape(_text(v)), "left"
    return escape(_text(v)).replace("\n", "<br>"), "right"


def _report_html(report: Report) -> str:
    th = f'bgcolor="{NAVY}" style="color:#ffffff; font-weight:bold" align="center"'
    out = ['<html><body dir="rtl">']
    out.append(f'<p style="font-size:17pt; font-weight:bold; color:{NAVY}; margin:0">{escape(report.title)}</p>')
    out.append(f'<p style="color:{GOLD_DARK}; margin:2px 0 0 0">{escape(COMPANY_NAME)}</p>')
    for line in report.subtitle:
        out.append(f'<p style="margin:2px 0 0 0">{escape(line)}</p>')
    out.append(f'<p style="color:#545356; margin:2px 0 10px 0">تاریخ گزارش: {escape(today_str())}</p>')
    for sec in report.sections:
        if sec.heading:
            out.append(f'<p style="font-size:12pt; font-weight:bold; color:{GOLD_DARK}; margin:12px 0 4px 0">'
                       f'{escape(sec.heading)}</p>')
        out.append('<table width="100%" border="1" cellspacing="0" cellpadding="4" style="border-color:#B8BBC2">')
        if sec.columns:
            out.append("<thead><tr>" + "".join(f"<th {th}>{escape(str(c))}</th>" for c in sec.columns) + "</tr></thead>")
        kv = not sec.columns
        for i, row in enumerate(sec.rows):
            bg = ' bgcolor="#F8F4EC"' if i % 2 else ""
            cells = []
            for c, v in enumerate(row):
                html, al = _html_cell(v)
                w = ""
                if kv:
                    al = "right"
                    if c == 0:
                        html, w = f"<b>{html}</b>", ' width="35%"'
                cells.append(f'<td align="{al}"{w}{bg}>{html}</td>')
            out.append("<tr>" + "".join(cells) + "</tr>")
        if sec.total:
            cells = []
            for v in sec.total:
                html, al = _html_cell(v)
                cells.append(f'<td align="{al}" bgcolor="#EBE0CC"><b>{html}</b></td>')
            out.append("<tr>" + "".join(cells) + "</tr>")
        out.append("</table>")
    for line in report.notes:
        out.append(f'<p style="color:#545356; margin:8px 0 0 0">{escape(line)}</p>')
    out.append("</body></html>")
    return "\n".join(out)


def write_pdf(report: Report, path):
    if QApplication.instance() is None:
        raise ExportError("خروجی PDF نیاز به اجرای برنامه دارد.")
    doc = QTextDocument()
    font = QFont(QApplication.font())
    font.setPointSizeF(9)
    doc.setDefaultFont(font)
    opt = QTextOption()
    opt.setTextDirection(Qt.RightToLeft)
    doc.setDefaultTextOption(opt)
    doc.setHtml(_report_html(report))

    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(QPageSize.A4))
    writer.setPageOrientation(QPageLayout.Landscape if report.landscape else QPageLayout.Portrait)
    writer.setPageMargins(QMarginsF(12, 12, 12, 12), QPageLayout.Millimeter)
    writer.setTitle(report.title)
    writer.setCreator(COMPANY_NAME)
    doc.print_(writer)
    if not Path(path).exists():
        raise ExportError("ساخت فایل PDF ممکن نشد.")
