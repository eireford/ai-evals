"""The oracle for the EPC suite: what the EPC data tool's pages show, read straight from its warehouse.

A copy of the site's read model (epc-data-tool/web/src/lib/server/data.ts: aggregate, toPoint and groupValues'
complementary suppression) and its formatting (web/src/lib/format.ts), with the default settings a fresh instance
uses (small_n 10, extremes masked under 30 students). The suite asks the assistant a question and checks the answer
against these values, so no expected number is typed by hand.

The warehouse is not in git (178 MB). EPC_WAREHOUSE points at it; the default is the sibling checkout's copy, which
is the file uploaded to the hosted sites. The suite skips its number checks when the file is missing.
"""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from functools import cache
from pathlib import Path

SMALL_N = 10
MASK_UNDER = 30
PAIRS = [("frl", "not_frl"), ("el", "not_el"), ("sped", "not_sped"), ("female", "male"), ("homeless", "not_homeless"),
         ("migrant", "not_migrant"), ("slife", "not_slife"), ("military", "not_military")]

WAREHOUSE = Path(os.environ.get("EPC_WAREHOUSE")
                 or Path(__file__).resolve().parents[2] / "epc-data-tool" / "data" / "warehouse" / "epc.sqlite")


def available() -> bool:
    return WAREHOUSE.exists()


@cache
def db() -> sqlite3.Connection:
    return sqlite3.connect(f"file:{WAREHOUSE}?mode=ro", uri=True, check_same_thread=False)


@dataclass(frozen=True)
class Point:
    year: int
    value: float | None  # 0-1; None when hidden
    students: float | None
    display: str | None = None  # 'low' (under 5%) or 'high' (over 95%) when masked

    @property
    def shown(self) -> str:
        """The value as the page shows it: "62.4%", "under 5%", "over 95%" or "—"."""
        if self.value is None:
            return "—"
        if self.display == "low":
            return "under 5%"
        if self.display == "high":
            return "over 95%"
        return f"{self.value * 100:.1f}%"


def members(slug: str) -> list[str]:
    return [r[0] for r in db().execute("SELECT geo_id FROM community_geo WHERE community_slug=?", (slug,))]


def series(indicator: str, geo_ids: list[str], grp: str = "all") -> dict[int, Point]:
    """Percent measures only (the suite asks about rates)."""
    ph = ",".join("?" * len(geo_ids))
    rows = db().execute(
        f"""SELECT year, SUM(CASE WHEN ok THEN numerator END), SUM(CASE WHEN ok THEN denominator END)
            FROM (SELECT *, suppressed=0 AND flag IS NULL AS ok FROM fact WHERE indicator=? AND grp=? AND geo_id IN ({ph}))
            GROUP BY year ORDER BY year""",
        (indicator, grp, *geo_ids),
    )
    out = {}
    for year, n, d in rows:
        if n is None or d is None or d < SMALL_N:
            out[year] = Point(year, None, None)
            continue
        v = n / d
        display = ("low" if v <= 0.05 else "high" if v >= 0.95 else None) if d < MASK_UNDER else None
        out[year] = Point(year, v, d, display)
    return out


def community(indicator: str, slug: str, grp: str = "all") -> dict[int, Point]:
    return series(indicator, members(slug), grp)


def state(indicator: str, grp: str = "all") -> dict[int, Point]:
    return series(indicator, ["state"], grp)


def latest_year(indicator: str) -> int:
    return db().execute("SELECT MAX(year) FROM fact WHERE indicator=? AND geo_id='state'", (indicator,)).fetchone()[0]


def groups(indicator: str, slug: str, year: int) -> dict[str, Point]:
    """Every student group for a community and year, with complementary suppression, as groupValues does it."""
    geo = members(slug)
    ids = [r[0] for r in db().execute("SELECT id FROM student_group")]
    out = {g: p for g in ids if (p := series(indicator, geo, g).get(year))}
    total = series(indicator, geo).get(year)
    for a, b in PAIRS:
        for hidden, shown in ((a, b), (b, a)):
            h, s = out.get(hidden), out.get(shown)
            if not h or not s or not total or total.students is None:
                continue
            if h.value is None and s.value is not None and s.students is not None and 0 < total.students - s.students < SMALL_N:
                out[shown] = Point(year, None, None)
    return out


def label(group: str) -> str:
    return db().execute("SELECT label FROM student_group WHERE id=?", (group,)).fetchone()[0]


def points(d: float) -> str:
    """A difference as the tools give it: "+1.2", "−0.1" (in percentage points)."""
    return f"{abs(d * 100):.1f}"
