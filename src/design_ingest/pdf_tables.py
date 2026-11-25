"""Table finding on top of pdfplumber's default "lines" strategy (used by parsers.pdf).

Layouts the default loses, all decided by drawn rules, never by how text is
positioned (text alignment would also pick up paragraphs and page footers):

* open last row - a row split across pages: the column rules go on below the last
  horizontal rule, the closing rule is missing. The table is closed where the
  column rules end.
* cell rules only - no vertical rules at all (datasheet "label | value" lists),
  but the horizontal rules are drawn cell by cell, so their ends give the columns.
  Used only on a page where the default finds no table. The first row gives the
  column names only when it is set in bold and the row below is not.
* merged header of a cross table - empty corner cell and a heading spanning
  several columns: the heading is repeated over the columns it covers.
* merged body cells - the value is to be repeated in every position the cell
  covers, so that each row can be read on its own. The positions stay None here
  and the values travel with the row (``Row.merged``): the caller puts them in
  after it has decided on the structure (split rows, section rows), so that a
  repeated value never changes those decisions.

In the final table ``""`` is a cell without text. ``None`` is a position with no
cell of its own and nothing repeated into it: the first row (apart from the
cross-table heading), a section or title row, or a place where no cell is drawn.
"""
from __future__ import annotations

_TOL = 2.0  # pt: two coordinates are the same rule
_MIN_ROW = 8.0  # pt: column rules must go on at least this far to hold a row
_MIN_CELL = 20.0  # pt: shorter segments are logos or glyph outlines, not cell rules
_MIN_RULES = 3  # rules with the same column ends that make a table
_MAX_ROW = 120.0  # pt: a larger gap between cell rules separates two tables


class Row(list):
    """A table row plus ``merged``: {column: value of the merged cell covering it}."""

    def __init__(self, cells=(), merged: dict[int, str] | None = None):
        super().__init__(cells)
        self.merged = merged or {}


def find(page) -> list[tuple[list[list], tuple, bool | None]]:
    """Tables of a page as ``(rows, bbox, bold_header)``.

    ``bold_header`` is None for a table of the default strategy; for a cell-rule
    table it says whether the first row is a bold header.
    """
    tables = page.find_tables()
    if not tables:
        return [(t.extract(), t.bbox, _bold_header(page, t)) for t in _cell_rule_tables(page)]
    closing = [line for t in tables if (line := _closing_line(page, t)) is not None]
    if closing:
        tables = page.find_tables({"explicit_horizontal_lines": closing})
    return [(_spread_header(t, _mark_merged(t, t.extract())), t.bbox, None) for t in tables]


def _h_line(x0: float, x1: float, y: float) -> dict:
    return {"object_type": "line", "x0": x0, "x1": x1, "top": y, "bottom": y,
            "doctop": y, "width": x1 - x0, "height": 0}


def _v_line(x: float, top: float, bottom: float) -> dict:
    return {"object_type": "line", "x0": x, "x1": x, "top": top, "bottom": bottom,
            "doctop": top, "width": 0, "height": bottom - top}


# ---------------------------------------------------------------------------
# open last row
# ---------------------------------------------------------------------------
def _closing_line(page, table) -> dict | None:
    """The missing bottom rule of a table whose column rules go on below it, or None.

    Every column boundary of the last row has to go on, all to the same height,
    and there has to be text in between.
    """
    x0, _, x1, bottom = table.bbox
    xs = {x for c in table.rows[-1].cells if c for x in (c[0], c[2])}
    ends = [_rule_end(page.vertical_edges, x, bottom) for x in xs]
    if not ends or min(ends) < bottom + _MIN_ROW or max(ends) - min(ends) > _TOL:
        return None
    end = min(ends)
    if not any(c["text"].strip() and bottom < c["top"] and c["bottom"] <= end + _TOL
               and x0 <= c["x0"] and c["x1"] <= x1 for c in page.chars):
        return None
    return _h_line(x0, x1, end)


def _rule_end(edges: list[dict], x: float, start: float) -> float:
    """How far down the vertical rule at ``x`` runs without a break from ``start``."""
    end = start
    for e in sorted((e for e in edges if abs(e["x0"] - x) <= _TOL), key=lambda e: e["top"]):
        if e["top"] <= end + _TOL:
            end = max(end, e["bottom"])
    return end


# ---------------------------------------------------------------------------
# tables drawn with cell-by-cell horizontal rules only
# ---------------------------------------------------------------------------
def _segmented_rules(edges: list[dict]) -> list[tuple[float, list[float]]]:
    """Horizontal rules made of two or more abutting segments: ``(y, segment ends)``."""
    chains: list[list[dict]] = []
    for e in sorted(edges, key=lambda e: (round(e["top"]), e["x0"])):
        if e["x1"] - e["x0"] < _MIN_CELL:
            continue
        last = chains[-1][-1] if chains else None
        if last and abs(e["top"] - last["top"]) <= 1 and abs(e["x0"] - last["x1"]) <= 1.5:
            chains[-1].append(e)
        else:
            chains.append([e])
    return [(c[0]["top"], [c[0]["x0"]] + [e["x1"] for e in c]) for c in chains if len(c) > 1]


def _cell_rule_tables(page) -> list:
    groups: list[tuple[list[float], list[float]]] = []  # (column ends, rule heights)
    for y, xs in sorted(_segmented_rules(page.horizontal_edges), key=lambda r: r[0]):
        for gx, ys in groups:
            if len(gx) == len(xs) and all(abs(a - b) <= _TOL for a, b in zip(gx, xs)) and y - ys[-1] <= _MAX_ROW:
                ys.append(y)
                break
        else:
            groups.append((xs, [y]))
    found = []
    for xs, ys in sorted(groups, key=lambda g: (g[1][0], g[0][0])):
        if len(ys) < _MIN_RULES:
            continue
        found.extend(page.find_tables({
            "vertical_strategy": "explicit",
            "horizontal_strategy": "explicit",
            "explicit_vertical_lines": [_v_line(x, ys[0], ys[-1]) for x in xs],
            "explicit_horizontal_lines": [_h_line(xs[0], xs[-1], y) for y in ys],
        }))
    return found


def _bold_header(page, table) -> bool:
    """True when the first row is all bold and the second is mostly not."""
    if len(table.rows) < 2:
        return False
    shares = []
    for row in table.rows[:2]:
        chars = [c for cell in row.cells if cell for c in page.within_bbox(cell).chars if c["text"].strip()]
        if not chars:
            return False
        shares.append(sum("bold" in c.get("fontname", "").lower() for c in chars) / len(chars))
    return shares[0] > 0.9 and shares[1] < 0.5


# ---------------------------------------------------------------------------
# merged body cells
# ---------------------------------------------------------------------------
def _mark_merged(table, rows: list[list]) -> list[list]:
    """Note for each body position covered by a merged cell the value of that cell.

    The first row is left alone (it decides the header). A row without any text of
    its own is left alone too, and so is a first-column cell stretched over a row
    that has no other text: that is a section or title row, and repeating it would
    turn it into data.
    """
    lefts = sorted({c[0] for c in table.cells})
    tops = sorted({c[1] for c in table.cells})
    if len(lefts) != len(rows[0]) or len(tops) != len(rows):
        return rows
    xs = [(a + b) / 2 for a, b in zip(lefts, lefts[1:] + [table.bbox[2]])]
    ys = [(a + b) / 2 for a, b in zip(tops, tops[1:] + [table.bbox[3]])]
    cells = [(c, rows[i][j]) for i, row in enumerate(table.rows) for j, c in enumerate(row.cells) if c]
    out = [Row(r) for r in rows]
    for i in range(1, len(rows)):
        own = [j for j, v in enumerate(rows[i]) if v and v.strip()]
        if not own:
            continue
        for j, value in enumerate(rows[i]):
            if value is not None:
                continue
            for (x0, top, x1, bottom), merged in cells:
                if x0 < xs[j] < x1 and top < ys[i] < bottom:
                    title = x0 <= lefts[0] + _TOL and top > ys[i - 1] and all(xs[k] < x1 for k in own)
                    if not title and merged:
                        out[i].merged[j] = merged
                    break
    return out


# ---------------------------------------------------------------------------
# merged header of a cross table
# ---------------------------------------------------------------------------
def _spread_header(table, rows: list[list]) -> list[list]:
    """Repeat a heading over the columns its merged cell covers.

    Only for a cross table (empty corner cell) with at least two different
    headings, so a title line across the whole table stays as it is.
    """
    if not rows or rows[0][:1] != [""] or None not in rows[0]:
        return rows
    if len({c.strip() for c in rows[0] if c and c.strip()}) < 2:
        return rows
    cells = table.rows[0].cells
    lefts = sorted({c[0] for c in table.cells})
    header = list(rows[0])
    for j, value in enumerate(header):
        if value is None and j and cells[j - 1] is not None and cells[j - 1][2] > lefts[j] + _TOL:
            k = j
            while k < len(header) and cells[k] is None and cells[j - 1][2] > lefts[k] + _TOL:
                header[k] = header[j - 1]
                k += 1
    return [header] + rows[1:]
