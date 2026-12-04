"""Calendar return grids: code finds them and reads every cell; the model only says what they are.

A factsheet's track record is usually a grid with years down the side and Jan..Dec
across the top. A long one has hundreds of cells. Asking a model to copy each cell
with its own quote is slow, costs output tokens in proportion to the fund's age, and
on real factsheets it either ran out of output or returned only the latest year.

So this works like the CSV path. Code detects the grid in the parsed text and knows
every cell's year and month from its column. The model is told the grid exists and
answers three things about it: which fund and share class it belongs to, whether it is
net, gross or a benchmark, and its unit. Code then emits one candidate per cell, quoting
the row it came from, and the usual checks run on each.

Only the unambiguous layout is claimed: one row per year, months as columns. Anything
else (months down the side, several series per year) is left to the model as before.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .normalize import month_end, parse_number, to_canonical
from .parsing import ParsedDocument
from .validate import Candidate

_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_YTD = {"ytd", "year", "total", "fy", "annual", "full year", "year to date"}
_BLANK = {"", "-", "–", "—", "n/a", "na", "n.a.", ".."}
_YEAR = re.compile(r"^(19|20)\d{2}$")
_NUMBER = re.compile(r"^\(?[-+−–]?\d[\d.,]*\)?%?$")
TABLE_MARK = "[Tables on this page, blank cells kept]"


@dataclass
class GridRow:
    year: int
    months: dict[int, str]  # month number -> cell as printed
    ytd: str | None
    quote: str  # the row as it appears in the document text


@dataclass
class Grid:
    grid_id: str
    page: int
    header: str
    rows: list[GridRow] = field(default_factory=list)

    @property
    def cells(self) -> int:
        return sum(len(r.months) for r in self.rows)

    def describe(self) -> str:
        years = sorted(r.year for r in self.rows)
        return f"{self.grid_id}: page {self.page}, years {years[0]}-{years[-1]}, {self.cells} monthly cells. Header: {self.header}"


def _month_of(cell: str) -> int | None:
    c = re.sub(r"[^a-z]", "", cell.lower())
    for i, m in enumerate(_MONTHS, 1):
        if c[:3] == m and (len(c) == 3 or c in {"january", "february", "march", "april", "june", "july", "august",
                                               "sept", "september", "october", "november", "december"}):
            return i
    return None


def _header_columns(cells: list[str]) -> tuple[dict[int, int], int | None] | None:
    """Column index -> month, and the YTD column, if this row is a Jan..Dec header."""
    months = {i: m for i, c in enumerate(cells) if (m := _month_of(c))}
    if len(months) < 12 or sorted(months.values()) != list(range(1, 13)):
        return None
    ytd = next((i for i, c in enumerate(cells) if c.strip().lower().rstrip(".") in _YTD and i > max(months)), None)
    return months, ytd


def _from_table(lines: list[str], page: int) -> list[tuple[str, list[GridRow]]]:
    """Grids in one pipe-delimited table: column positions are exact because blank cells are kept."""
    out, cols, header, rows = [], None, "", []
    for line in lines + [""]:
        cells = [c.strip() for c in line.split("|")]
        hc = _header_columns(cells)
        if hc:
            if rows:
                out.append((header, rows))
            cols, header, rows = hc, line, []
            continue
        if cols and cells and _YEAR.match(cells[0]):
            months = {m: cells[i] for i, m in cols[0].items() if i < len(cells) and cells[i].lower() not in _BLANK
                      and _NUMBER.match(cells[i].replace(" ", ""))}
            ytd = cells[cols[1]] if cols[1] is not None and cols[1] < len(cells) and cells[cols[1]].lower() not in _BLANK else None
            if months:
                rows.append(GridRow(int(cells[0]), months, ytd, line))
        elif cols and not line.strip():
            if rows:
                out.append((header, rows))
            cols, rows = None, []
    return out


def _from_text(lines: list[str]) -> list[tuple[str, list[GridRow]]]:
    """Grids in plain text, for pages where no table was detected. Only rows whose columns are certain:
    a full year, or a part year at either end of the grid (the first year ends in December, the last starts in January)."""
    out = []
    for h, line in enumerate(lines):
        tokens = line.split()
        if sum(1 for t in tokens if _month_of(t)) < 12:
            continue
        has_ytd = tokens[-1].lower().rstrip(".") in _YTD
        raw = []
        for nxt in lines[h + 1:]:
            t = nxt.split()
            if not t or not _YEAR.match(t[0]) or not all(_NUMBER.match(x) or x.lower() in _BLANK for x in t[1:]) \
                    or not any(_NUMBER.match(x) for x in t[1:]):
                if raw:
                    break
                continue
            raw.append((int(t[0]), t[1:], nxt))
        years = [y for y, _, _ in raw]
        rows = []
        for year, nums, quote in raw:
            ytd = nums[-1] if has_ytd else None
            vals = nums[:-1] if has_ytd else nums
            if len(vals) == 12:
                months = dict(zip(range(1, 13), vals))
            elif year == max(years) and len(vals) < 12:
                months = dict(zip(range(1, len(vals) + 1), vals))
            elif year == min(years) and len(vals) < 12:
                months = dict(zip(range(13 - len(vals), 13), vals))
            else:
                continue
            # A printed placeholder ("n/a", "-") holds its column, so the cells around it stay aligned; it is not a value.
            months = {m: v for m, v in months.items() if v.lower() not in _BLANK}
            ytd = None if ytd is None or ytd.lower() in _BLANK else ytd
            rows.append(GridRow(year, months, ytd, quote))
        if rows:
            out.append((line, rows))
    return out


def find_grids(parsed: ParsedDocument) -> list[Grid]:
    """Every year-by-month return grid in a text PDF. A grid with a repeated year is ambiguous and is not claimed."""
    if parsed.kind != "pdf" or not parsed.has_text_layer:
        return []
    grids: list[Grid] = []
    for n, text in enumerate(parsed.pages, 1):
        plain, _, tables = text.partition(TABLE_MARK)
        found = _from_table(tables.splitlines(), n) if tables else []
        if not found:
            found = _from_text(plain.splitlines())
        for header, rows in found:
            years = [r.year for r in rows]
            if len(set(years)) != len(years):
                continue
            grids.append(Grid(f"G{len(grids) + 1}", n, header.strip(), rows))
    return grids


def grid_candidates(grid: Grid, fund_name: str, share_class: str | None, unit: str, assigned: bool = True) -> list[Candidate]:
    """One candidate per filled cell, quoting its row. The YTD column is dated at the row's last filled month."""
    cands = []

    def add(metric: str, year: int, month: int, cell: str, quote: str) -> None:
        raw = parse_number(cell)
        c = Candidate(
            fund_name=fund_name, share_class=share_class, metric=metric, period_end=month_end(year, month),
            value=None if raw is None else to_canonical(metric, raw, "percent" if "%" in cell else unit),
            value_as_printed=cell, raw_value=raw, source_quote=quote, page=grid.page,
        )
        if not assigned:
            c.check("grid_assigned", False, f"the model did not say which fund grid {grid.grid_id} belongs to; assumed the document's only fund")
        cands.append(c)

    for row in grid.rows:
        for month, cell in sorted(row.months.items()):
            add("monthly_return", row.year, month, cell, row.quote)
        if row.ytd is not None and _NUMBER.match(row.ytd.replace(" ", "")):
            add("ytd_return", row.year, max(row.months), row.ytd, row.quote)
    return cands
