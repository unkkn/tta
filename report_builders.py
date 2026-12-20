"""ساخت گزارش‌های خروجی (Report) از روی داده‌های برنامه."""
from config import KIND_IN, KIND_LABELS, KIND_OUT
from database import Database
from exports import Money, Report, Section, Signed
from utils import currency_label, order_no, to_display


def M(n) -> Money:
    return Money(to_display(n))


def S(n) -> Signed:
    return Signed(to_display(n))


def orders_report(rows, search: str = "") -> Report:
    """rows: [(oid, company, title, date, status, income, cost)] به ترتیبی که در جدول دیده می‌شود."""
    u = currency_label()
    data = [[order_no(oid), company, title, d, status, M(inc), M(cost), S(inc - cost)]
            for oid, company, title, d, status, inc, cost in rows]
    inc = sum(r[5] for r in rows)
    cost = sum(r[6] for r in rows)
    sec = Section(
        columns=["شماره", "سفارش‌دهنده", "عنوان", "تاریخ", "وضعیت",
                 f"درآمد ({u})", f"جمع پرداخت‌ها ({u})", f"سود خالص ({u})"],
        rows=data,
        total=["", "جمع کل", "", "", "", M(inc), M(cost), S(inc - cost)],
    )
    sub = [f"تعداد سفارش‌ها: {len(rows)}"]
    if search:
        sub.append(f"فیلتر جستجو: {search}")
    return Report("لیست سفارش‌ها", sub, [sec], landscape=True, sheet_name="لیست سفارش‌ها")


def dashboard_report(mode: str, period_name: str, status_name, rows, names, no_date: int) -> Report:
    """rows: [(oid, company, title, status, income, cost, base)] — همان ردیف‌های داشبورد."""
    u = currency_label()
    title = "داشبورد ماهانه" if mode == "month" else "داشبورد سالانه"
    data = [[company, t, f"{b[0]:04d}/{b[1]:02d}/{b[2]:02d}", st, M(inc), M(cost), S(inc - cost)]
            for _oid, company, t, st, inc, cost, b in rows]
    inc = sum(r[4] for r in rows)
    cost = sum(r[5] for r in rows)
    net = inc - cost
    win = sum(1 for r in rows if r[4] - r[5] > 0)
    loss = sum(1 for r in rows if r[4] - r[5] < 0)
    sections = [
        Section(
            f"آمار {period_name}",
            rows=[
                ["تعداد سفارش‌ها", len(rows)],
                ["جمع درآمد", M(inc)],
                ["جمع پرداخت‌ها", M(cost)],
                ["سود / زیان خالص", S(net)],
                ["سفارش‌های سودده", win],
                ["سفارش‌های زیان‌ده", loss],
                ["سر به سر", len(rows) - win - loss],
            ],
        )
    ]
    counts = {}
    for r in rows:
        counts[r[3]] = counts.get(r[3], 0) + 1
    if counts:
        sections.append(Section("تفکیک وضعیت", ["وضعیت", "تعداد"], [[k, v] for k, v in counts.items()]))
    sections.append(Section(
        "سفارش‌ها",
        ["سفارش‌دهنده", "عنوان", "تاریخ", "وضعیت", f"درآمد ({u})", f"جمع پرداخت‌ها ({u})", f"سود / زیان ({u})"],
        data,
        total=["جمع", "", "", "", M(inc), M(cost), S(net)] if data else None,
    ))
    if mode == "year":
        by_month = {m: [0, 0, 0] for m in range(1, 13)}
        for r in rows:
            b = by_month[r[6][1]]
            b[0] += 1
            b[1] += r[4]
            b[2] += r[5]
        mrows = [[names[m - 1], v[0], M(v[1]), M(v[2]), S(v[1] - v[2])] for m, v in by_month.items()]
        sections.append(Section(
            "خلاصه ماه‌به‌ماه",
            ["ماه", "تعداد سفارش", f"درآمد ({u})", f"جمع پرداخت‌ها ({u})", f"سود / زیان ({u})"],
            mrows,
            total=["جمع سال", len(rows), M(inc), M(cost), S(net)],
        ))
    sub = [f"دوره: {period_name}"]
    if status_name:
        sub.append(f"فیلتر وضعیت: {status_name}")
    notes = ["مبنای تاریخ هر سفارش، قدیمی‌ترین تاریخ ثبت‌شده برای آن (سفارش یا آیتم‌ها) است."]
    if no_date:
        notes.append(f"{no_date} سفارش هیچ تاریخ معتبری ندارد و در داشبورد نیامده است.")
    return Report(title, sub, sections, notes, landscape=True, sheet_name=title)


def account_report(name: str, opening: int, movements) -> Report:
    """movements: [(date, order_label, item_text, desc, delta, balance)] قدیمی‌ترین اول."""
    u = currency_label()
    rows = [["—", "موجودی اولیه", "", "", "", S(opening)]]
    for d, label, item_txt, desc, delta, bal in movements:
        rows.append([d, label, item_txt, desc, S(delta), S(bal)])
    final = movements[-1][5] if movements else opening
    got = sum(m[4] for m in movements if m[4] > 0)
    spent = -sum(m[4] for m in movements if m[4] < 0)
    sec = Section(
        columns=["تاریخ", "سفارش", "آیتم", "شرح", f"تغییر موجودی ({u})", f"موجودی بعد از آن ({u})"],
        rows=rows,
    )
    summary = Section(
        "خلاصه",
        rows=[["موجودی اولیه", S(opening)], ["جمع واریزی‌ها", M(got)],
              ["جمع پرداختی‌ها", M(spent)], ["موجودی فعلی", S(final)]],
    )
    return Report(f"گردش حساب «{name}»", [f"واحد مبلغ: {u}"], [summary, sec],
                  landscape=True, sheet_name="گردش حساب")


def order_summary_report(db: Database, oid: int) -> Report:
    """خلاصه یک سفارش (همان محتوای «خلاصه سفارش.txt» ولی چاپ‌پذیر)."""
    company, title, date_, status, income, notes = db.get_order(oid)
    purchases = db.purchases(oid)
    total = sum(p[5] for p in purchases if p[7] == KIND_OUT)
    received = sum(p[5] for p in purchases if p[7] == KIND_IN)
    acc_id, deposit = db.order_extra(oid)
    acc_names = dict(db.list_accounts())
    u = currency_label()

    info = [["سفارش‌دهنده", company]]
    if title:
        info.append(["عنوان", title])
    info += [["تاریخ", date_], ["وضعیت", status]]
    if notes:
        info.append(["توضیحات", notes])

    fin = [["درآمد سفارش", M(income)]]
    if acc_id in acc_names:
        fin.append(["واریز مبلغ سفارش به حساب", acc_names[acc_id]])
    if db.deposit_enabled():
        fin += [["بیعانه دریافتی", M(deposit)], ["مانده مبلغ سفارش", M(income - deposit)]]
    fin += [["واریزی‌ها (واریز به حساب)", M(received)],
            ["جمع کل درآمد", M(income + received)],
            ["جمع پرداخت‌ها (پرداخت از حساب)", M(total)],
            ["سود خالص", S(income + received - total)]]

    per = {}
    if acc_id in acc_names and income:
        per[acc_names[acc_id]] = [income, 0]
    for p in purchases:
        e = per.setdefault(p[4], [0, 0])
        e[0 if p[7] == KIND_IN else 1] += p[5]
    per_rows = [[n, M(v[0]), M(v[1]), S(v[0] - v[1])] for n, v in per.items() if v[0] or v[1]]

    counts = db.attachment_counts(oid)
    item_rows = [[no, KIND_LABELS.get(kind, ""), d, aname, M(amt), desc, counts.get(pid, 0) or ""]
                 for pid, no, d, _aid, aname, amt, desc, kind in purchases]

    sections = [Section("مشخصات سفارش", rows=info), Section("خلاصه مالی", rows=fin)]
    if per_rows:
        sections.append(Section("تفکیک حساب‌ها", ["حساب", f"واریز ({u})", f"پرداخت ({u})", f"خالص ({u})"], per_rows))
    sections.append(Section(
        "آیتم‌ها",
        ["#", "نوع", "تاریخ", "حساب", f"مبلغ ({u})", "شرح", "تعداد فایل"],
        item_rows or [["", "آیتمی ثبت نشده", "", "", "", "", ""]],
    ))
    files = db.attachments(oid, None)
    if files:
        sections.append(Section("فایل‌های سفارش", ["نام فایل"], [[fn] for _i, fn in files]))
    return Report(f"خلاصه سفارش شماره {order_no(oid)}", [f"واحد مبلغ: {u}"], sections,
                  sheet_name=f"سفارش {order_no(oid)}")
