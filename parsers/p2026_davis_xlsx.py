"""Davis County 2026 general: precinct results from the SOVC .xlsx
(`Davis UT SOVC G2026.xlsx`, sheet 'SOVC Template').

Layout: row 5 = contest titles (each spans its candidate columns), row 6 =
'VOTE FOR n' / stats labels, row 7 = candidate names ('REP BLAKE D. MOORE',
'YES'/'NO'), data from row 8; one row per precinct, final 'TOTAL' row ignored.
Registered Voters / Total Ballots Cast are the first two statistics columns.
"""

import sys
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p2026_common as C
import p2026_general as G

DISP = "Davis"


def parse_precinct(county, src):
    wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    rows_ = list(wb["SOVC Template"].iter_rows(values_only=True))
    hdr = next(i for i, r in enumerate(rows_) if r and "Precinct" in [str(c).strip() for c in r if c])
    titles = [(i, str(c).strip()) for i, c in enumerate(rows_[hdr]) if c and i > 2]
    titles = [t for t in titles if t[1].lower() != "statistics"]
    spans = []
    for k, (ci, t) in enumerate(titles):
        end = titles[k + 1][0] if k + 1 < len(titles) else len(rows_[hdr])
        spans.append((t, ci, end))
    names = rows_[hdr + 2]
    reg_i = 2 + 0
    # statistics columns (labels on row hdr+1)
    stat_cols = {}
    for i, c in enumerate(rows_[hdr + 1]):
        if c and i <= 9:
            stat_cols[str(c).strip().lower()] = i
    out = []
    for r in rows_[hdr + 3:]:
        if not r or r[1] is None:
            continue
        pid = str(r[1]).strip()
        if pid.upper() == "TOTAL" or not pid:
            continue
        pid = pid.rstrip(":-")  # '6BO05:' -> '6BO05'
        if "registered voters" in stat_cols and isinstance(r[stat_cols["registered voters"]], (int, float)):
            out.append(C.meta_row(DISP, C.REGISTERED_VOTERS, "", int(r[stat_cols["registered voters"]]), precinct=pid))
        if "total ballots cast" in stat_cols and isinstance(r[stat_cols["total ballots cast"]], (int, float)):
            out.append(C.meta_row(DISP, C.BALLOTS_CAST, "", int(r[stat_cols["total ballots cast"]]), precinct=pid))
        for title, a, b in spans:
            cols = [(i, str(names[i]).strip()) for i in range(a, b) if i < len(names) and names[i]]
            yesno = {n.upper() for _, n in cols} <= {"YES", "NO"}
            if yesno:
                office, district = title.title(), ""
            else:
                office, district = G.office_from_title(title)
            for i, nm in cols:
                v = r[i] if i < len(r) else None
                if not isinstance(v, (int, float)):
                    continue
                if yesno:
                    label = nm.title()
                    if office.upper().startswith(("CONSTITUTIONAL AMENDMENT", "PROPOSITION")):
                        label = {"Yes": "For", "No": "Against"}[label]  # summary wording
                    out.append(C.candidate_row(DISP, office, district, "", label, int(v), precinct=pid))
                else:
                    party, cand = G.split_party(nm)
                    out.append(C.candidate_row(DISP, office, district, party,
                                               G._fix_name(C.title_case_name(cand)), int(v), precinct=pid))
    return G.postprocess(out, "davis")
