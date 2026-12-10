import csv
import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from app.models import FundamentalRow

COLUMNS: list[tuple[str, str]] = [
    ("period_label", "Ano"),
    ("receita_liq", "Receita Líq"),
    ("ebitda", "EBITDA"),
    ("mrg_ebitda", "Mrg EBITDA (%)"),
    ("da", "D&A"),
    ("ebit", "EBIT"),
    ("res_fin", "Res Fin"),
    ("impostos", "Impostos"),
    ("op_desc", "Op Desc"),
    ("lucro_liq", "Lucro Líq"),
    ("mrg_liq", "Mrg Líq (%)"),
    ("patrimonio", "Patrimônio"),
    ("roe", "ROE (%)"),
    ("caixa_inv", "Caixa&Inv"),
    ("divida", "Dívida"),
    ("dl_ebitda", "DL/EBITDA"),
    ("fco", "FCO"),
    ("capex", "Capex"),
    ("fcf", "FCF"),
    ("fcl", "FCL"),
    ("proventos", "Proventos"),
    ("payout", "Payout (%)"),
    ("dy", "DY (%)"),
]


def export_csv(rows: list[FundamentalRow]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow([label for _, label in COLUMNS])
    for r in rows:
        writer.writerow([getattr(r, field) for field, _ in COLUMNS])
    return buf.getvalue().encode("utf-8-sig")


def export_xlsx(symbol: str, currency: str, rows: list[FundamentalRow]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = symbol[:31]

    header_fill = PatternFill(start_color="E8F0E8", end_color="E8F0E8", fill_type="solid")
    header_font = Font(bold=True, color="1F2937")
    ttm_fill = PatternFill(start_color="FFF3E0", end_color="FFF3E0", fill_type="solid")
    ttm_font = Font(bold=True, color="B45309")

    # Header row
    for col_idx, (_, label) in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=1, column=col_idx, value=label)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for row_idx, r in enumerate(rows, start=2):
        for col_idx, (field, _) in enumerate(COLUMNS, start=1):
            val = getattr(r, field)
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            if r.is_ttm:
                cell.fill = ttm_fill
                if col_idx == 1:
                    cell.font = ttm_font
            if col_idx > 1 and isinstance(val, (int, float)):
                cell.number_format = "#,##0.00" if field in ("dl_ebitda", "dy") else "#,##0"

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=8)
        ws.column_dimensions[col[0].column_letter].width = max(max_len + 3, 11)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
