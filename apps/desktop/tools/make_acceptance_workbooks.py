"""Generate the two synthetic workbooks used by the E19-R1 real-usage acceptance.

Pure stdlib (zipfile + XML strings) so it needs no openpyxl and starts no Excel.
Output defaults to %TEMP%\\followme-e19r1-acceptance and contains only synthetic data.

  A.xlsx  空白表：仅有表名与一个标题，用于“从空白表开始做家庭开支表”
  B.xlsx  销售表：月份/销售额 + 合计，合计公式 SUM(B2:B6) 漏掉最后一行 B7（可核验问题）
"""
import os
import sys
import zipfile
from pathlib import Path

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

WORKBOOK_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>"""

WORKSHEET_HEAD = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>"""


def workbook_xml(sheet_name):
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="%s" sheetId="1" r:id="rId1"/></sheets>'
        '<calcPr calcId="0" fullCalcOnLoad="1"/></workbook>' % sheet_name
    )


def cell_text(ref, value):
    return '<c r="%s" t="inlineStr"><is><t>%s</t></is></c>' % (ref, value)


def cell_number(ref, value):
    return '<c r="%s"><v>%s</v></c>' % (ref, value)


def cell_formula(ref, formula, cached):
    return '<c r="%s"><f>%s</f><v>%s</v></c>' % (ref, formula, cached)


def sheet_xml(rows):
    parts = [WORKSHEET_HEAD]
    for index, cells in enumerate(rows, start=1):
        parts.append('<row r="%d">%s</row>' % (index, "".join(cells)))
    parts.append("</sheetData></worksheet>")
    return "".join(parts)


def write_book(path, sheet_name, rows):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as book:
        book.writestr("[Content_Types].xml", CONTENT_TYPES)
        book.writestr("_rels/.rels", ROOT_RELS)
        book.writestr("xl/workbook.xml", workbook_xml(sheet_name))
        book.writestr("xl/_rels/workbook.xml.rels", WORKBOOK_RELS)
        book.writestr("xl/worksheets/sheet1.xml", sheet_xml(rows))


def build_a(path):
    rows = [[cell_text("A1", "家庭开支")]]
    write_book(path, "家庭开支", rows)


def build_b(path):
    rows = [
        [cell_text("A1", "月份"), cell_text("B1", "销售额")],
        [cell_text("A2", "1月"), cell_number("B2", 12000)],
        [cell_text("A3", "2月"), cell_number("B3", 9800)],
        [cell_text("A4", "3月"), cell_number("B4", 13500)],
        [cell_text("A5", "4月"), cell_number("B5", 11200)],
        [cell_text("A6", "5月"), cell_number("B6", 10500)],
        [cell_text("A7", "6月"), cell_number("B7", 12800)],
        [cell_text("A8", "合计"), cell_formula("B8", "SUM(B2:B6)", 57000)],
    ]
    write_book(path, "销售汇总", rows)


def main(argv):
    out = Path(argv[1]) if len(argv) > 1 else Path(
        os.environ.get("TEMP", ".")) / "followme-e19r1-acceptance"
    out.mkdir(parents=True, exist_ok=True)
    build_a(out / "A-家庭开支-空白.xlsx")
    write_book(out / "A-家庭开支-真空白.xlsx", "Sheet1", [])
    build_b(out / "B-销售汇总-含合计问题.xlsx")
    print("A:", out / "A-家庭开支-空白.xlsx")
    print("B:", out / "B-销售汇总-含合计问题.xlsx")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))