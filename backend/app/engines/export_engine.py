import csv
import io
import re
from datetime import datetime, timezone
from typing import Any
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from xml.sax.saxutils import escape as _xml_escape
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from app.core.persian_pdf import contains_rtl, ensure_persian_pdf_fonts, format_rtl_visual


def sanitize_spreadsheet_cell(val: Any) -> Any:
    """Prevent CSV/Excel formula injection on user-supplied string values while preserving numbers."""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return val
    if val is None:
        return ""
    s = str(val)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{s}"
    return s


def export_to_csv_bytes(columns: list[str], rows: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        writer.writerow({c: sanitize_spreadsheet_cell(r.get(c, "")) for c in columns})
    # UTF-8 BOM for seamless Excel Persian/Arabic & Unicode rendering
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def export_to_excel_bytes(
    title: str,
    sheets_data: list[dict[str, Any]],
    *,
    metadata_lines: list[str] | None = None,
    rtl: bool = False,
) -> bytes:
    wb = Workbook()
    # Remove default sheet
    wb.remove(wb.active)

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    summary_fill = PatternFill(start_color="EFF6FF", end_color="EFF6FF", fill_type="solid")
    summary_font = Font(bold=True, color="1E3A8A")

    used_names: set[str] = set()
    for idx, sheet in enumerate(sheets_data):
        raw_name = str(sheet.get("name", f"Sheet_{idx+1}"))
        cleaned = re.sub(r"[\\/?*\[\]:]", "-", raw_name).strip(" '") or f"Sheet_{idx+1}"
        sname = cleaned[:30]
        if sname.lower() in used_names:
            suffix = f"_{idx+1}"
            sname = f"{cleaned[:30 - len(suffix)]}{suffix}"
        used_names.add(sname.lower())
        ws = wb.create_sheet(title=sname)
        if rtl or contains_rtl(sname) or contains_rtl(title):
            ws.views.sheetView[0].rightToLeft = True

        ws.append([sanitize_spreadsheet_cell(f"{title} — {sname}")])
        ws.append([f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"])
        if metadata_lines:
            for ml in metadata_lines[:6]:
                ws.append([sanitize_spreadsheet_cell(ml)])
        ws.append([])

        header_row_idx = ws.max_row + 1
        cols: list[str] = sheet.get("columns", [])
        col_labels: dict[str, str] = sheet.get("column_labels") or {}
        rows: list[dict[str, Any]] = sheet.get("rows", [])
        formula_totals: dict[str, str] = sheet.get("formula_totals") or {}

        if cols:
            ws.append([sanitize_spreadsheet_cell(col_labels.get(c, c)) for c in cols])
            for c_idx in range(1, len(cols) + 1):
                cell = ws.cell(row=header_row_idx, column=c_idx)
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = Alignment(horizontal="right" if rtl else "left", vertical="center")

            first_data_row = ws.max_row + 1
            for r in rows:
                ws.append([sanitize_spreadsheet_cell(r.get(c, "")) for c in cols])
            last_data_row = ws.max_row

            # Optional server-generated Excel summary row with real formulas (SUM / AVERAGE)
            if formula_totals and rows:
                tot_row_idx = ws.max_row + 1
                for c_idx, c in enumerate(cols, start=1):
                    col_letter = get_column_letter(c_idx)
                    agg = formula_totals.get(c)
                    cell = ws.cell(row=tot_row_idx, column=c_idx)
                    if c_idx == 1 and not agg:
                        cell.value = sheet.get("totals_label", "جمع / میانگین کل")
                    elif agg in ("SUM", "AVERAGE", "MAX", "MIN", "COUNT"):
                        cell.value = f"={agg}({col_letter}{first_data_row}:{col_letter}{last_data_row})"
                        cell.number_format = "#,##0.00" if agg == "AVERAGE" else "#,##0.##"
                    cell.font = summary_font
                    cell.fill = summary_fill

            # Auto-fit column widths conservatively
            for c_idx, c in enumerate(cols, start=1):
                max_len = len(str(col_labels.get(c, c)))
                for r in rows[:200]:
                    max_len = max(max_len, len(str(r.get(c, ""))))
                ws.column_dimensions[get_column_letter(c_idx)].width = min(max(max_len + 4, 12), 42)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_to_pdf_bytes(
    title: str,
    description: str,
    sections: list[dict[str, Any]],
    *,
    metadata_lines: list[str] | None = None,
) -> bytes:
    reg_font, bold_font = ensure_persian_pdf_fonts()
    is_rtl_doc = contains_rtl(title) or contains_rtl(description) or any(
        contains_rtl(str(s.get("name", ""))) for s in sections
    )

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), topMargin=26, bottomMargin=26, leftMargin=24, rightMargin=24)
    base_styles = getSampleStyleSheet()
    align = TA_RIGHT if is_rtl_doc else TA_LEFT

    title_style = ParagraphStyle(
        "BiPdfTitle",
        parent=base_styles["Title"],
        fontName=bold_font,
        fontSize=14,
        leading=20,
        alignment=align,
    )
    body_style = ParagraphStyle(
        "BiPdfBody",
        parent=base_styles["Normal"],
        fontName=reg_font,
        fontSize=9,
        leading=14,
        alignment=align,
    )
    h2_style = ParagraphStyle(
        "BiPdfH2",
        parent=base_styles["Heading2"],
        fontName=bold_font,
        fontSize=11,
        leading=16,
        alignment=align,
    )
    cell_style = ParagraphStyle(
        "BiPdfCell",
        parent=base_styles["Normal"],
        fontName=reg_font,
        fontSize=7.5,
        leading=11,
        alignment=align,
    )
    hdr_cell_style = ParagraphStyle(
        "BiPdfHdrCell",
        parent=base_styles["Normal"],
        fontName=bold_font,
        fontSize=8,
        leading=11,
        textColor=colors.white,
        alignment=align,
    )

    def _fmt(txt: Any) -> str:
        s = "" if txt is None else str(txt)
        vis = format_rtl_visual(s) if contains_rtl(s) else s
        return _xml_escape(vis)

    story = [
        Paragraph(_fmt(title), title_style),
        Paragraph(_fmt(description or "Enterprise Intelligence BI Report"), body_style),
        Paragraph(
            _fmt(f"زمان تولید گزارش: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}" if is_rtl_doc else f"Exported: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}"),
            body_style,
        ),
    ]
    for ml in (metadata_lines or [])[:8]:
        story.append(Paragraph(_fmt(ml), body_style))
    story.append(Spacer(1, 14))

    for sec in sections:
        story.append(Paragraph(_fmt(sec.get("name", "Widget")), h2_style))
        cols = sec.get("columns", [])[:10]
        col_labels: dict[str, str] = sec.get("column_labels") or {}
        rows = sec.get("rows", [])[:50]
        if not cols or not rows:
            story.append(Paragraph(_fmt("داده‌ای در این بخش ثبت نشده است." if is_rtl_doc else "No data rows."), body_style))
            story.append(Spacer(1, 10))
            continue

        # For RTL documents reverse table columns visually so first logical column appears on the right
        ordered_cols = list(reversed(cols)) if is_rtl_doc else list(cols)
        header_row = [Paragraph(_fmt(col_labels.get(c, c)), hdr_cell_style) for c in ordered_cols]
        data_rows = [
            [Paragraph(_fmt(str(r.get(c, ""))[:64]), cell_style) for c in ordered_cols]
            for r in rows
        ]
        table_data = [header_row] + data_rows
        tbl = Table(table_data, repeatRows=1)
        tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), bold_font),
                    ("FONTNAME", (0, 1), (-1, -1), reg_font),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                ]
            )
        )
        story.append(tbl)
        story.append(Spacer(1, 14))

    doc.build(story)
    return buf.getvalue()
