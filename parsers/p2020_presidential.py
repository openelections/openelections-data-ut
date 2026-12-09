"""Parse the 2020 Utah Presidential Primary State Canvass PDF into a county CSV.

Source: ``~/code/openelections-sources-ut/2020 Presidential Primary/
2020-Presidential-Primary-Election-State-Canvass.pdf`` — a 2-page landscape
canvass.  Counties are ROWS and candidates are COLUMNS, one page per party
(Democratic, Republican).  Candidate names are split across two header rows
(a top "first name" row and a bottom "last name" row).

The PDF is born-digital with a clean text layer, but per project convention
extraction uses PaddleOCR (results cached under
``.paddleocr_cache/state_2020_primary/<file_stem>/``).  Because every county
row carries the full value count (no dropped zeros — verified), each row's
numeric values are assigned to candidates purely by left-to-right order,
which is stable across rows.

Output: ``2020/20200303__ut__primary__county.csv`` with schema
``county,office,district,party,candidate,votes`` (office=President,
district blank, party DEM/REP, votes comma-stripped integers).
"""

import csv
import re
from pathlib import Path

import p2026_common as C

PDF_PATH = Path.home() / "code/openelections-sources-ut/2020 Presidential Primary/2020-Presidential-Primary-Election-State-Canvass.pdf"
OUT_PATH = Path(__file__).resolve().parent.parent / "2020/20200303__ut__primary__county.csv"
CACHE_COUNTY = "state_2020_primary"

NUM_RE = re.compile(r"^[\d,]+$")

# Header band y-range (the two candidate-name rows).  Title sits at y~306,
# the first county data row at y~500, so [395, 480) cleanly isolates headers.
HDR_YMIN, HDR_YMAX = 395, 480
# y-threshold splitting the header's top row (first-name parts) from the
# bottom row (last-name parts).
HDR_ROW_SPLIT = 425


def _to_int(text):
    return int(text.replace(",", ""))


def _build_candidates(page_tokens):
    """Cluster the two header rows into an ordered candidate-name list.

    Returns candidate names left-to-right (excluding the ``County`` label and
    the ``Total Valid Ballots Cast`` column).
    """
    hdr = [t for t in page_tokens if HDR_YMIN <= t["y"] < HDR_YMAX]
    # Filter out the County label and the "Total Valid Ballots"/"Cast" tokens
    # (the turnout column header), which are not candidates.  Match whole
    # word-tokens only -- a naive substring test would drop "Castro" (it
    # contains "cast") and "Bloomberg"/"Bloxham" would be at risk too.
    stop = {"county", "total", "valid", "ballots", "cast", "votes"}
    hdr = [t for t in hdr
           if not any(w in stop for w in re.findall(r"[a-z]+", t["text"].lower()))]

    # Cluster by x (left-edge).  Top and bottom parts of one candidate sit
    # within ~40px; adjacent candidates are ~150px+ apart, so a 60px tolerance
    # cleanly groups each candidate's two parts without merging neighbours.
    hdr.sort(key=lambda t: t["x"])
    clusters = []  # list of lists of tokens
    for t in hdr:
        if clusters and abs(t["x"] - clusters[-1][0]["x"]) <= 60:
            clusters[-1].append(t)
        else:
            clusters.append([t])

    names = []
    for cl in clusters:
        top = sorted([t for t in cl if t["y"] < HDR_ROW_SPLIT], key=lambda t: t["x"])
        bot = sorted([t for t in cl if t["y"] >= HDR_ROW_SPLIT], key=lambda t: t["x"])
        parts = [p["text"] for p in top] + [p["text"] for p in bot]
        names.append(C.title_case_name(" ".join(parts)))
    return names


def _data_rows(page_tokens):
    """Yield (label_text, [value_tokens sorted by x]) for each county data row."""
    toks = [t for t in page_tokens if t["y"] >= 490]
    toks.sort(key=lambda t: t["y"])
    groups = []
    for t in toks:
        if groups and abs(t["y"] - groups[-1][0]["y"]) <= 22:
            groups[-1].append(t)
        else:
            groups.append([t])
    for g in groups:
        g.sort(key=lambda t: t["x"])
        label = None
        vals = []
        for t in g:
            if NUM_RE.match(t["text"]):
                vals.append(t)
            elif label is None or t["x"] < label["x"]:
                label = t
        yield (label, vals)


def _party_for_page(page_tokens):
    for t in page_tokens:
        if "Democratic" in t["text"]:
            return "DEM"
        if "Republican" in t["text"]:
            return "REP"
    return ""


def parse():
    pages = C.ocr_pdf(str(PDF_PATH), CACHE_COUNTY)
    rows = []
    # Per-page candidate totals (from the "Total" row) for cross-checking.
    for page in pages:
        party = _party_for_page(page)
        candidates = _build_candidates(page)
        ncand = len(candidates)
        for label, vals in _data_rows(page):
            if label is None:
                continue
            lu = label["text"].upper()
            if lu == "TOTAL" or "%" in label["text"] or "VOTES" in lu:
                continue
            # vals[0] = Total Valid Ballots Cast (turnout column, skipped);
            # vals[1..] = candidate columns in left-to-right order.
            cand_vals = vals[1:1 + ncand]
            if len(cand_vals) != ncand:
                print(f"  WARN {label['text']!r}: {len(cand_vals)} values vs "
                      f"{ncand} candidates")
                continue
            county = C.title_case_name(label["text"])
            for name, v in zip(candidates, cand_vals):
                rows.append({
                    "county": county, "office": "President", "district": "",
                    "party": party, "candidate": name, "votes": _to_int(v["text"]),
                })
    # Deterministic order: county, party, candidate.
    rows.sort(key=lambda r: (r["county"], r["party"], r["candidate"]))
    return rows


def _cross_check(rows):
    """Sum each candidate's county votes and compare to the OCR'd Total row."""
    pages = C.ocr_pdf(str(PDF_PATH), CACHE_COUNTY)
    from collections import defaultdict
    sums = defaultdict(int)
    for r in rows:
        sums[(r["party"], r["candidate"])] += r["votes"]
    ok = True
    for page in pages:
        party = _party_for_page(page)
        candidates = _build_candidates(page)
        for label, vals in _data_rows(page):
            if label is None or label["text"].upper() != "TOTAL":
                continue
            cand_vals = vals[1:1 + len(candidates)]
            for name, v in zip(candidates, cand_vals):
                tot = _to_int(v["text"])
                got = sums.get((party, name), 0)
                if tot != got:
                    print(f"  MISMATCH {party} {name}: counties sum {got} vs total {tot}")
                    ok = False
            break
    if ok:
        print("  cross-check: all candidate county-sums match the Total row")


def main():
    rows = parse()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_PATH, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["county", "office", "district",
                                          "party", "candidate", "votes"])
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} rows -> {OUT_PATH}")
    _cross_check(rows)


if __name__ == "__main__":
    main()