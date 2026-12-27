"""Reproduce the Antrim marriage interval comparison in the Irish father audit.

Run with George Bushell's 1851 census PDF as the single argument. The file is
read locally with pdftotext. No household rows are retained or published.
"""
import csv
import hashlib
from pathlib import Path
from statistics import median
import subprocess
import sys

SHA256 = "9c9b9b77a4bf0a52ec496d5316aba66f82c1ed3ffa022060f402e33a12f3c790"


def read_returns(path):
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA256:
        raise ValueError("The supplied PDF differs from the edition used in the audit.")
    text = subprocess.check_output(
        ["pdftotext", "-layout", str(path), "-"], text=True, timeout=60
    )
    # A second head can open a new family under an existing house number.
    previous, group = None, 0
    for line in text.splitlines():
        if not line.strip().startswith("Antrim,"):
            continue
        row = [s.strip() for s in next(csv.reader([line.strip()]))]
        if len(row) != 19:
            raise ValueError("Unexpected column count in the census text.")
        if row[6] != "Occupant":
            continue
        address = tuple(row[:5])
        if address != previous or row[5] == "1" or row[10] == "Head":
            group += 1
        previous = address
        if row[8] != "M" or row[10] not in ("Head", "Son"):
            continue
        if not row[16].isdigit() or not int(row[16]) or not float(row[9]):
            continue
        age, year = int(float(row[9])), int(row[16])
        yield group, row[10], row[1], row[11], age, year


def compare(rows, minimum=15, birth_tolerance=0):
    heads, earliest = {}, {}
    initial = kept = 0
    for group, relation, _, job, age, year in rows:
        if relation == "Head":
            heads[group] = (age, year, job)
            continue
        if group not in heads:
            continue
        initial += 1
        older, first, _ = heads[group]
        if not all(minimum <= v <= 70 for v in (older + first - 1851, age + year - 1851)):
            continue
        if older - age < minimum or 1851 - age < first - birth_tolerance:
            continue
        kept += 1
        earliest[group] = min(year - first, earliest.get(group, year - first))
    intervals = list(earliest.values())
    farmers = [v for k, v in earliest.items() if heads[k][2] == "FARMER"]
    return initial, kept, intervals, farmers


def summary(values):
    return len(values), median(values), sum(v <= 21 for v in values)


if __name__ == "__main__":
    rows = list(read_returns(Path(sys.argv[1])))
    total, pairs, intervals, farmers = compare(rows)
    assert (total, pairs) == (68, 57)
    assert summary(intervals) == (56, 35, 1)
    assert summary(farmers) == (32, 34, 0)
    assert summary(compare(rows, birth_tolerance=1)[2]) == (58, 35, 1)
    assert summary(compare(rows, minimum=18)[2]) == (54, 34.5, 1)
    ages = [a + y - 1851 for _, r, p, j, a, y in rows
            if r == "Head" and p == "Rasharkin" and j == "FARMER"
            and 15 <= a + y - 1851 <= 70]
    assert (len(ages), median(ages), sum(a <= 20 for a in ages)) == (71, 26, 12)
    print(f"{total} pairs, {pairs} after checks, {len(intervals)} households.")
    print("Households, median years, intervals of 21 years or less")
    print("All", summary(intervals))
    print("Farmer heads", summary(farmers))
    print("Rasharkin farmer heads, median marriage age, aged about 20 or less")
    print(len(ages), median(ages), sum(a <= 20 for a in ages))
