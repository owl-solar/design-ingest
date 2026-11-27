"""Pages whose words stand closer than the default tolerance, on generated PDFs."""
import pytest

from design_ingest import find_values, ingest

pytest.importorskip("reportlab")

LINES = [["Rated", "AC", "voltage", "690", "V"], ["Weight", "42500", "kg"],
         ["Nominal", "capacity", "of", "this", "invented", "unit"],
         ["Every", "word", "here", "is", "drawn", "on", "its", "own"]]


def _tight_pdf(path, gap=2.0):
    """Words drawn one by one, ``gap`` points apart, with no space characters."""
    from reportlab.pdfgen import canvas

    page = canvas.Canvas(str(path))
    x0, x1, x2, y = 60, 300, 460, 700
    for row, words in enumerate([["Name", "Value"], ["Rated", "AC", "voltage", "690", "V"]]):
        for left, part in ((x0, words[:-2] or words[:1]), (x1, words[-2:] if row else words[1:])):
            x = left + 4
            for word in part:
                page.drawString(x, y - 20 * row + 6, word)
                x += page.stringWidth(word) + gap
    for edge in (y + 20, y, y - 20):
        page.line(x0, edge, x2, edge)
    for edge in (x0, x1, x2):
        page.line(edge, y + 20, edge, y - 20)
    for number, words in enumerate(LINES):
        x = 60
        for word in words:
            page.drawString(x, 600 - 20 * number, word)
            x += page.stringWidth(word) + gap
    page.save()


def test_words_set_tightly_are_separated(tmp_path):
    _tight_pdf(tmp_path / "tight.pdf")
    result = ingest(tmp_path / "tight.pdf", use_cache=False)
    text = " ".join(chunk.text for chunk in result.chunks)
    assert "Weight 42500 kg" in text
    [table] = result.tables
    assert ["Rated AC voltage", "690 V"] in table.rows


def test_values_of_a_tight_page(tmp_path):
    _tight_pdf(tmp_path / "tight.pdf")
    found = {(v["key"], v["raw"], v["unit"]) for v in find_values(tmp_path / "tight.pdf")}
    assert ("container_ac_voltage", "690", "V") in found
    assert ("container_weight", "42500", "kg") in found


def test_a_contents_line_gives_no_value(tmp_path):
    (tmp_path / "a.txt").write_text("5.7 Ethernet Port Connection..........65\n"
                                    "Ethernet Port Connection . . . . . . 7\n", encoding="utf-8")
    assert find_values(tmp_path / "a.txt") == []


def test_rows_of_different_widths_from_cell_rules(tmp_path):
    """No vertical lines; the rules are drawn cell by cell and the cells change per row."""
    from reportlab.pdfgen import canvas

    page = canvas.Canvas(str(tmp_path / "span.pdf"))
    rows = [[(60, "Product"), (180, "AB-1"), (320, "AB-2")],
            [(60, "Capacity"), (180, "5000 kWh")],
            [(60, "Power"), (180, "210 kVA"), (320, "105 kVA")],
            [(60, "Isolation"), (180, "none")]]
    widths = [[60, 180, 320, 460], [60, 180, 460], [60, 180, 320, 460], [60, 180, 460]]
    # the rule above a row is cut as that row is; where rows differ, two rules lie together
    y = 700
    for row, ends in zip(rows, widths):
        for edge in (y, y - 24):
            for left, right in zip(ends, ends[1:]):
                page.line(left, edge, right, edge)
        for x, word in row:
            page.drawString(x + 4, y - 16, word)
        y -= 25
    # a note of the whole width, then the same table again
    page.line(60, y, 180, y)
    page.line(180, y, 460, y)
    page.drawString(64, y - 16, "The values are for reference only, see the actual project.")
    y -= 25
    for row, ends in zip(rows[:2], widths[:2]):
        for edge in (y, y - 24):
            for left, right in zip(ends, ends[1:]):
                page.line(left, edge, right, edge)
        for x, word in row:
            page.drawString(x + 4, y - 16, word)
        y -= 25
    page.save()

    result = ingest(tmp_path / "span.pdf", use_cache=False)
    table, second = result.tables
    assert not any("reference only" in str(row) for row in table.rows + second.rows)
    assert any("reference only" in chunk.text for chunk in result.chunks if chunk.kind == "text")
    filled = [[cell for cell in row if cell] for row in [table.columns, *table.rows] if row]
    assert filled == [["Product", "AB-1", "AB-2"], ["Capacity", "5000 kWh"],
                      ["Power", "210 kVA", "105 kVA"], ["Isolation", "none"]]
