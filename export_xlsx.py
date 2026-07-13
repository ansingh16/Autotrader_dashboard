"""Build a real .xlsx workbook from the car list using only the standard library.

No openpyxl / pandas needed: an .xlsx is just a zip of XML parts. We write inline
strings (t="inlineStr") so we can skip the shared-strings table entirely.
"""

import io
import zipfile
from datetime import datetime
from xml.sax.saxutils import escape

# (header, key) in column order. List-valued keys are joined with "; ".
COLUMNS = [
    ("Reliability (/10)", "reliability_score"),
    ("Reliability notes", "reliability_summary"),
    ("Priority", "priority"),
    ("Make", "make"),
    ("Model", "model"),
    ("Trim", "trim"),
    ("Year", "year"),
    ("Mileage", "mileage"),
    ("Price", "price"),
    ("Fuel", "fuel"),
    ("Transmission", "transmission"),
    ("Engine", "engine"),
    ("Owners", "owners"),
    ("Service history", "service_history"),
    ("Dealer", "dealer"),
    ("Location", "location"),
    ("Distance", "distance"),
    ("Dealer rating", "dealer_rating"),
    ("Warranty", "warranty"),
    ("Android Auto", "android_auto"),
    ("Sat-nav", "sat_nav"),
    ("Watch out for", "watch_out"),
    ("Criteria flags", "criteria_flags"),
    ("Fit summary", "fit_summary"),
    ("Notes", "notes"),
    ("Status", "status"),
    ("URL", "url"),
]


def _col_letter(n):
    """1 -> A, 26 -> Z, 27 -> AA."""
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell_value(car, key):
    val = car.get(key, "")
    if isinstance(val, list):
        return "; ".join(str(x) for x in val)
    return "" if val is None else str(val)


def _row_xml(cells, idx):
    parts = []
    for ci, text in enumerate(cells, start=1):
        ref = _col_letter(ci) + str(idx)
        parts.append(
            '<c r="%s" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>'
            % (ref, escape(text))
        )
    return '<row r="%d">%s</row>' % (idx, "".join(parts))


def _sheet_xml(cars):
    rows = [_row_xml([h for h, _ in COLUMNS], 1)]
    for i, car in enumerate(cars, start=2):
        rows.append(_row_xml([_cell_value(car, k) for _, k in COLUMNS], i))
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>" + "".join(rows) + "</sheetData></worksheet>"
    )


_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/xl/workbook.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    '<Override PartName="/xl/worksheets/sheet1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
    "</Types>"
)

_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="xl/workbook.xml"/></Relationships>'
)

_WORKBOOK = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
    '<sheets><sheet name="Shortlist" sheetId="1" r:id="rId1"/></sheets></workbook>'
)

_WORKBOOK_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
    'Target="worksheets/sheet1.xml"/></Relationships>'
)


def build_xlsx(cars):
    """Return the bytes of an .xlsx workbook with one row per car."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CONTENT_TYPES)
        z.writestr("_rels/.rels", _ROOT_RELS)
        z.writestr("xl/workbook.xml", _WORKBOOK)
        z.writestr("xl/_rels/workbook.xml.rels", _WORKBOOK_RELS)
        z.writestr("xl/worksheets/sheet1.xml", _sheet_xml(cars))
    return buf.getvalue()


def filename():
    return "autoshortlist-%s.xlsx" % datetime.now().strftime("%Y%m%d")
