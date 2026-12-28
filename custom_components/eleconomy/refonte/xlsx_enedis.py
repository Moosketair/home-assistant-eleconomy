"""Read only the consumption tables of Enedis residential OOXML exports.

No extraction to disk, formula evaluation, remote references or office dependency.
The resulting in-memory table goes through the very same checks as a CSV.
"""

import csv
from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
import re
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as ZlibError

from .csv_enedis import MAX_CSV_BYTES
from .discovery import words

INVALID = "Classeur XLSX non reconnu. Utilisez l’export de consommation Enedis d’origine."
MULTIPLE = "Le classeur contient plusieurs séries de consommation. Utilisez une seule série."
MAX_XML = 16 * 1024 * 1024
MAX_ROWS = 50_000
HEADERS = (("debut", "fin", "valeur en kw"), ("date", "valeur en kwh"))
COLUMNS = (("Début", "Fin", "Valeur (en kW)"), ("Date", "Valeur (en kWh)"))
CELL = re.compile(r"([A-Z]+)[1-9]\d{0,6}")


def _xml(archive, name, limit=MAX_XML):
    info = archive.getinfo(name)
    if info.file_size > limit:
        raise ValueError
    with archive.open(info) as handle:
        raw = handle.read(limit + 1)
    if (len(raw) > limit or b"\0" in raw or b"<!DOCTYPE" in raw or b"<!ENTITY" in raw
            or b"<![" in raw):
        raise ValueError
    # Only ordinary UTF-8 OOXML. No custom character encodings or DTDs.
    raw.decode("utf-8-sig")
    return raw


def _elements(raw, tag):
    stream = ET.iterparse(BytesIO(raw), events=("start", "end"))
    depth = 0
    count = 0
    for event, elem in stream:
        if event == "start":
            depth += 1
            count += 1
            if depth > 32 or count > 600_000:
                raise ValueError
        else:
            depth -= 1
            if elem.tag.rsplit("}", 1)[-1] == tag:
                yield elem
                elem.clear()


def _text(node):
    return "".join(part.text or "" for part in node.iterfind(".//{*}t")).strip()


def _cell(cell, strings):
    if cell.find("{*}f") is not None:
        return ""  # cached formula results are not measurements
    kind = cell.get("t", "n")
    value = cell.findtext("{*}v", "").strip()
    if kind == "s":
        if not re.fullmatch(r"[0-9]{1,6}", value):
            raise ValueError
        return strings[int(value)]
    if kind == "inlineStr":
        return _text(cell)
    if kind == "n" and re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,17})?(?:[eE][+-]?[0-9]{1,2})?", value):
        # Writers can serialize a decimal as a binary float (0.30000000000000004).
        # Do not lose genuine measurements to the CSV field precision check.
        number = Decimal(value)
        if number < 1_000_000:
            return format(round(number, 12 if number >= 10000 else 9).normalize(), "f")
    if kind in ("n", "d", "str"):
        return value
    return ""


def _date(value, daily, epoch):
    """Some spreadsheets use Excel serial time, others contain local text."""
    if not re.fullmatch(r"\d{4,5}(?:\.\d{1,15})?", value):
        return value
    seconds = Decimal(value) * 86400
    whole = round(seconds)
    if abs(seconds - whole) > Decimal("0.001") or (daily and whole % 86400):
        return ""
    stamp = epoch + timedelta(seconds=whole)
    return stamp.strftime("%d/%m/%Y" if daily else "%d/%m/%Y %H:%M:%S")


def _table(archive, target, name, strings, epoch):
    # The export includes a cover, sometimes a chart or a separate production
    # sheet. Match a consumption heading and exact measurement labels together.
    context = [words(name)]
    columns = None
    prms = set()
    output = StringIO(newline="")
    writer = csv.writer(output, delimiter=";", lineterminator="\n")
    for number, row in enumerate(_elements(_xml(archive, target), "row"), 1):
        if number > MAX_ROWS:
            raise ValueError
        cells = {}
        for cell in row.findall("{*}c"):
            match = CELL.fullmatch(cell.get("r", ""))
            if not match or len(match[1]) > 1:
                continue
            column = match[1]
            if column in cells:
                raise ValueError
            value = _cell(cell, strings)
            if len(value) > 1024 or "\n" in value or "\r" in value:
                if columns and column in columns:
                    raise ValueError
                value = ""
            cells[column] = value
        if columns is None:
            if number > 64:
                return None
            labels = {k: words(v) for k, v in cells.items() if v}
            for first, label in labels.items():
                for kind, expected in enumerate(HEADERS):
                    if expected[0] != label:
                        continue
                    keys = tuple(chr(ord(first) + n) for n in range(len(expected)))
                    if tuple(labels.get(k) for k in keys) == expected:
                        columns = keys
                        daily = bool(kind)
                        break
                if columns:
                    break
            if not columns:
                context.extend(labels.values())
                for key, label in labels.items():
                    if re.search(r"\bprm\b", label):
                        ref = cells.get(chr(ord(key) + 1), "").strip()
                        if ref:
                            if not re.fullmatch("[0-9]{14}", ref):
                                raise ValueError
                            prms.add(ref)
                    if re.fullmatch("[0-9]{14}", label):
                        prms.add(label)
                continue
            if any(re.search(r"\b(production|inject\w*|index)\b", s) for s in context):
                return None
            if not any(re.search(r"\b(consommation|soutir\w*)\b", s) for s in context):
                return None
            if len(prms) > 1:
                raise ValueError
            if prms:
                writer.writerow(("Identifiant PRM", next(iter(prms))))
            writer.writerow(COLUMNS[int(daily)])
        else:
            values = [cells.get(k, "") for k in columns]
            if not any(values):
                continue
            if any("prm" in words(v).split() for v in cells.values()):
                raise ValueError
            times = [_date(v, daily, epoch) for v in values[:-1]]
            writer.writerow([*times, values[-1]])
            if output.tell() > MAX_CSV_BYTES:
                raise ValueError
    return output.getvalue().encode("utf-8") if columns else None


def _read(archive):
    infos = archive.infolist()
    if (len(infos) > 256 or len({i.filename for i in infos}) != len(infos)
            or sum(i.file_size for i in infos) > 48 * 1024 * 1024
            or any(i.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or i.flag_bits & 1
                   or i.filename.lower().endswith("vbaproject.bin") for i in infos)):
        raise ValueError
    workbook = ET.fromstring(_xml(archive, "xl/workbook.xml", 256 * 1024))
    props = workbook.find("{*}workbookPr")
    mac = props is not None and props.get("date1904") in ("true", "1")
    epoch = datetime(1904, 1, 1) if mac else datetime(1899, 12, 30)
    links = {}
    for rel in ET.fromstring(_xml(archive, "xl/_rels/workbook.xml.rels", 256 * 1024)):
        if rel.get("TargetMode") == "External" or not rel.get("Type", "").endswith("/worksheet"):
            continue
        target = rel.get("Target", "")
        if not re.fullmatch(r"(?:/xl/)?worksheets/sheet[0-9]+\.xml", target):
            raise ValueError
        links[rel.attrib["Id"]] = target[1:] if target.startswith("/") else "xl/" + target
    strings = []
    if "xl/sharedStrings.xml" in archive.namelist():
        for item in _elements(_xml(archive, "xl/sharedStrings.xml"), "si"):
            value = _text(item)
            if len(value) > 4096 or len(strings) > 150_000:
                raise ValueError
            strings.append(value)
    tables = []
    visited = set()
    for sheet in workbook.findall("{*}sheets/{*}sheet"):
        rid = sheet.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        if rid not in links:
            continue
        if rid in visited or len(visited) >= 12:
            raise ValueError
        visited.add(rid)
        table = _table(archive, links[rid], sheet.attrib["name"], strings, epoch)
        if table:
            tables.append(table)
    return tables


def xlsx_to_csv(data: bytes) -> bytes:
    try:
        if not data or len(data) > MAX_CSV_BYTES:
            raise ValueError
        with ZipFile(BytesIO(data)) as archive:
            tables = _read(archive)
        if not tables:
            raise ValueError
    except (ValueError, KeyError, IndexError, UnicodeError, LookupError, BadZipFile,
            RuntimeError, ZlibError, ET.ParseError, OSError, OverflowError):
        raise ValueError(INVALID) from None
    if len(tables) != 1:
        raise ValueError(MULTIPLE)
    return tables[0]
