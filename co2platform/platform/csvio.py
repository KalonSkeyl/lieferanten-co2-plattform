"""CSV reading of 03 GR-10 and number input of GR-02 (06 10.3); shared by every file import.

read_table checks the file in the order of GR-10 and stops at the first file error (rows 1-4,
the header); row errors are collected. Cell values stay text; the importing module checks them
with parse_number and its own rules. write_excel_csv is the one writer of CSV for people (06
10.6).
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from co2platform.platform import limits

csv.field_size_limit(limits.CSV_FIELD_MAX_CHARS)

VALUE_SHOWN_MAX: Final = 50
CP1252_UNDEFINED: Final = frozenset({0x81, 0x8D, 0x8F, 0x90, 0x9D})
UTF16_MARKS: Final = (b"\xff\xfe", b"\xfe\xff")
# 06 10.6 formula protection: a cell starting with one of these gets a leading apostrophe.
FORMULA_START: Final = frozenset("=+-@\t\r\n\uff1d\uff0b\uff0d\uff20")
TEXTS: Final[Mapping[str, str]] = {
    "CSV_EMPTY": "Die Datei ist leer.",
    "CSV_ENCODING": (
        "Die Datei hat einen unbekannten Zeichensatz. Speichern Sie sie als \u201aCSV UTF-8'."
    ),
    "H_CSV_CP1252": "Datei als Windows-1252 gelesen. Prüfen Sie die Umlaute in der Vorschau.",
    "CSV_DELIMITER": (
        "Spalten müssen durch Semikolon getrennt sein. Speichern Sie die Datei als"
        " \u201aCSV UTF-8 (durch Trennzeichen getrennt)'."
    ),
    "CSV_QUOTE": "Dateizeile {n}: Ein Anführungszeichen wird nicht geschlossen.",
    "CSV_HEADER_MISSING_COLUMN": "Die Spalte \u201a{name}' fehlt.",
    "CSV_HEADER_DUPLICATE": "Die Spalte \u201a{name}' kommt zweimal vor.",
    "H_CSV_UNKNOWN_COLUMN": "Spalte \u201a{name}' ist unbekannt und wird ignoriert.",
    "H_CSV_OPTIONAL_COLUMN_ABSENT": (
        "Spalte \u201a{name}' fehlt; gespeicherte Werte bleiben unverändert."
    ),
    "CSV_NO_DATA_ROWS": "Die Datei enthält nur die Kopfzeile und keine Daten.",
    "CSV_COLUMN_COUNT": "Dateizeile {n} hat {x} Felder, erwartet sind {y}.",
    "CSV_TOO_LARGE": (
        "Die Datei ist größer als {limit} oder hat mehr als {rows} Datenzeilen. Teilen Sie sie"
        " auf mehrere Dateien auf."
    ),
    "CSV_ERROR_LIMIT": (
        "Prüfung nach {n} Fehlern abgebrochen; beheben Sie diese und laden Sie erneut hoch."
    ),
    "VAL_REQUIRED": "Füllen Sie \u201a{label}' aus.",
    "VAL_TEXT_CONTROL_CHAR": "Unzulässiges Steuerzeichen im Text.",
    "VAL_TEXT_LENGTH": "{label}: Geben Sie zwischen {min} und {max} Zeichen ein.",
    "VAL_ENUM": "Erlaubt sind: {choices}.",
    "VAL_YEAR": "{label}: Geben Sie ein Jahr zwischen {min} und {max} ein.",
    "VAL_DATE": (
        "{label}: Geben Sie ein Datum im Format TT.MM.JJJJ zwischen dem {min} und dem {max} ein."
    ),
    "VAL_NUMBER_AMBIGUOUS": (
        "Die Eingabe \u201a{value}' ist nicht eindeutig. Meinen Sie {whole} oder {decimal}?"
        " Schreiben Sie Zahlen ohne Tausenderpunkt und Dezimalstellen mit Komma."
    ),
    "VAL_NUMBER_FORMAT": (
        "Geben Sie nur eine Zahl ein, ohne Einheit und ohne Tausenderpunkt, Dezimalstellen mit"
        " Komma, zum Beispiel 1250,5."
    ),
    "VAL_SCALE": "Höchstens {n} Nachkommastellen.",
    "VAL_SCALE_ONE": "Höchstens 1 Nachkommastelle.",
    "VAL_RANGE": "Der Wert muss zwischen {min} und {max} liegen.",
}
AMBIGUOUS: Final = re.compile(r"[0-9]{1,3}(\.[0-9]{3})+")
NUMBER: Final = re.compile(r"[0-9]+([,.][0-9]+)?")


@dataclass(frozen=True, slots=True)
class Finding:
    """One line of the report of GR-11; line 0 and an empty column mean the whole file."""

    line: int
    column: str
    value: str
    code: str
    text: str

    @property
    def is_hint(self) -> bool:
        return self.code.startswith("H_")


@dataclass(frozen=True, slots=True)
class CsvRow:
    line: int
    cells: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class CsvTable:
    rows: tuple[CsvRow, ...]
    findings: tuple[Finding, ...]

    @property
    def errors(self) -> tuple[Finding, ...]:
        return tuple(finding for finding in self.findings if not finding.is_hint)


def finding(
    code: str,
    *,
    line: int = 0,
    column: str = "",
    value: str = "",
    texts: Mapping[str, str] = TEXTS,
    **params: object,
) -> Finding:
    """A finding with the text of its code; the read value is cut to 50 characters (GR-11)."""
    shown = value if len(value) <= VALUE_SHOWN_MAX else value[:VALUE_SHOWN_MAX] + "\u2026"
    return Finding(line, column, shown, code, texts[code].format(**params))


def has_control_character(text: str, *, allow: str = "\t") -> bool:
    """GR-10 Nr. 10: control characters (category Cc, also line breaks and NUL) except the tab;
    a caller with a multi-line field names its extra characters in `allow`."""
    return any(unicodedata.category(char) == "Cc" and char not in allow for char in text)


def capped(findings: Sequence[Finding]) -> list[Finding]:
    """At most IMPORT_MAX_VIOLATIONS errors, then the line CSV_ERROR_LIMIT (GR-09)."""
    errors = [f for f in findings if not f.is_hint]
    if len(errors) <= limits.IMPORT_MAX_VIOLATIONS:
        return sorted(findings, key=lambda f: (f.line, f.column))
    kept = sorted(errors, key=lambda f: (f.line, f.column))[: limits.IMPORT_MAX_VIOLATIONS]
    hints = [f for f in findings if f.is_hint]
    limit = finding("CSV_ERROR_LIMIT", n=f"{limits.IMPORT_MAX_VIOLATIONS:,}".replace(",", " "))
    return [*sorted(hints, key=lambda f: (f.line, f.column)), *kept, limit]


def _decode(content: bytes) -> tuple[str, list[Finding]] | Finding:
    if not content.strip():
        return finding("CSV_EMPTY")
    if content.startswith(UTF16_MARKS):
        return finding("CSV_ENCODING")
    hints: list[Finding] = []
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        if CP1252_UNDEFINED.intersection(content):
            return finding("CSV_ENCODING")
        text = content.decode("cp1252")
        hints = [finding("H_CSV_CP1252")]
    if "\ufeff" in text or "\x00" in text:  # NUL would be refused by the jsonb report
        return finding("CSV_ENCODING")
    if not text.strip():  # a file of only a BOM and blanks
        return finding("CSV_EMPTY")
    return text, hints


def _delimiter(header: str, allowed: str) -> str | None:
    outside = "".join(part for index, part in enumerate(header.split('"')) if index % 2 == 0)
    found = [mark for mark in allowed if mark in outside]
    return found[0] if len(found) == 1 else None


def read_table(
    content: bytes,
    *,
    columns: Sequence[str],
    delimiters: str,
    max_bytes: int,
    max_rows: int,
    optional: Sequence[str] = (),
) -> CsvTable:
    """Rows keyed by the known columns (lower case, trimmed); a file error leaves no rows.

    A column in `optional` may be absent from the header (GR-10 Nr. 11): a hint, and its rows
    carry no cell for it, so the caller keeps the stored values."""
    too_large = finding("CSV_TOO_LARGE", limit=f"{max_bytes // 1_000_000} MB", rows=max_rows)
    if len(content) > max_bytes:
        return CsvTable((), (too_large,))
    decoded = _decode(content)
    if isinstance(decoded, Finding):
        return CsvTable((), (decoded,))
    text, hints = decoded
    delimiter = _delimiter(text.splitlines()[0], delimiters)
    if delimiter is None:
        return CsvTable((), (*hints, finding("CSV_DELIMITER", line=1)))
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    records: list[tuple[int, list[str]]] = []
    start = 1
    try:
        for record in reader:
            records.append((start, record))
            start = reader.line_num + 1
    except csv.Error:
        return CsvTable((), (*hints, finding("CSV_QUOTE", line=start, n=start)))
    header = [name.strip().lower() for name in records[0][1]]
    problems = [
        finding("CSV_HEADER_DUPLICATE", line=1, column=name, name=name)
        for index, name in enumerate(header)
        if name in header[:index]
    ] + [
        finding("CSV_HEADER_MISSING_COLUMN", line=1, column=name, name=name)
        for name in columns
        if name not in header and name not in optional
    ]
    if problems:
        return CsvTable((), (*hints, *problems))
    hints += [
        finding("H_CSV_OPTIONAL_COLUMN_ABSENT", line=1, column=name, name=name)
        for name in columns
        if name not in header
    ]
    columns = [name for name in columns if name in header]
    hints += [
        finding("H_CSV_UNKNOWN_COLUMN", line=1, column=name, name=name)
        for name in header
        if name not in columns
    ]
    data = [(line, cells) for line, cells in records[1:] if any(cell.strip() for cell in cells)]
    if not data:
        return CsvTable((), (*hints, finding("CSV_NO_DATA_ROWS")))
    if len(data) > max_rows:
        return CsvTable((), (*hints, too_large))
    rows: list[CsvRow] = []
    errors: list[Finding] = []
    for line, cells in data:
        if len(cells) != len(header):
            errors.append(
                finding("CSV_COLUMN_COUNT", line=line, n=line, x=len(cells), y=len(header))
            )
            continue
        known = {name: cell.strip() for name, cell in zip(header, cells, strict=True)}
        wrong = [name for name in columns if has_control_character(known[name])]
        if wrong:
            errors.extend(
                finding("VAL_TEXT_CONTROL_CHAR", line=line, column=name, value=known[name])
                for name in wrong
            )
            continue
        rows.append(CsvRow(line, {name: known[name] for name in columns}))
    return CsvTable(tuple(rows), (*hints, *errors))


class NumberError(ValueError):
    def __init__(self, code: str, text: str) -> None:
        super().__init__(code)
        self.code = code
        self.text = text


def _plain(value: Decimal) -> str:
    return format(value, "f").replace(".", ",")


def parse_number(text: str, *, scale: int | None, minimum: Decimal, maximum: Decimal) -> Decimal:
    """GR-02: ambiguous thousands, then the form, then scale, then range; never rounds."""
    value = text.strip()
    if AMBIGUOUS.fullmatch(value):
        whole = value.replace(".", "")
        decimal = value.replace(".", ",", 1).replace(".", "")
        raise NumberError(
            "VAL_NUMBER_AMBIGUOUS",
            TEXTS["VAL_NUMBER_AMBIGUOUS"].format(value=value, whole=whole, decimal=decimal),
        )
    if not NUMBER.fullmatch(value):
        raise NumberError("VAL_NUMBER_FORMAT", TEXTS["VAL_NUMBER_FORMAT"])
    number = Decimal(value.replace(",", "."))
    places = -int(number.as_tuple().exponent)
    if scale is not None and places > scale:
        key = "VAL_SCALE_ONE" if scale == 1 else "VAL_SCALE"
        raise NumberError("VAL_SCALE", TEXTS[key].format(n=scale))
    if not minimum <= number <= maximum:
        raise NumberError(
            "VAL_RANGE", TEXTS["VAL_RANGE"].format(min=_plain(minimum), max=_plain(maximum))
        )
    return number


def protect(cell: str) -> str:
    """The cell as `write_excel_csv` writes it; readers of cells that came from user text compare
    against both the cell and `protect(cell)`."""
    return "'" + cell if cell[:1] in FORMULA_START else cell


def write_excel_csv(columns: Sequence[str], rows: Iterable[Sequence[str]]) -> bytes:
    """06 10.6: UTF-8 with BOM, semicolon, CRLF; every cell is text and a cell that starts like a
    formula gets a leading apostrophe (https://owasp.org/www-community/attacks/CSV_Injection)."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(columns)
    writer.writerows([protect(cell) for cell in row] for row in rows)
    return ("\ufeff" + out.getvalue()).encode("utf-8")
