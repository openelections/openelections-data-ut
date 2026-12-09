"""Parser for the sequential Electionware "Summary Results Report" layout used
by most Utah counties in the 2026 GENERAL election (summary and precinct
reports; embedded-text PDFs or PaddleOCR'd scans).

Layout (summary):

    <Contest title>
    Vote For N
                TOTAL
    DEM  NAME            1,234      <- party code optional (blank = unaffiliated)
    YES                  1,186      <- retention / ballot measures
    Total Votes Cast     ...
       Overvotes         ...
       Undervotes        ...
       Contest Totals    ...

Precinct reports repeat the same blocks under a precinct id line
(`01BV01:1`).
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p2026_common as C

PARTY_CODES = {"REP", "DEM", "LIB", "CON", "IAP", "UNA", "FWD", "UUP", "GRN",
               "UFP", "IND", "NP", "PRO", "AIP", "NON", "NPA", "WTP", "PSL"}

_NUM = r"\d[\d,]*"
# name, FIRST number = total votes; optional extra columns (vote %, election
# day / early / by-mail breakdowns) follow and are ignored.
_ROW_RE = re.compile(rf"^(?P<name>.*?[^\d\s,.%])\s+(?P<votes>{_NUM})(?:\s+[\d.,]+\s*%?)*\s*$")
_PCT_ONLY_RE = re.compile(r"^[\d.]+\s*%$")
_VOTEFOR_RE = re.compile(r"^\s*V[o0]te\s+For\s+(\d+)", re.IGNORECASE)
_PRECINCT_RE = re.compile(r"^(?P<id>\d{1,3}[A-Z][A-Z0-9]*(?::\s*\d+)?)(?:\s+.*)?$")

_SKIP_RE = re.compile(
    r"^(TOTAL|VOTE\s*%|STATISTICS|.*OFFICIAL\s+(CANVASS\s+)?RESULTS.*|.*\bFULL ELECTION SUMMARY$|.*\bPRECINCT SUMMARY$|.*COUNTY (SUMMARY|PRECINCT TABLE) RESULTS.*|SUMMARY\s+RESULTS\s+REPORT.*|"
    r"GENERAL\s+ELECTION.*|.?ENERAL\s+ELECTION.*|.?UMMARY\s+RESULTS\s+REPORT.*|.{0,2}OVEMBER\s*3,?\s*2026.*|2026\s+GENERAL.*|NOVEMBER\s*3,?\s*2026.*|.*,\s*UT[AN]+$|"
    r".*\bPAGE\s+\d+\s+OF\s+\d+.*|PAGE\s*:?\s*\d+.*|RECEIVED.*|"
    r"ELECTION\s+DAY\s+PRECINCTS.*|PRECINCTS\s+(COMPLETE|PARTIALLY).*|"
    r"ABSENTEE.*PRECINCTS\s+REPORTING.*|VOTER\s+TURNOUT.*|"
    r"UTAH(\s+COUNTY)?|NOTE\s*-.*|.*WITHDREW.*|WITHDRAWN|.*\d+/\d+/\d{4}.*|PRECINCT\s+LEVEL\s+RESULTS.*)$",
    re.IGNORECASE)

_STAT_RE = re.compile(r"^(REGISTERED\s*VOTERS|BALLOTS\s*CAST)\s*-\s*(.*?)\s+(" + _NUM + r")\s*$",
                      re.IGNORECASE)


def _clean(text):
    import unicodedata
    t = unicodedata.normalize("NFKD", text)
    t = "".join(ch for ch in t if not unicodedata.combining(ch))   # OCR accents ('Élection', 'Dañiel')
    return re.sub(r"\s+", " ", t).strip()


_TOTAL_KEYS = {"TOTALVOTESCAST": "tvc", "CONTESTTOTALS": "ct", "OVERVOTES": "ov", "UNDERVOTES": "uv",
               "PRECINCTSREPORTING": "pr"}


def _total_kind(name):
    """OCR-tolerant classification of the summary rows that are not candidates."""
    import difflib
    import unicodedata
    base = unicodedata.normalize("NFKD", name)
    key = re.sub(r"[^A-Z]", "", base.upper())
    if not key or len(key) < 8:
        return None
    m = difflib.get_close_matches(key, list(_TOTAL_KEYS), n=1, cutoff=0.82)
    return _TOTAL_KEYS[m[0]] if m else None


def _is_total_row(t):
    return bool(re.match(r"^\s*(TOTAL VOTES CAST|CONTEST TOTALS|OVERVOTES|UNDERVOTES)", t, re.IGNORECASE))


def _is_skip(t):
    return bool(_SKIP_RE.match(t))


def split_party(name):
    """'REP CELESTE MALOY' -> ('REP', 'CELESTE MALOY'); no code -> ('', name)."""
    parts = name.split(" ", 1)
    if len(parts) == 2 and parts[0].upper() in PARTY_CODES:
        return parts[0].upper(), parts[1].strip()
    return "", name.strip()


COURT_BY_NAME = {
    "JILL M. POHLMAN": "Supreme Court of Utah",
    "RYAN M. HARRIS": "Court of Appeals of Utah",
    "MICHELE M. CHRISTIANSEN FORSTER": "Court of Appeals of Utah",
    "JOHN DAVID LUTHY": "Court of Appeals of Utah",
    "GREGORY KEITH ORME": "Court of Appeals of Utah",
    "DAVID NED MORTENSEN": "Court of Appeals of Utah",
    "AMY JO OLIVER": "Court of Appeals of Utah",
    "THOMAS LOW": "District Court of the Fourth Judicial District",
    "KRAIG POWELL": "District Court of the Fourth Judicial District",
    "JARED WILLIAM ELDRIDGE": "District Court of the Fourth Judicial District",
    "ANTHONY LEONARD HOWELL": "District Court of the Fourth Judicial District",
    "DOUGLAS JOHN NIELSEN": "Juvenile Court of the Fourth Juvenile Court District",
}


def _fix_name(n):
    n = re.sub(r'\bJO\b', 'Jo', n)
    n = re.sub(r'^"(?i:cj)"\s+', 'CJ ', n)       # '"CJ" Christina Hernandez'
    n = re.sub(r'^([A-Za-z]),\s+', r'\1 ', n)    # 'A, Dane Anderson' -> 'A Dane Anderson'
    return n


def _title_court(court):
    court = court.strip().title()
    return re.sub(r"\b(Of|The)\b", lambda m: m.group(1).lower(), court)


def office_from_title(title):
    """Return (office, district) for a contest title line."""
    t = _clean(title)
    # Judicial retention: "Shall X be retained in the office of Judge of the Court of ...?"
    m = re.match(r"^Shall\s+(.+?)\s+be\s+retained\s+in\s+the\s+office\s+of\s+(.+?)\?.*$", t, re.IGNORECASE)
    if m:
        name = _fix_name(C.title_case_name(m.group(1)))
        court = re.sub(r"^(Judge|Justice)\s+of\s+the\s+", "", m.group(2), flags=re.IGNORECASE)
        court = _title_court(court)
        return f"Retain {name} - {court}", ""
    # "NAME Judicial Retention" (court not printed): use the statewide court
    # when known from other counties' "Shall ..." wording.
    m = re.match(r"^(.+?)\s+Judicial\s+Retention$", t, re.IGNORECASE)
    if m:
        name = _fix_name(C.title_case_name(m.group(1)))
        court = COURT_BY_NAME.get(name.upper().replace('MCIFF','MCIFF'))
        return (f"Retain {name} - {court}" if court else f"Retain {name}"), ""
    # Multi-county / suffix noise: "State School Board District 11 (Multi-County) State School Board 11"
    t2 = re.sub(r"\(Multi-County\).*$", "", t, flags=re.IGNORECASE).strip()
    t2 = re.sub(r"^(County\s+.+?)\s+County$", r"\1", t2)
    district = C.parse_district(t2)
    office = C.normalize_office(t2)
    if office.upper().startswith(("PROPOSITION", "AMENDMENT")) or "?" in t:
        return t, ""
    return office, district


def _precinct_name(raw):
    return re.sub(r"\s+", "", raw.replace(" ", "")) if re.match(r"^\d", raw) else raw.strip()


def parse_pages(pages, county, precinct_mode):
    """pages: list of lists of text rows.  Returns list of CSV row dicts."""
    disp = C.COUNTY_DISPLAY[county]
    rows = []
    lines = []
    PH = "\x00P"
    for pg in pages:
        raw = [x for x in (_clean(t) for t in pg) if x]
        kept = []   # (idx, text)
        for ri, t in enumerate(raw):
            if (_is_skip(t) and not _STAT_RE.match(t)) or re.fullmatch(r"[\d,.%\s]+", t):
                continue
            kept.append((ri, t))
        for ki, (ri, t) in enumerate(kept):
            hint = False
            if precinct_mode and not _STAT_RE.match(t) and not _VOTEFOR_RE.match(t) \
                    and not _is_total_row(t) and not re.match(r"^(TOTAL|STATISTICS|DAY\b|VOTING)", t, re.IGNORECASE):
                nxt_raw = raw[ri + 1].upper() if ri + 1 < len(raw) else ""
                if re.match(r"^(STATISTICS\b.*|TOTAL(?!\s*VOTES)(\s+.*)?)$", nxt_raw):
                    hint = True
                elif t[0].isdigit() and not _PCT_ONLY_RE.match(t) and re.search(r"[A-Za-z]", t):
                    hint = True
                elif ki == 0 and ki + 2 < len(kept) \
                        and _VOTEFOR_RE.match(kept[ki + 2][1]) and not _VOTEFOR_RE.match(kept[ki + 1][1]):
                    hint = True
            lines.append((PH + t) if hint else t)

    precinct = None
    office = district = None
    in_contest = False
    seen_stats = False
    i = 0
    n = len(lines)

    def emit_cand(name, votes):
        party, cand = split_party(name)
        cand = _fix_name(C.title_case_name(cand))
        if cand.upper() in ("YES", "NO"):
            cand = cand.title()
        r = C.candidate_row(disp, office, district, party, cand, votes,
                            precinct if precinct_mode else None)
        rows.append(r)

    def nxt(k):
        return lines[k] if k < n else ""

    while i < n:
        t = lines[i]
        if t.startswith(PH):
            precinct = re.sub(r"\s+Suppressed$", "", t[len(PH):], flags=re.IGNORECASE).strip()
            in_contest = False
            i += 1
            continue
        m = _VOTEFOR_RE.match(t)
        if m:
            i += 1
            continue
        # Contest title?  line directly followed by "Vote For"
        look = i + 1
        # titles can wrap onto 2 lines: join while the next line isn't Vote For
        if _VOTEFOR_RE.match(nxt(look)) and not _STAT_RE.match(t) and not _is_total_row(t):
            office, district = office_from_title(t)
            in_contest = True
            i = look + 1
            continue
        if (look + 1 < n and _VOTEFOR_RE.match(nxt(look + 1)) and not _ROW_RE.match(t) and "%" not in t
                and not re.search(r"Judicial Retention$", t)
                and not nxt(look).startswith(PH)
                and not _ROW_RE.match(nxt(look)) and not _is_skip(nxt(look))):
            office, district = office_from_title(t + " " + nxt(look))
            in_contest = True
            i = look + 2
            continue

        sm = _STAT_RE.match(t)
        if sm:
            what = sm.group(1).upper()
            who = sm.group(2).strip()
            label = C.REGISTERED_VOTERS if what.startswith("REG") else C.BALLOTS_CAST
            low = who.lower()
            if low.startswith("blank"):
                label = C.BALLOTS_CAST_BLANK
                party = ""
            elif low.startswith("total") or not who:
                party = ""
            else:
                party = C.normalize_party(who)
            rows.append(C.meta_row(disp, label, party, sm.group(3),
                                   precinct if precinct_mode else None))
            i += 1
            continue

        if _is_skip(t):
            i += 1
            continue

        up = t.upper()
        mm = _ROW_RE.match(t)
        if in_contest and mm:
            name = mm.group("name")
            nup = name.upper()
            votes = mm.group("votes")
            kind = _total_kind(name)
            if nup.startswith(("TOTAL VOTES CAST", "CONTEST TOTALS", "PRECINCTS REPORTING")) or kind in ("tvc", "ct", "pr"):
                i += 1
                continue
            if nup.startswith("WRITE-IN:") or nup.startswith("NOT ASSIGNED"):
                i += 1  # components of "Write-In Totals"
                continue
            if nup.startswith("WRITE-IN TOTALS"):
                name = "Write-ins"
            if nup.startswith("OVERVOTES") or nup.startswith("OVER VOTES") or kind == "ov":
                rows.append(C.overunder_row(disp, office, district, "", "Over Votes", votes,
                                            precinct if precinct_mode else None))
                i += 1
                continue
            if nup.startswith("UNDERVOTES") or nup.startswith("UNDER VOTES") or kind == "uv":
                rows.append(C.overunder_row(disp, office, district, "", "Under Votes", votes,
                                            precinct if precinct_mode else None))
                i += 1
                continue
            emit_cand(name, votes)
            i += 1
            continue

        if _PCT_ONLY_RE.match(t):
            i += 1
            continue

        # No-number line inside a contest = suppressed candidate; ignore
        i += 1
    return rows


_COUNTY_PREFIX_RE = None

SIMPLE_OFFICE_MAP = {
    "SHERIFF": "County Sheriff", "ATTORNEY": "County Attorney",
    "CLERK/AUDITOR": "County Clerk/Auditor", "CLERK-AUDITOR": "County Clerk/Auditor",
    "TREASURER": "County Treasurer", "RECORDER": "County Recorder",
    "ASSESSOR": "County Assessor", "AUDITOR": "County Auditor", "CLERK": "County Clerk",
}


def norm_local_office(office, disp):
    """Strip a leading '<County> County ' and harmonize common county offices."""
    o = office
    pre = re.compile(rf"^{re.escape(disp)}\s+County\s+", re.IGNORECASE)
    if pre.match(o):
        o = "County " + pre.sub("", o)
    o = re.sub(r"^County\s+County\s+", "County ", o)
    o = re.sub(r"\bSchaol\b", "School", o)
    key = re.sub(r"^County\s+", "", o).upper()
    if o.upper() in SIMPLE_OFFICE_MAP:
        return SIMPLE_OFFICE_MAP[o.upper()]
    if key in SIMPLE_OFFICE_MAP:
        return SIMPLE_OFFICE_MAP[key]
    m = re.match(r"^(?:County\s+)?Commission(?:er)?\s+(?:Seat\s+)?([AB])$", o, re.IGNORECASE)
    if m:
        return f"County Commission Seat {m.group(1).upper()}"
    m = re.match(r"^(?:County\s+)?Commission(?:er)?\s+Seat\s+([AB])$", o, re.IGNORECASE)
    return o


_SURNAME_FULL = {}
for _n, _c in COURT_BY_NAME.items():
    _SURNAME_FULL.setdefault(_n.split()[-1], []).append((_n, _c))
_SURNAME_FULL.update({"CHRISTIANSEN FORSTER": [("MICHELE M. CHRISTIANSEN FORSTER", "Court of Appeals of Utah")],
                      "NELSON": [("JASON CRAIG NELSON", "Second Judicial District Court")],
                      "RAWSON": [("ELDRED BLAINE RAWSON", "Second Judicial District Court")],
                      "VALENCIA": [("JENNIFER LYN VALENCIA", "Second Judicial District Court")],
                      "NOLAND": [("JEFFREY J. NOLAND", "Second Juvenile Court District")],
                      "WESTMORELAND": [("RICK WESTMORELAND", "Second Juvenile Court District")],
                      "NEILL": [("ROBERT GARRETT NEILL", "Second Juvenile Court District")]})
_NAME_CAN = {"JILL M.POHLMAN": "JILL M. POHLMAN"}


def fix_retention_office(office):
    """Harmonize judicial-retention offices printed in county-specific styles
    to 'Retain <Name> - <Court>'."""
    o = office
    m = re.match(r"^(Utah\s+)?(Supreme Court|Court of Appeals)\s*-?\s*(.+)$", o, re.IGNORECASE)
    court = None
    name = None
    if m:
        court = "Supreme Court of Utah" if m.group(2).lower().startswith("supreme") else "Court of Appeals of Utah"
        name = m.group(3)
    else:
        m = re.match(r"^(Second (?:Judicial )?District Court|Second (?:District )?Juvenile Court(?: District)?)\s*-?\s*(.+)$", o, re.IGNORECASE)
        if m:
            court = "Second Judicial District Court" if "juvenile" not in m.group(1).lower() else "Second Juvenile Court District"
            name = m.group(2)
        else:
            m = re.match(r"^(.*Justice Court)\s*-?\s*(.+)$", o, re.IGNORECASE)
            if m:
                court = m.group(1).strip()
                name = m.group(2)
    if not name:
        return o
    name = _NAME_CAN.get(name.upper(), name)
    name = _fix_name(C.title_case_name(name.upper() if name == name.lower() else name))
    if name.upper() in _SURNAME_FULL:
        cands = _SURNAME_FULL.get(name.upper())
        if cands and "Justice Court" not in court:
            name = _fix_name(C.title_case_name(cands[0][0]))
    return f"Retain {name} - {court}"


def postprocess(rows, county):
    disp = C.COUNTY_DISPLAY[county]
    yn = {}
    for r in rows:
        yn.setdefault(r["office"], set()).add(r["candidate"])
    out = []
    for r in rows:
        o = r["office"]
        cands = yn[o] - {"Over Votes", "Under Votes"}
        if cands and cands <= {"Yes", "No"} and not o.startswith("Retain "):
            if re.search(r"Court|Justice", o, re.IGNORECASE):
                o = fix_retention_office(o)
        elif o not in (C.REGISTERED_VOTERS, C.BALLOTS_CAST, C.BALLOTS_CAST_BLANK) and not o.startswith("Retain "):
            o = norm_local_office(o, disp)
        o = o.replace("Retain Withdrawn ", "Retain ")
        r["office"] = o
        out.append(r)
    return out


# The Daggett scans are clipped at the left edge on some pages (first glyph
# lost); repair the known cases.  Verified against the page images.
OCR_FIXUPS = {
    "daggett": [
        (r"^OHN DAVID LUTHY", "JOHN DAVID LUTHY"),
        (r"^[':]ote For", "Vote For"), (r"^te For", "Vote For"), (r"^/ote For", "Vote For"),
        (r"^/ES\b", "YES"), (r"^vO\b", "NO"),
        (r"^mmissioner B", "Commissioner B"), (r"^:P ", "REP "), (r"^J\.S\. House", "U.S. House"),
        (r"^egistered Voters", "Registered Voters"), (r"^allots Cast", "Ballots Cast"),
    ],
}


def _page_texts(pdf_path, county):
    pages = C.extract_rows(pdf_path, county)
    fix = OCR_FIXUPS.get(county, [])
    out = []
    for pg in pages:
        texts = []
        for r in pg:
            t = r[2]
            for pat, rep in fix:
                t = re.sub(pat, rep, t)
            texts.append(t)
        out.append(texts)
    return out


def parse_summary(county, src):
    return postprocess(parse_pages(_page_texts(src, county), county, precinct_mode=False), county)


def parse_precinct(county, src):
    return postprocess(parse_pages(_page_texts(src, county), county, precinct_mode=True), county)
