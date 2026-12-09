"""Post-pass over the 2026 general county/precinct CSVs.

Some county reports print no party code for a candidate (or none at all --
Weber), while other counties print it for the same candidate in the same
multi-county contest.  For district-level offices that span counties (U.S.
House, State Senate, State House, State School Board) fill a blank party from
the party that appears for that candidate elsewhere in the state.
"""
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import p2026_common as C

STATEWIDE = {"U.S. House", "State Senate", "State House", "State School Board"}


def _key(r):
    return (r["office"], r["district"], re.sub(r"[^a-z]", "", r["candidate"].lower()))


def main():
    files = sorted(C.OUT_DIR.glob(f"{C.ELECTION_DATE}__ut__{C.ELECTION_TYPE}__*.csv"))
    seen = defaultdict(set)
    data = {}
    for f in files:
        with open(f, newline="") as fh:
            rd = csv.DictReader(fh)
            rows = list(rd)
            data[f] = (rd.fieldnames, rows)
        for r in rows:
            if r["office"] in STATEWIDE and r["party"] and r["candidate"] not in ("Over Votes", "Under Votes"):
                seen[_key(r)].add(r["party"])
    pmap = {k: next(iter(v)) for k, v in seen.items() if len(v) == 1}
    # canonical spelling = most common spelling per (office, district, letters-only name)
    spell = defaultdict(lambda: defaultdict(set))
    for f, (fields, rows) in data.items():
        county = f.name.split("__")[3]
        for r in rows:
            if r["office"] in STATEWIDE and r["candidate"] not in ("Over Votes", "Under Votes", "Write-ins"):
                spell[_key(r)][r["candidate"]].add(county)   # vote by distinct counties, not rows
    canon = {k: max(v.items(), key=lambda kv: (len(kv[1]), '.' in kv[0]))[0] for k, v in spell.items() if len(v) > 1}
    if canon:
        print("spelling harmonized:", {k[2]: v for k, v in canon.items()})
        for f, (fields, rows) in data.items():
            changed = False
            for r in rows:
                c = canon.get(_key(r)) if r["office"] in STATEWIDE else None
                if c and r["candidate"] != c:
                    r["candidate"] = c
                    changed = True
            if changed:
                with open(f, "w", newline="") as fh:
                    w = csv.DictWriter(fh, fieldnames=fields)
                    w.writeheader()
                    w.writerows(rows)
    amb = {k: v for k, v in seen.items() if len(v) > 1}
    if amb:
        print("ambiguous parties:", amb)
    total = 0
    for f, (fields, rows) in data.items():
        n = 0
        for r in rows:
            if r["office"] in STATEWIDE and not r["party"] and r["candidate"] not in ("Over Votes", "Under Votes", "Write-ins"):
                p = pmap.get(_key(r))
                if p:
                    r["party"] = p
                    n += 1
        if n:
            with open(f, "w", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=fields)
                w.writeheader()
                w.writerows(rows)
            total += n
            print(f"{f.name}: filled {n} parties")
    print("total filled:", total)


if __name__ == "__main__":
    main()
