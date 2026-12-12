"""Формирование отчётов в форматах Excel (openpyxl) и Word (python-docx)."""
import io
from datetime import date

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from bank import charts, queries

HEAD_FILL = PatternFill("solid", fgColor="1D3B6A")
THIN = Side(style="thin", color="C7CDD6")


def _sheet(wb, title, header, rows, widths, money_cols=(), pct_cols=(), first=False):
    ws = wb.active if first else wb.create_sheet()
    ws.title = title
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEAD_FILL
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for r in rows:
        ws.append(r)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.border = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)
            if c.column in money_cols:
                c.number_format = "# ##0.00"
            if c.column in pct_cols:
                c.number_format = "0.0%"
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def _save_wb(wb):
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def risk_list_xlsx(level="HIGH", rows=None):
    """Риск-лист в Excel. rows - уже отобранные клиенты (фильтр со страницы), иначе все по уровню риска."""
    if rows is None:
        rows = queries.churn_risk_list(level)
    wb = Workbook()
    _sheet(wb, "Клиенты в зоне риска",
           ["Код", "Клиент", "Телефон", "Филиал", "Сегмент", "Дней без операций", "Операций за 90 дн.",
            "Средний остаток", "Продуктов", "Вероятность оттока", "Уровень риска", "Последний контакт"],
           [[r["client_id"], r["name"], r["phone"], r["branch"], r["segment"], r["recency_days"], r["frequency_90d"],
             float(r["avg_balance"] or 0), r["products_cnt"], float(r["churn_prob"]),
             {"HIGH": "Высокий", "MEDIUM": "Средний", "LOW": "Низкий"}.get(r["risk_level"], "-"), r["last_contact"]]
            for r in rows],
           [7, 32, 18, 26, 14, 12, 12, 16, 10, 12, 12, 14], money_cols=(8,), pct_cols=(10,), first=True)
    return _save_wb(wb)


def kpi_xlsx(period):
    rows = queries.kpi_table(period)
    wb = Workbook()
    _sheet(wb, f"KPI {period:%m.%Y}", ["Филиал", "Показатель", "Ед.", "План", "Факт", "Выполнение"],
           [[r["branch"], r["kpi"], r["unit"], float(r["plan_value"] or 0), float(r["fact_value"]),
             float(r["pct"] or 0) / 100] for r in rows],
           [30, 48, 10, 16, 16, 12], money_cols=(4, 5), pct_cols=(6,), first=True)
    return _save_wb(wb)


def portfolio_xlsx():
    from bank.db import fetch_all, last_risk_date
    d = last_risk_date()
    rows = fetch_all(f"""
        WITH r AS ({queries.LOAN_REST_SQL})
        SELECT r.agreement_no, c.last_name || ' ' || c.first_name || coalesce(' ' || c.middle_name, '') AS client,
               b.name AS branch, p.name AS product, r.signed_on, r.amount, r.rate, r.term_months, r.rest,
               cr.score, cr.pd, cr.overdue_days, cr.overdue_amount, cr.reserve_amount
        FROM r JOIN core.client c ON c.client_id = r.client_id JOIN ref.branch b ON b.branch_id = r.branch_id
        JOIN ref.product p ON p.product_id = r.product_id
        LEFT JOIN mart.credit_risk cr ON cr.agreement_id = r.agreement_id AND cr.calc_date = %(d)s
        ORDER BY cr.overdue_days DESC NULLS LAST, r.rest DESC
    """, {"d": d})
    wb = Workbook()
    _sheet(wb, "Кредитный портфель",
           ["Договор", "Заёмщик", "Филиал", "Продукт", "Дата", "Сумма", "Ставка, %", "Срок", "Остаток долга",
            "Скоринг", "PD", "Дней просрочки", "Просрочка", "Резерв"],
           [[r["agreement_no"], r["client"], r["branch"], r["product"], r["signed_on"], float(r["amount"]),
             float(r["rate"]), r["term_months"], float(r["rest"]), r["score"], float(r["pd"] or 0),
             r["overdue_days"], float(r["overdue_amount"] or 0), float(r["reserve_amount"] or 0)] for r in rows],
           [12, 32, 26, 24, 12, 14, 10, 8, 16, 9, 9, 10, 14, 14], money_cols=(6, 9, 13, 14), pct_cols=(11,), first=True)
    for name, field in (("По филиалам", "branch"), ("По продуктам", "product")):
        agg = queries.portfolio_by(field, d)
        _sheet(wb, name, ["Наименование", "Договоров", "Выдано", "Остаток"],
               [[a["name"], a["loans"], float(a["issued"]), float(a["rest"])] for a in agg], [34, 12, 18, 18],
               money_cols=(3, 4))
    return _save_wb(wb)


def _p(doc, text, bold=False, size=12, align=None, space=6):
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.bold, r.font.size = bold, Pt(size)
    p.paragraph_format.space_after = Pt(space)
    if align:
        p.alignment = align
    return p


def _table(doc, header, rows):
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    for c, h in zip(t.rows[0].cells, header):
        c.text = h
        c.paragraphs[0].runs[0].bold = True
    for r in rows:
        cells = t.add_row().cells
        for c, v in zip(cells, r):
            c.text = str(v)
    for row in t.rows:
        for c in row.cells:
            for p in c.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(10)
    doc.add_paragraph()


def _img(doc, png, width=16):
    doc.add_picture(io.BytesIO(png), width=Cm(width))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER


def fmt(x, d=2):
    return f"{float(x or 0):,.{d}f}".replace(",", " ").replace(".", ",")


def management_docx(user=""):
    """Аналитическая справка для руководства: клиенты, отток, кредитный портфель."""
    s = queries.summary()
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name, st.font.size = "Times New Roman", Pt(12)
    sec = doc.sections[0]
    sec.left_margin, sec.right_margin = Cm(2.5), Cm(1.5)
    _p(doc, "АНАЛИТИЧЕСКАЯ СПРАВКА", True, 14, WD_ALIGN_PARAGRAPH.CENTER, 2)
    _p(doc, f"о состоянии клиентской базы и кредитного портфеля на {s['risk_date']:%d.%m.%Y}", False, 12,
       WD_ALIGN_PARAGRAPH.CENTER, 12)
    _p(doc, "1. Клиентская база", True)
    _p(doc, f"Всего клиентов {s['clients']}, из них активных {s['active_clients']}. За последние 90 дней "
            f"пришло {s['new_clients']} новых клиентов. Остатки на счетах клиентов составляют "
            f"{fmt(s['balances'])} руб. По прогнозу модели высокий риск ухода имеют {s['high_risk']} клиентов.")
    seg = queries.segments()
    _img(doc, charts.donut([r["name"] for r in seg], [r["clients"] for r in seg], size=(6, 2.6), fmt="png"), 13)
    tov = queries.monthly_turnover(12)
    _img(doc, charts.line_chart([queries.month_label(r["m"]) for r in tov],
                                {"Зачисления": [float(r["credit"] or 0) for r in tov],
                                 "Списания": [float(r["debit"] or 0) for r in tov]}, fmt="png"))
    _p(doc, "2. Клиенты с высоким риском оттока", True)
    risk = queries.churn_risk_list("HIGH")[:15]
    _table(doc, ["Клиент", "Филиал", "Дней без операций", "Вероятность"],
           [[r["name"], r["branch"], r["recency_days"], f"{float(r['churn_prob']) * 100:.1f} %"] for r in risk])
    _p(doc, "3. Кредитный портфель", True)
    _p(doc, f"Остаток ссудной задолженности {fmt(s['portfolio'])} руб. по {s['loans']} договорам. Просроченная "
            f"задолженность {fmt(s['overdue_sum'])} руб. по {s['overdue_cnt']} договорам, доля NPL 90+ "
            f"{s['npl_share']:.1f} %. Сформированные резервы {fmt(s['reserves'])} руб.".replace(".", ",", 1))
    b = queries.overdue_buckets()
    _table(doc, ["Срок просрочки", "Договоров", "Сумма просрочки, руб."],
           [[x["bucket"], x["cnt"], fmt(x["amount"])] for x in b])
    pb = queries.portfolio_by("branch")
    _img(doc, charts.bar_chart([r["name"] for r in pb], [float(r["rest"]) for r in pb], money=True,
                               horizontal=True, size=(7, 2.6), fmt="png"))
    _p(doc, f"Справка сформирована автоматически в АИС BankAnalytics {date.today():%d.%m.%Y}. {user}", False, 10)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
