"""The one CSV writer for people (06 10.6): BOM, semicolon, CRLF, formula protection."""

from __future__ import annotations

import pytest

from co2platform.platform.csvio import read_table, write_excel_csv


def test_bom_semicolon_crlf_and_quotes() -> None:
    content = write_excel_csv(("Name", "Wert"), [('Welle "D20"', "2,5"), ("a;b", "")])
    assert content.startswith(b"\xef\xbb\xbf")
    assert content.decode("utf-8-sig").split("\r\n") == [
        "Name;Wert",
        '"Welle ""D20""";2,5',
        '"a;b";',
        "",
    ]


@pytest.mark.parametrize("cell", ["=1+1", "+49", "-5", "@SUM", "\tx", "\uff1dx"])
def test_a_cell_that_starts_like_a_formula_gets_an_apostrophe(cell: str) -> None:
    content = write_excel_csv(("Name",), [(cell,)])
    assert content.decode("utf-8-sig").split("\r\n")[1].lstrip('"').startswith("'")


def test_the_written_file_reads_back() -> None:
    content = write_excel_csv(("Name", "Wert"), [("Schütz", "1,5")])
    table = read_table(
        content, columns=("name", "wert"), delimiters=";", max_bytes=1000, max_rows=10
    )
    assert [row.cells for row in table.rows] == [{"name": "Schütz", "wert": "1,5"}]
