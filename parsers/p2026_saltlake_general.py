"""Salt Lake County, 2026 GENERAL election.

Summary: PDF (`... ElectionSummaryReportRPT.pdf`), contest blocks like

    U.S. HOUSE DISTRICT 1 (Vote for 1)
                 Total
    Times Cast   259,467 / 389,974   66.53%
    Candidate    Total
    BEN MCADAMS  181,258  70.45%
    Write-in         78    0.03%
    Total Votes  257,286

The PDF prints no party codes, so candidate parties are taken from the
precinct .xlsx (Statement of Votes Cast), whose candidate headers look like
'BEN MCADAMS\\n(DEM) '.  Precinct: xlsx, one sheet per contest (plus Sheet1
with per-precinct turnout); '****' cells are voter-privacy suppressed and
omitted.  All write-in columns (qualified + unresolved) are aggregated into one
'Write-ins' row.
"""

import re
import sys
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p2026_common as C
import p2026_general as G

COUNTY = "salt_lake"
DISP = "Salt Lake"

_VOTES_HDR_RE = re.compile(r"^(?P<title>.+?)\s*\(Vote\s+for\s+\d+\)", re.IGNORECASE)
_VOTERS_CAST_RE = re.compile(r"Voters\s*Cast:\s*([\d,]+)\s+of\s+([\d,]+)", re.IGNORECASE)
_CAND_RE = re.compile(r"^(?P<name>.+?)\s+(?P<votes>\d[\d,]*)\s+[\d.]+\s*%\s*$")
_NUMONLY_RE = re.compile(r"^(?P<votes>\d[\d,]*)\s+[\d.]+\s*%\s*$")
_PARTY_RE = re.compile(r"\(\(?\s*([A-Z]{2,4})\s*\)?\)")
_PRECINCT_CODE_RE = re.compile(r"^[A-Z]{2,}\d")
_SKIP_PREFIX = ("TIMES CAST", "TOTAL VOTES", "CANDIDATE", "PAGE:", "FINAL", "2026 GENERAL",
                "SALT LAKE", "VOTE BY MAIL", "TOTAL", "UNRESOLVED")


def _contest(title):
    """(office, district) for a sheet / block title.  Bare judge names (yes/no
    retention contests) are resolved later once the candidates are known."""
    t = re.sub(r"\s*\*{4}.*$", "", title).strip()
    return t


def _office_district(title, yesno):
    if yesno:
        name = G._fix_name(C.title_case_name(title))
        court = G.COURT_BY_NAME.get(title.upper())
        return (f"Retain {name} - {court}" if court else f"Retain {name}"), ""
    office, district = G.office_from_title(title)
    office = G.norm_local_office(office, DISP)
    return office, district


def _is_precinct_code(v):
    return v is not None and bool(_PRECINCT_CODE_RE.match(str(v).strip()))


def _int_cell(v):
    if v is None:
        return None
    s = str(v).strip().replace(",", "")
    if s in ("", "****"):
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


# ---------------------------------------------------------------- xlsx ---- #

def _xlsx_contests(xlsx_path):
    """Yield (title, hdr_row_cells, data_rows) for each contest sheet."""
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    for sn in wb.sheetnames[1:]:
        data = list(wb[sn].iter_rows(values_only=True))
        if len(data) < 4 or not data[1] or data[1][0] is None:
            continue
        title = _contest(str(data[1][0]).splitlines()[0])
        m = _VOTES_HDR_RE.match(title)
        if not m:
            continue
        hdr_idx = next((i for i, r in enumerate(data)
                        if r and r[0] is not None and str(r[0]).strip().lower() == "precinct"), None)
        if hdr_idx is None:
            continue
        yield m.group("title").strip(), data[hdr_idx], data[hdr_idx + 1:]


def _cand_columns(hdr):
    """[(col, kind, name, party)]; kind in cand / write / skip."""
    pcols = [i for i, c in enumerate(hdr) if c is not None and str(c).strip().lower() == "precinct"]
    start = pcols[1] + 1 if len(pcols) >= 2 else pcols[0] + 1
    out = []
    for i in range(start, len(hdr)):
        c = hdr[i]
        if c is None:
            continue
        txt = str(c)
        low = " ".join(txt.lower().split())
        if low.startswith("total votes") or low == "total":
            continue
        if "write" in low:
            out.append((i, "write", "Write-ins", ""))
            continue
        parts = [p.strip() for p in txt.splitlines() if p.strip()]
        name = parts[0]
        party = ""
        for p in parts[1:]:
            pm = _PARTY_RE.search(p)
            if pm:
                party = pm.group(1)
        out.append((i, "cand", name, party))
    return out


pm_names = {}


def party_map(xlsx_path):
    pm = {}
    for title, hdr, _ in _xlsx_contests(xlsx_path):
        cols = _cand_columns(hdr)
        yesno = {n.upper() for _, k, n, _ in cols if k == "cand"} <= {"YES", "NO"}
        office, district = _office_district(title, yesno)
        for _, k, n, p in cols:
            if k == "cand":
                pm[(office, district, re.sub(r"\W", "", n.upper()))] = p
                pm_names[(office, district, re.sub(r"\W", "", n.upper()))] = n
    return pm


def parse_precinct(county, xlsx_path):
    rows = []
    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    data = list(wb[wb.sheetnames[0]].iter_rows(values_only=True))
    hdr_idx = next((i for i, r in enumerate(data)
                    if r and r[0] is not None and str(r[0]).strip().lower() == "precinct"), None)
    if hdr_idx is not None:
        reg_i = vc_i = None
        for i, c in enumerate(data[hdr_idx]):
            if c is None:
                continue
            label = str(c).splitlines()[0].strip().lower()
            if reg_i is None and label.startswith("registered"):
                reg_i = i
            elif vc_i is None and ("voters cast" in label or "ballots cast" in label):
                vc_i = i
        for r in data[hdr_idx + 1:]:
            if not r or not _is_precinct_code(r[0]):
                continue
            code = str(r[0]).strip()
            reg = _int_cell(r[reg_i]) if reg_i is not None else None
            vc = _int_cell(r[vc_i]) if vc_i is not None else None
            if reg is not None:
                rows.append(C.meta_row(DISP, C.REGISTERED_VOTERS, "", reg, precinct=code))
            if vc is not None:
                rows.append(C.meta_row(DISP, C.BALLOTS_CAST, "", vc, precinct=code))

    for title, hdr, body in _xlsx_contests(xlsx_path):
        cols = _cand_columns(hdr)
        yesno = {n.upper() for _, k, n, _ in cols if k == "cand"} <= {"YES", "NO"}
        office, district = _office_district(title, yesno)
        for r in body:
            if not r or not _is_precinct_code(r[0]):
                continue
            code = str(r[0]).strip()
            write = None
            for ci, kind, name, party in cols:
                v = _int_cell(r[ci]) if ci < len(r) else None
                if v is None:
                    continue
                if kind == "write":
                    write = (write or 0) + v
                    continue
                nm = name.title() if name.upper() in ("YES", "NO") else G._fix_name(C.title_case_name(name))
                rows.append(C.candidate_row(DISP, office, district, party, nm, v, precinct=code))
            if write is not None:
                rows.append(C.candidate_row(DISP, office, district, "", "Write-ins", write, precinct=code))
    return rows


# ------------------------------------------------------------- summary ---- #

def parse_summary(county, pdf_path):
    xlsx = next(iter(sorted(C.SOURCES_DIR.glob("Salt Lake UT*.xlsx"))), None)
    pm = party_map(xlsx) if xlsx else {}
    pages = C.extract_rows(pdf_path, county)
    rows = []
    title = None
    cands = []          # [(name, votes)]
    pending = None
    write = None

    def flush():
        nonlocal title, cands, pending, write
        if title:
            yesno = {n.upper() for n, _ in cands} <= {"YES", "NO"} and bool(cands)
            office, district = _office_district(title, yesno)
            for n, v in cands:
                nm = n.title() if n.upper() in ("YES", "NO") else G._fix_name(C.title_case_name(n))
                key = re.sub(r"\W", "", n.upper())
                if (office, district, key) not in pm:
                    # wrapped names (e.g. "FOR THE ISSUANCE OF / BONDS (YES)"): prefix-match the xlsx name
                    hits = [k for k in pm if k[:2] == (office, district) and k[2].startswith(key)]
                    if len(hits) == 1:
                        key = hits[0][2]
                        nm = G._fix_name(C.title_case_name(pm_names[hits[0]]))
                party = pm.get((office, district, key), "")
                rows.append(C.candidate_row(DISP, office, district, party, nm, v))
            if write is not None:
                rows.append(C.candidate_row(DISP, office, district, "", "Write-ins", write))
        title, cands, pending, write = None, [], None, None

    for page in pages:
        for _, _, text in page:
            t = " ".join(text.split())
            if not t:
                continue
            vm = _VOTERS_CAST_RE.search(t)
            if vm:
                rows.append(C.meta_row(DISP, C.BALLOTS_CAST, "", vm.group(1)))
                rows.append(C.meta_row(DISP, C.REGISTERED_VOTERS, "", vm.group(2)))
                continue
            hm = _VOTES_HDR_RE.match(t)
            if hm:
                flush()
                title = _contest(hm.group("title"))
                continue
            if title is None:
                continue
            if t.upper().startswith(_SKIP_PREFIX) or t.upper() in ("TOTAL", "CANDIDATE TOTAL"):
                continue
            if t.upper().startswith("WRITE-IN") or t.upper().startswith("WRITE IN"):
                m = re.search(r"(\d[\d,]*)", t)
                if m:
                    write = (write or 0) + C.num(m.group(1))
                continue
            cm = _CAND_RE.match(t)
            if cm:
                name = cm.group("name")
                if pending:
                    name = pending + " " + name
                    pending = None
                cands.append((name, cm.group("votes")))
                continue
            nm = _NUMONLY_RE.match(t)
            if nm and pending:
                cands.append((pending, nm.group("votes")))
                pending = None
                continue
            if not re.search(r"\d", t):
                pending = t
    flush()
    return rows
