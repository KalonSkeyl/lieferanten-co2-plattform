"""CSV rules of 03 GR-10 in their order, number input of GR-02 and the error cap of GR-09."""

from __future__ import annotations

from decimal import Decimal

import pytest

from co2platform.platform import csvio, limits
from co2platform.platform.csvio import NumberError, parse_number, read_table

COLUMNS = ("a", "b")


def read(content: bytes, *, max_rows: int = 10, delimiters: str = ";,") -> csvio.CsvTable:
    return read_table(
        content, columns=COLUMNS, delimiters=delimiters, max_bytes=200, max_rows=max_rows
    )


def codes(table: csvio.CsvTable) -> list[str]:
    return [finding.code for finding in table.findings]


def test_a_good_file_gives_rows_with_file_lines() -> None:
    table = read(b'A ; b\r\n1;2\r\n\r\n;\r\n3;"x\ty"\r\n5;6\r\n')
    assert [(row.line, dict(row.cells)) for row in table.rows] == [
        (2, {"a": "1", "b": "2"}),
        (5, {"a": "3", "b": "x\ty"}),
        (6, {"a": "5", "b": "6"}),
    ]
    assert table.findings == ()


def test_a_line_break_in_a_quoted_cell_is_a_control_character_and_keeps_the_file_lines() -> None:
    table = read(b'a;b\r\n1;2\r\n3;"x\r\ny"\r\n5;6\r\n')
    assert [(row.line, dict(row.cells)) for row in table.rows] == [
        (2, {"a": "1", "b": "2"}),
        (5, {"a": "5", "b": "6"}),
    ]
    assert [(f.line, f.column, f.code, f.text) for f in table.findings] == [
        (3, "b", "VAL_TEXT_CONTROL_CHAR", "Unzulässiges Steuerzeichen im Text.")
    ]


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"", "CSV_EMPTY"),
        (b"  \r\n ", "CSV_EMPTY"),
        (b"\xff\xfea;b", "CSV_ENCODING"),
        (b"a;b\r\n1;\x81", "CSV_ENCODING"),
        (b"a;b\r\n1;\x00", "CSV_ENCODING"),
        ("a;b\r\n1;\ufeff".encode(), "CSV_ENCODING"),
        (b"a,b;c\r\n1;2", "CSV_DELIMITER"),
        (b"a b\r\n1", "CSV_DELIMITER"),
        (b'a;b\r\n1;"2\r\n', "CSV_QUOTE"),
        (b"a;a;b\r\n1;2;3", "CSV_HEADER_DUPLICATE"),
        (b"a;c\r\n1;2", "CSV_HEADER_MISSING_COLUMN"),
        (b"a;b\r\n;\r\n", "CSV_NO_DATA_ROWS"),
        (b"a;b\r\n" + b"1;2\r\n" * 80, "CSV_TOO_LARGE"),
        (b"a;b\r\n" + b"1;2\r\n" * 11, "CSV_TOO_LARGE"),
    ],
)
def test_file_errors_stop_the_check(content: bytes, code: str) -> None:
    table = read(content)
    assert table.rows == ()
    assert code in codes(table)


def test_quote_error_names_the_line_of_the_open_quote() -> None:
    table = read(b'a;b\r\n1;2\r\n3;"4\r\n')
    assert table.findings[-1].text == "Dateizeile 3: Ein Anführungszeichen wird nicht geschlossen."


def test_cp1252_is_read_with_a_hint() -> None:
    table = read("a;b\r\nMüller;2\r\n".encode("cp1252"))
    assert codes(table) == ["H_CSV_CP1252"]
    assert table.rows[0].cells["a"] == "Müller"


def test_comma_file_and_unknown_column() -> None:
    table = read(b"a,b,c\r\n1,2,3\r\n1,2\r\n")
    assert [row.cells for row in table.rows] == [{"a": "1", "b": "2"}]
    assert codes(table) == ["H_CSV_UNKNOWN_COLUMN", "CSV_COLUMN_COUNT"]
    assert table.errors[0].text == "Dateizeile 3 hat 2 Felder, erwartet sind 3."


def test_only_allowed_delimiters_count() -> None:
    assert codes(read(b"a,b\r\n1,2\r\n", delimiters=";")) == ["CSV_DELIMITER"]


@pytest.mark.parametrize(
    ("text", "scale", "expected"),
    [
        ("2,5", 3, Decimal("2.5")),
        ("0.5", 3, Decimal("0.5")),
        (" 7 ", 0, Decimal(7)),
        ("0", 2, Decimal(0)),
    ],
)
def test_numbers_of_gr_02(text: str, scale: int, expected: Decimal) -> None:
    assert parse_number(text, scale=scale, minimum=Decimal(0), maximum=Decimal(100)) == expected


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("410.000", "VAL_NUMBER_AMBIGUOUS"),
        ("1.000,5", "VAL_NUMBER_FORMAT"),
        ("-1", "VAL_NUMBER_FORMAT"),
        ("1e3", "VAL_NUMBER_FORMAT"),
        ("2,5 kg", "VAL_NUMBER_FORMAT"),
        ("100,001", "VAL_SCALE"),
        ("101", "VAL_RANGE"),
    ],
)
def test_number_errors_in_their_order(text: str, code: str) -> None:
    with pytest.raises(NumberError) as caught:
        parse_number(text, scale=2, minimum=Decimal(0), maximum=Decimal(100))
    assert caught.value.code == code


def test_ambiguous_text_names_both_readings() -> None:
    with pytest.raises(NumberError) as caught:
        parse_number("410.000", scale=3, minimum=Decimal(0), maximum=Decimal(10**6))
    assert "Meinen Sie 410000 oder 410,000?" in caught.value.text


def test_scale_one_is_singular() -> None:
    with pytest.raises(NumberError) as caught:
        parse_number("1,25", scale=1, minimum=Decimal(0), maximum=Decimal(10))
    assert caught.value.text == "Höchstens 1 Nachkommastelle."


def test_report_is_capped_with_a_last_line() -> None:
    errors = [csvio.finding("CSV_COLUMN_COUNT", line=n, n=n, x=1, y=2) for n in range(1, 1003)]
    capped = csvio.capped(errors)
    assert len(capped) == limits.IMPORT_MAX_VIOLATIONS + 1
    assert capped[-1].text == (
        "Prüfung nach 1 000 Fehlern abgebrochen; beheben Sie diese und laden Sie erneut hoch."
    )


def test_long_values_are_cut_to_fifty_characters() -> None:
    shown = csvio.finding("VAL_REQUIRED", value="x" * 60, label="a").value
    assert shown == "x" * 50 + "\u2026"


@pytest.mark.parametrize("cell", ["a\x07b", "a\x1bb", "a\x7fb", "a\x85b", "a\x0bb"])
def test_ak_471_control_characters_in_a_text_cell_are_errors(cell: str) -> None:
    table = read(f"a;b\r\n1;2\r\n{cell};4\r\n".encode())
    assert [(row.line, row.cells["a"]) for row in table.rows] == [(2, "1")]
    assert [(f.line, f.column, f.code) for f in table.findings if not f.is_hint] == [
        (3, "a", "VAL_TEXT_CONTROL_CHAR")
    ]


def test_every_cell_of_a_row_with_control_characters_gets_its_own_finding() -> None:
    table = read(b"a;b\r\nx\x07;y\x08\r\n")
    assert [(f.column, f.code) for f in table.findings] == [
        ("a", "VAL_TEXT_CONTROL_CHAR"),
        ("b", "VAL_TEXT_CONTROL_CHAR"),
    ]


def test_has_control_character_allows_only_the_tab_and_what_the_caller_names() -> None:
    assert not csvio.has_control_character("Spalte\tzwei")
    assert csvio.has_control_character("Zeile\nzwei")
    assert csvio.has_control_character("a\x00b")
    assert not csvio.has_control_character("Zeile\nzwei", allow="\t\n")
    assert csvio.has_control_character("a\rb", allow="\t\n")


@pytest.mark.parametrize("content", [b"\xef\xbb\xbf", b"\xef\xbb\xbf \r\n  "])
def test_r6a_02_a_file_of_only_a_bom_is_empty(content: bytes) -> None:
    table = read(content)
    assert table.rows == ()
    assert codes(table) == ["CSV_EMPTY"]


def test_r6a_02_nul_in_the_cp1252_text_is_refused() -> None:
    table = read(b"a;b\r\n1;\xe4\x00")
    assert table.rows == ()
    assert codes(table) == ["CSV_ENCODING"]


def test_gr_10_11_an_absent_optional_column_is_a_hint_and_not_in_the_cells() -> None:
    table = read_table(
        b"a;b\r\n1;2\r\n",
        columns=("a", "b", "c"),
        optional=("c",),
        delimiters=";",
        max_bytes=200,
        max_rows=5,
    )
    assert [dict(row.cells) for row in table.rows] == [{"a": "1", "b": "2"}]
    assert codes(table) == ["H_CSV_OPTIONAL_COLUMN_ABSENT"]
    assert (
        table.findings[0].text == "Spalte \u201ac' fehlt; gespeicherte Werte bleiben unverändert."
    )


def test_a_missing_required_column_stays_an_error_next_to_optional_ones() -> None:
    table = read_table(
        b"b;c\r\n1;2\r\n",
        columns=("a", "b", "c"),
        optional=("c",),
        delimiters=";",
        max_bytes=200,
        max_rows=5,
    )
    assert codes(table) == ["CSV_HEADER_MISSING_COLUMN"]
