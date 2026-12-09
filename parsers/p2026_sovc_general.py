"""2D "Custom Table Report" precinct PDFs for the 2026 GENERAL election
(Summit, Uintah): precincts are rows, contests/candidates are columns, and the
table is split into horizontal chunks (pages) that repeat the precinct names.

Header text in these reports wraps unpredictably, so columns are located from
the numeric cells (right-aligned, consistent x1) and contests are assigned by
walking the county *summary* in document order: each contest owns
len(candidates) columns, plus 3 (Total Votes Cast / Overvotes / Undervotes) or
2 (Over/Under) or 0 extra columns, whichever makes the column count add up.
Candidate names/parties therefore come from the summary; reconcile against the
summary totals validates the alignment.
"""

import re
import sys
from collections import defaultdict
from pathlib import Path

import pdfplumber

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p2026_common as C
import p2026_general as G

_NUM_RE = re.compile(r"^\d[\d,]*$")
NAME_GAP = 8.0
X_TOL = 6.0


def _rows(page):
    words = sorted(page.extract_words(x_tolerance=1.5, y_tolerance=2), key=lambda w: (w["top"], w["x0"]))
    groups = []
    for w in words:
        if groups and abs(w["top"] - groups[-1][0]) <= 2.5:
            groups[-1][1].append(w)
        else:
            groups.append([w["top"], [w]])
    return [(top, sorted(ws, key=lambda w: w["x0"])) for top, ws in groups]


def _split_name(ws):
    """(name, name_tokens_count) -- leading tokens joined while gap < NAME_GAP."""
    name = [ws[0]]
    for w in ws[1:]:
        if w["x0"] - name[-1]["x1"] < NAME_GAP:
            name.append(w)
        else:
            break
    return " ".join(w["text"] for w in name), len(name)


def read_tables(pdf_path):
    """Return a list of tables: {'header': str, 'rows': [(name, [(x1, int)])]}."""
    tables = []
    cur = None
    header_buf = []
    last_was_data = False
    with pdfplumber.open(str(pdf_path)) as pdf:
        for page in pdf.pages:
            rows = _rows(page)
            # skip the 3-line report header: everything up to the "November 3, 2026" row
            start = 0
            for i, (_, ws) in enumerate(rows[:8]):
                if " ".join(w["text"] for w in ws).startswith("November 3"):
                    start = i + 1
            last_was_data = False
            margin = min(ws[0]["x0"] for _, ws in rows)
            for top, ws in rows[start:]:
                text = " ".join(w["text"] for w in ws)
                if "Page" in text and " of " in text:
                    continue
                is_data = False
                if ws[0]["x0"] < margin + 12:
                    name, k = _split_name(ws)
                    rest = ws[k:]
                    if name.upper() in ("TOTAL", "TOTALS") or name.lower().startswith("total"):
                        continue
                    nums = [(w["x1"], int(w["text"].replace(",", ""))) for w in rest
                            if _NUM_RE.match(w["text"])]
                    name = re.sub(r"\s*Suppressed$", "", name)
                    is_data = True
                if is_data:
                    if not last_was_data or cur is None:
                        cur = {"header": " ".join(header_buf), "rows": []}
                        tables.append(cur)
                        header_buf = []
                    cur["rows"].append((name, nums))
                    last_was_data = True
                else:
                    if last_was_data:
                        header_buf = []
                    header_buf.append(text)
                    last_was_data = False
    return tables


def _cluster(xs):
    xs = sorted(xs)
    groups = []
    for x in xs:
        if groups and x - groups[-1][-1] <= X_TOL:
            groups[-1].append(x)
        else:
            groups.append([x])
    return [sum(g) / len(g) for g in groups]


def contest_layout(summary_rows):
    """[(office, district, [(party, candidate), ...])] in summary order."""
    order = []
    seen = {}
    for r in summary_rows:
        o = r["office"]
        if o in (C.REGISTERED_VOTERS, C.BALLOTS_CAST, C.BALLOTS_CAST_BLANK):
            continue
        if r["candidate"] in ("Over Votes", "Under Votes"):
            continue
        key = (o, r["district"])
        if key not in seen:
            seen[key] = []
            order.append((o, r["district"], seen[key]))
        seen[key].append((r["party"], r["candidate"]))
    return order


def parse_precinct(county, src):
    disp = C.COUNTY_DISPLAY[county]
    sum_src = C.find_source(county, "summary")
    layout = contest_layout(G.parse_summary(county, sum_src))
    tables = read_tables(src)

    rows = []
    # ---- statistics tables ----
    contest_tables = []
    for t in tables:
        if "registered" in t["header"].lower():
            has_blank = "blank" in t["header"].lower()
            for name, nums in t["rows"]:
                vals = [v for _, v in nums]
                if len(vals) < 2:
                    continue
                rows.append(C.meta_row(disp, C.REGISTERED_VOTERS, "", vals[0], precinct=name))
                rows.append(C.meta_row(disp, C.BALLOTS_CAST, "", vals[1], precinct=name))
                if has_blank and len(vals) > 2:
                    rows.append(C.meta_row(disp, C.BALLOTS_CAST_BLANK, "", vals[2], precinct=name))
        else:
            contest_tables.append(t)

    # ---- group contest tables into horizontal chunks ----
    chunks = []
    for t in contest_tables:
        if not chunks or chunks[-1]["header"] != t["header"]:
            chunks.append({"tables": [], "header": t["header"]})
        chunks[-1]["tables"].append(t)

    # ---- per chunk: column centers; collect values by (precinct, global col) ----
    values = defaultdict(dict)
    gcol = 0
    for ch in chunks:
        xs = [x for t in ch["tables"] for _, nums in t["rows"] for x, _ in nums]
        centers = _cluster(xs)
        for t in ch["tables"]:
            for name, nums in t["rows"]:
                for x, v in nums:
                    ci = min(range(len(centers)), key=lambda i: abs(centers[i] - x))
                    values[name][gcol + ci] = v
        gcol += len(centers)
    total_cols = gcol

    ncand = sum(len(c) for _, _, c in layout)
    extra = None
    for e in (0, 2, 3):
        if ncand + e * len(layout) == total_cols:
            extra = e
            break
    if extra is None:
        raise RuntimeError(f"[{county}] column count {total_cols} doesn't fit summary layout "
                           f"({ncand} candidates, {len(layout)} contests)")

    # ---- emit ----
    col = 0
    for office, district, cands in layout:
        idxs = list(range(col, col + len(cands) + extra))
        col += len(cands) + extra
        for pname, vals in values.items():
            for (party, cand), ci in zip(cands, idxs):
                if ci in vals:
                    rows.append(C.candidate_row(disp, office, district, party, cand, vals[ci], precinct=pname))
            if extra == 3:
                if idxs[-2] in vals:
                    rows.append(C.overunder_row(disp, office, district, "", "Over Votes", vals[idxs[-2]], pname))
                if idxs[-1] in vals:
                    rows.append(C.overunder_row(disp, office, district, "", "Under Votes", vals[idxs[-1]], pname))
            elif extra == 2:
                if idxs[-2] in vals:
                    rows.append(C.overunder_row(disp, office, district, "", "Over Votes", vals[idxs[-2]], pname))
                if idxs[-1] in vals:
                    rows.append(C.overunder_row(disp, office, district, "", "Under Votes", vals[idxs[-1]], pname))
    return rows
