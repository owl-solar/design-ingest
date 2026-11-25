"""Table layouts the default pdfplumber strategy loses, on generated pages."""
import pytest

pytest.importorskip("reportlab")
from reportlab.pdfgen import canvas  # noqa: E402

from design_ingest import ingest  # noqa: E402

H = 800  # page height; the helpers below take y from the top, as pdfplumber does


def _make(path, draw):
    c = canvas.Canvas(str(path), pagesize=(600, H))
    draw(c)
    c.save()
    return ingest(path, use_cache=False)


def _text(c, x, top, s, bold=False):
    c.setFont("Helvetica-Bold" if bold else "Helvetica", 10)
    c.drawString(x, H - top, s)


def _hline(c, x0, x1, top):
    c.line(x0, H - top, x1, H - top)


def _vline(c, x, top, bottom):
    c.line(x, H - top, x, H - bottom)


def _open_table(c, rules_down_to):
    """Header and one closed row; the last row has no rule under it."""
    for y in (60, 80, 110):
        _hline(c, 40, 560, y)
    for x in (40, 100, 560):
        _vline(c, x, 60, rules_down_to)
    for x, top, s in ((45, 74, "Item"), (105, 74, "Description"), (45, 94, "1.1"), (105, 94, "First row"),
                      (45, 126, "1.2"), (105, 126, "Row split over pages")):
        _text(c, x, top, s)
    _text(c, 40, 190, "Page footer 7")


def test_last_row_without_closing_rule_stays_in_table(tmp_path):
    doc = _make(tmp_path / "open.pdf", lambda c: _open_table(c, rules_down_to=170))
    assert doc.tables[0].rows == [["1.1", "First row"], ["1.2", "Row split over pages"]]
    text = " ".join(c.text for c in doc.chunks if c.kind == "text")
    assert "split over pages" not in text and "Page footer 7" in text


def test_text_below_a_closed_table_is_not_a_row(tmp_path):
    doc = _make(tmp_path / "closed.pdf", lambda c: _open_table(c, rules_down_to=110))
    assert doc.tables[0].rows == [["1.1", "First row"]]


def test_value_list_with_cell_rules_only(tmp_path):
    def draw(c):
        for x in (40, 320):  # two lists side by side
            for y in (100, 130, 160, 190):
                _hline(c, x, x + 100, y)
                _hline(c, x + 100, x + 240, y)
        for x, side in ((40, "L"), (320, "R")):
            for n, top in enumerate((118, 148, 178)):
                _text(c, x + 2, top, f"{side} label {n}")
                _text(c, x + 102, top, f"{side} value {n}")

    doc = _make(tmp_path / "list.pdf", draw)
    assert [t.columns for t in doc.tables] == [[], []]
    assert doc.tables[0].rows == [[f"L label {n}", f"L value {n}"] for n in range(3)]
    assert doc.tables[1].rows == [[f"R label {n}", f"R value {n}"] for n in range(3)]


def test_bold_first_row_of_a_cell_rule_table_is_its_header(tmp_path):
    def draw(c):
        for y in (100, 130, 160, 190):
            _hline(c, 40, 140, y)
            _hline(c, 140, 400, y)
        for top, row, bold in ((118, ("No.", "Meaning"), True), (148, ("1", "one"), False), (178, ("2", "two"), False)):
            for x, s in zip((42, 142), row):
                _text(c, x, top, s, bold=bold)

    t = _make(tmp_path / "head.pdf", draw).tables[0]
    assert t.columns == ["No.", "Meaning"] and t.rows == [["1", "one"], ["2", "two"]]


def test_plain_horizontal_rules_are_not_a_table(tmp_path):
    def draw(c):
        for y in (100, 130, 160, 190):
            _hline(c, 40, 560, y)
            _text(c, 45, y + 18, "Ordinary paragraph under a divider")

    assert _make(tmp_path / "rules.pdf", draw).tables == []


def _cross_table(c, headings):
    """4 columns; the second heading of ``headings`` spans the last two."""
    for y in (60, 80, 100, 120):
        _hline(c, 40, 560, y)
    for x in (40, 140, 280, 560):
        _vline(c, x, 60, 120)
    _vline(c, 420, 80, 120)
    for x, s in zip((145, 285), headings):
        _text(c, x, 74, s, bold=True)
    for top, row in ((94, ("Mode", "a", "b", "c")), (114, ("Limit", "1", "2", "3"))):
        for x, s in zip((45, 145, 285, 425), row):
            _text(c, x, top, s)


def test_merged_heading_of_cross_table_names_all_columns(tmp_path):
    doc = _make(tmp_path / "cross.pdf", lambda c: _cross_table(c, ("Case A", "Case B")))
    t = doc.tables[0]
    assert t.columns == ["", "Case A", "Case B", "Case B"]
    assert t.rows == [["Mode", "a", "b", "c"], ["Limit", "1", "2", "3"]]


def test_single_heading_is_not_repeated(tmp_path):
    def draw(c):
        for y in (60, 80, 100, 120):
            _hline(c, 40, 560, y)
        for x in (40, 140, 560):
            _vline(c, x, 60, 120)
        _vline(c, 420, 80, 120)
        _text(c, 145, 74, "Title only", bold=True)
        for top in (94, 114):
            for x, s in zip((45, 145, 425), ("k", "1", "2")):
                _text(c, x, top, s)

    t = _make(tmp_path / "title.pdf", draw).tables[0]
    assert t.columns == [] and t.rows[0] == ["", "Title only", None]


def test_tail_of_a_split_row_is_not_cut_into_lines():
    from design_ingest.parsers.pdf import _table_from_rows

    tail = "\n".join(["first line", "second line"])
    t = _table_from_rows([["Item", "Name", "Text"], ["", "", tail], ["2", "B", "x"]], 1)
    assert t.rows[0] == ["", "", "first line second line"]


def _grid(c, rows, hlines, vlines):
    """Lines as (x0, x1, top) and (x, top, bottom); ``rows`` as (top, {x: text})."""
    for x0, x1, top in hlines:
        _hline(c, x0, x1, top)
    for x, top, bottom in vlines:
        _vline(c, x, top, bottom)
    for top, cells in rows:
        for x, s in cells.items():
            _text(c, x, top, s)


def test_merged_body_cells_are_repeated_down_and_across(tmp_path):
    def draw(c):
        _grid(
            c,
            [(74, {45: "Group", 145: "Name", 285: "Min", 425: "Max"}),
             (94, {45: "G1", 145: "a", 285: "1", 425: "2"}),
             (114, {145: "b", 285: "same for both"})],
            [(40, 560, 60), (40, 560, 80), (140, 560, 100), (40, 560, 120)],
            [(40, 60, 120), (140, 60, 120), (280, 60, 120), (420, 60, 100), (560, 60, 120)],
        )

    t = _make(tmp_path / "merged.pdf", draw).tables[0]
    assert t.rows == [["G1", "a", "1", "2"], ["G1", "b", "same for both", "same for both"]]


def test_empty_cell_stays_empty_and_section_row_is_not_repeated(tmp_path):
    def draw(c):
        _grid(
            c,
            [(74, {45: "Item", 145: "Value", 425: "Note"}),
             (94, {45: "Input"}),
             (114, {45: "Voltage", 145: "10"}),
             (134, {45: "Current", 145: "5", 425: "x"})],
            [(40, 560, y) for y in (60, 80, 100, 120, 140)],
            [(40, 60, 140), (560, 60, 140)] + [(x, a, b) for x in (140, 420) for a, b in ((60, 80), (100, 140))],
        )

    t = _make(tmp_path / "section.pdf", draw).tables[0]
    assert t.rows == [["Input > Voltage", "10", ""], ["Input > Current", "5", "x"]]


def test_repeated_values_do_not_change_the_structure():
    from design_ingest.parsers.pdf import _table_from_rows
    from design_ingest.pdf_tables import Row

    stacked = chr(10).join(["a", "b"])
    rows = [["K", "A", "B"], Row([stacked, stacked, None], {2: "shared"}), ["x", "1", "2"]]
    t = _table_from_rows(rows, 1)
    assert t.rows == [["a", "a", "shared"], ["b", "b", "shared"], ["x", "1", "2"]]
