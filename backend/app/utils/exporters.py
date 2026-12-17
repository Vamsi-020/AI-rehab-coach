"""Pure-Python CSV and Office Open XML (XLSX) spreadsheet exporters with formula-injection protection."""

import csv
import io
from typing import Any, Dict, List
import zipfile
from xml.sax.saxutils import escape


_FORMULA_PREFIXES = ("=", "+", "@", "\t", "\r")


def sanitize_spreadsheet_cell(value: Any) -> Any:
    """Protect exported spreadsheets from formula injection on untrusted string text."""
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    if isinstance(value, bool):
        return "Yes" if value else "No"
    text = str(value)
    if text.startswith(_FORMULA_PREFIXES) or (text.startswith("-") and not _is_numeric_str(text)):
        return f"'{text}"
    return text


def _is_numeric_str(raw: str) -> bool:
    try:
        float(raw)
        return True
    except ValueError:
        return False


def build_csv_bytes(headers: List[str], rows: List[List[Any]]) -> bytes:
    """Serialize headers and rows into UTF-8 BOM CSV bytes cleanly."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([sanitize_spreadsheet_cell(h) for h in headers])
    for row in rows:
        writer.writerow([sanitize_spreadsheet_cell(cell) for cell in row])
    return buf.getvalue().encode("utf-8-sig")


def _col_letter(col_idx_1based: int) -> str:
    result = []
    n = col_idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        result.append(chr(65 + rem))
    return "".join(reversed(result))


def _safe_sheet_title(title: str, used: set) -> str:
    cleaned = "".join(c for c in str(title or "Sheet") if c not in '[]:*?/\\').strip()[:31] or "Sheet"
    candidate = cleaned
    idx = 2
    while candidate in used:
        suffix = f"_{idx}"
        candidate = f"{cleaned[:31 - len(suffix)]}{suffix}"
        idx += 1
    used.add(candidate)
    return candidate


def _build_sheet_xml(headers: List[str], rows: List[List[Any]]) -> str:
    all_rows = [headers, *rows]
    lines = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        "<sheetData>",
    ]
    for r_idx, row in enumerate(all_rows, start=1):
        lines.append(f'<row r="{r_idx}">')
        style_idx = 1 if r_idx == 1 else 0
        for c_idx, raw_val in enumerate(row, start=1):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            val = sanitize_spreadsheet_cell(raw_val)
            if isinstance(val, (int, float)) and not isinstance(val, bool) and r_idx > 1:
                lines.append(f'<c r="{ref}" s="{style_idx}"><v>{val}</v></c>')
            else:
                lines.append(
                    f'<c r="{ref}" s="{style_idx}" t="inlineStr"><is><t>{escape(str(val))}</t></is></c>'
                )
        lines.append("</row>")
    lines.append("</sheetData></worksheet>")
    return "".join(lines)


def build_xlsx_bytes(sheets: List[Dict[str, Any]]) -> bytes:
    """Build a valid multi-sheet Excel .xlsx workbook using Python's built-in zipfile module."""
    if not sheets:
        sheets = [{"title": "Report", "headers": ["Notice"], "rows": [["No data available"]]}]

    used_titles: set = set()
    normalized_sheets = []
    for sh in sheets:
        normalized_sheets.append(
            {
                "title": _safe_sheet_title(sh.get("title", "Sheet"), used_titles),
                "headers": list(sh.get("headers") or []),
                "rows": list(sh.get("rows") or []),
            }
        )

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        sheet_overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(normalized_sheets) + 1)
        )
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            f"{sheet_overrides}</Types>"
        )
        zf.writestr("[Content_Types].xml", content_types)

        root_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/>'
            "</Relationships>"
        )
        zf.writestr("_rels/.rels", root_rels)

        sheets_xml = "".join(
            f'<sheet name="{escape(s["title"])}" sheetId="{i}" r:id="rId{i}"/>'
            for i, s in enumerate(normalized_sheets, start=1)
        )
        workbook_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"<sheets>{sheets_xml}</sheets></workbook>"
        )
        zf.writestr("xl/workbook.xml", workbook_xml)

        wb_rels_items = "".join(
            f'<Relationship Id="rId{i}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(normalized_sheets) + 1)
        )
        style_rid = len(normalized_sheets) + 1
        wb_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{wb_rels_items}"
            f'<Relationship Id="rId{style_rid}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
            "</Relationships>"
        )
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)

        styles_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<fonts count="2">'
            '<font><sz val="11"/><name val="Calibri"/></font>'
            '<font><b/><sz val="11"/><color rgb="FF1E3A8A"/><name val="Calibri"/></font>'
            "</fonts>"
            '<fills count="3">'
            '<fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill>'
            '<fill><patternFill patternType="solid"><fgColor rgb="FFEFF6FF"/></patternFill></fill>'
            "</fills>"
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="2">'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
            "</cellXfs>"
            "</styleSheet>"
        )
        zf.writestr("xl/styles.xml", styles_xml)

        for i, sh in enumerate(normalized_sheets, start=1):
            sheet_xml = _build_sheet_xml(sh["headers"], sh["rows"])
            zf.writestr(f"xl/worksheets/sheet{i}.xml", sheet_xml)

    return out.getvalue()
