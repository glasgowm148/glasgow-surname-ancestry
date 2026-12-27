#!/usr/bin/env python3
"""Check that headline totals agree across the published data and pages.

Targeted additions can update the people data without regenerating every
summary, leaving pages that say 4,660 people while the data has 4,662.  This
check derives each total from the published search index and compares it with
people.json, health.json and the catalogue statistics.  ``--fix`` rewrites
only the numbers it verifies.

    .venv/bin/python tools/check_release_consistency.py [--fix] [--no-research]

It also runs tools/check_research_publication.py with its baseline, so the
release fails when research would not reach a reader (a new item only).
"""

from __future__ import annotations

from collections import Counter
import argparse
import csv
import json
import re
import sys
from pathlib import Path

try:
    from tools.about_pages import dossier_totals
    from tools.publish_retired_record_redirects import bookmark_issues
    from tools.record_exports import catalogue_scope, record_rows
except ModuleNotFoundError:
    from about_pages import dossier_totals
    from publish_retired_record_redirects import bookmark_issues
    from record_exports import catalogue_scope, record_rows

WEB = Path(__file__).resolve().parents[1] / "www"
PAGES = ("index.html", "about/index.html", "coverage/index.html", "records/index.html", "catalogue.html",
         "catalogue/index.html", "catalogue/advanced.html", "people/index.html", "status.html",
         "status/index.html", "statistics/index.html", "data/catalogue-statistics.json")


def expected_totals(*, problems=None, dossier_ids=None) -> tuple[dict[str, int], dict[str, int] | None]:
    try:
        from tools.catalogue_location_regions import regional_pairs
    except ModuleNotFoundError:
        from catalogue_location_regions import regional_pairs
    fields = ('id', 'needs_wikitree_update', 'family_root', 'has_original_record', 'profile_work_status',
              'birth_location', 'death_location', 'likely_living')
    index = [{key: row.get(key) for key in fields} for row in record_rows(WEB / "data/catalogue-search-index.json")]
    people_ids = Counter(row['id'] for row in index)
    if problems is not None and people_ids and None not in people_ids:
        if len(people_ids) != len(index):
            problems.append('Duplicate catalogue IDs in people search')
        people_file = WEB / 'data/people-index.json'
        if people_file.is_file():
            if Counter(p.get('catalogue_id') for p in record_rows(people_file)) != people_ids:
                problems.append('people-index.json catalogue IDs differ from people search')
            elif dossier_ids is not None and len(people_ids) == len(index):
                dossier_ids.extend(people_ids)
        download = WEB / 'data/people.csv'
        if download.is_file():
            with download.open(encoding='utf-8-sig', newline='') as handle:
                if Counter(p.get('catalogue_id') for p in csv.DictReader(handle)) != people_ids:
                    problems.append('people.csv catalogue IDs differ from people search')
    totals = {
        "Historical people": len(index),
        "WikiTree review entries": sum(bool(row.get("needs_wikitree_update")) for row in index),
        "Exported family roots": len({p["family_root"]["id"] for p in index if p.get("family_root")}),
        "People linked to a root": sum(1 for p in index if p.get("family_root")),
        "People with original evidence": sum(1 for p in index if p.get("has_original_record")),
        "Creation-ready profiles": sum(1 for p in index if p.get("profile_work_status") == "creation_ready"),
        "Cross-region life courses": sum(regional_pairs(index).values()),
    }
    source_links = None
    for label, filename in (("Mapped records", "records-index.json"), ("Research places", "places-index.json")):
        path = WEB / "data" / filename
        if path.exists():
            if label == "Research places":
                totals[label] = len(json.loads(path.read_text(encoding="utf-8")))
            if label == "Mapped records":
                compact = WEB / 'assets/research/record-index.json'
                compare = problems is not None and compact.is_file()
                expected, links = {}, Counter()
                missing_people = 0
                for row in record_rows(path):
                    links[row.get("supporting_source_status") or "unresolved"] += 1
                    if row.get('catalogue_id') and row['catalogue_id'] not in people_ids:
                        missing_people += 1
                    if compare:
                        expected[row['record_id']] = row.get('catalogue_id') or '', row.get('filter_year')
                source_links = dict(links)
                totals[label] = sum(links.values())
                if problems is not None and people_ids and None not in people_ids and missing_people:
                    problems.append(f'Records referring to absent catalogue IDs: {missing_people}')
                if compare:
                    actual, size = {}, 0
                    for row in record_rows(compact):
                        if not row.get('map_only'):
                            actual[row['id']] = row.get('p') or '', row.get('y')
                            size += 1
                    if len(expected) != totals[label] or len(actual) != size:
                        problems.append('Duplicate record IDs in the public indexes')
                    if expected != actual:
                        mismatch = sum(actual[rid] != expected[rid] for rid in actual.keys() & expected.keys())
                        problems.append(f"Compact record index: {len(expected.keys() - actual.keys())} missing, "
                                        f"{len(actual.keys() - expected.keys())} extra, {mismatch} person/year mismatches")
    return totals, source_links


STAT = r'(<strong>)([\d,]+)(</strong><span>{label}</span>)'
LLMS = re.compile(
    r"The public static catalogue contains [\d,]+ (?:historical or deceased individuals|people index entries) "
    r"and [\d,]+ (?:mapped record associations|record entries)\."
    r"(?: [\d,]+ likely-living profiles are withheld\.| Use catalogue_id [^\n]*?several records\.)?"
)
LEDE = re.compile(r"Search ([\d,]+) historical people")


def published_dossiers(dossier_ids: list[str]):
    """Stream current catalogue entries, excluding redirects and obsolete files."""
    for key in dossier_ids:
        if not key or Path(key).name != key:
            raise ValueError("Invalid catalogue ID")
        path = WEB / "people" / f"{key}.json"
        dossier = json.loads(path.read_bytes())
        if not isinstance(dossier, dict) or dossier.get("catalogue_id") != key:
            raise ValueError(f"{path.name} does not match its catalogue entry")
        yield dossier


def check(fix: bool) -> list[str]:
    problems = bookmark_issues(WEB)
    dossier_ids = []
    totals, expected_links = expected_totals(problems=problems, dossier_ids=dossier_ids)
    people = totals["Historical people"]
    # The home, coverage, status and records pages present the same units with different markup.
    patterns = [(label, re.compile(STAT.format(label=re.escape(label)))) for label in totals]
    patterns.extend([
        ("Cross-region life courses", re.compile(STAT.format(label="Born and died in different regions"))),
        ("WikiTree review entries", re.compile(r'(>)([\d,]+)( entries await WikiTree review)')),
        ("WikiTree review entries", re.compile(r'(>)([\d,]+)( profiles ranked by update priority)')),
        ("Historical people", re.compile(r'(Search )([\d,]+)( people by name)')),
        ("Historical people", re.compile(r'(The people index contains <strong>)([\d,]+)( (?:people|entries)</strong>)')),
    ])
    for name, label in (("Historical people", "People in the index"), ("Mapped records", "Record entries linked to people"),
                        ("Mapped records", "record entries"), ("Research places", "Places")):
        if name in totals:
            patterns.append((name, re.compile(r'(<strong(?: class="r-coverage-number")?>)([\d,]+)(</strong><(?:p|span)>' + label + r'</(?:p|span)>)')))
    if "Mapped records" in totals:
        patterns.extend([
            ("Mapped records", re.compile(r'(<strong(?: class="r-coverage-number")?>)([\d,]+)(</strong><(?:p|span)>Record entries</(?:p|span)>)')),
            ("Mapped records", re.compile(r'(<span>)([\d,]+)( (?:mapped documentary associations|record entries)</span>)')),
            ("Mapped records", re.compile(r'( people · )([\d,]+)( record entries(?: linked to people)? · )')),
        ])
    metadata = {}
    size = sum(1 for _ in record_rows(WEB / "data/people.json", people_metadata=metadata))
    for label, value in (("people.json people", size), ("people.json count", metadata.get("count", size))):
        if value != people:
            problems.append(f"{label}: {value:,} != search index {people:,}")
    manifest_path = WEB / "data/manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        datasets = {row["name"]: row["count"] for row in manifest["datasets"]}
        for name, label in (("people", "Historical people"), ("records", "Mapped records")):
            if label in totals and datasets.get(name) != totals[label]:
                actual = f"{datasets[name]:,}" if name in datasets else "missing"
                problems.append(f"manifest.json {name}: {actual} != {totals[label]:,}")
    health_path = WEB / "health.json"
    if health_path.exists():
        health = json.loads(health_path.read_text(encoding="utf-8"))
        counts = health.get("counts", {})
        changed = False
        # The targeted research and draft publishers both add notes after the full build.
        # A partial or inconsistent index must never become the basis for new totals.
        if "substantive_findings_files" in counts and dossier_ids:
            try:
                notes, duplicates, qualities = dossier_totals(published_dossiers(dossier_ids))
            except (OSError, AttributeError, KeyError, TypeError, ValueError) as exc:
                problems.append(f"Cannot verify published dossier totals: {exc}")
            else:
                for target, key, expected in (
                    (counts, "substantive_findings_files", notes),
                    (counts, "possible_duplicate_comparisons", duplicates),
                    (health, "evidence_quality", qualities),
                ):
                    if target.get(key) != expected:
                        problems.append(f"health.json {key}: {target.get(key)} != {expected}")
                        if fix:
                            target[key] = expected
                            changed = True
        for key, label in (("people", "Historical people"), ("records", "Mapped records"), ("places", "Research places")):
            expected = totals.get(label)
            if expected is not None and counts.get(key) not in (None, expected):
                problems.append(f"health.json {key}: {counts[key]:,} != {expected:,}")
                if fix:
                    counts[key] = expected
                    changed = True
        if expected_links is not None and health.get("source_links") != expected_links:
            problems.append(f"health.json source_links: {health.get('source_links')} != {expected_links}")
            if fix:
                health["source_links"] = expected_links
                changed = True
        if changed:
            health_path.write_text(json.dumps(health, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for relative in PAGES:
        path = WEB / relative
        if not path.exists():
            continue
        artifact = json.loads(path.read_text()) if path.suffix == '.json' else None
        page = original = artifact["html"] if artifact is not None else path.read_text(encoding="utf-8")
        if relative.startswith('status') and 'id="record-sources"' in page and expected_links is not None and health_path.is_file():
            try:
                from tools.about_pages import render_status_body, _replace_main
            except ModuleNotFoundError:
                from about_pages import render_status_body, _replace_main
            updated = _replace_main(page, render_status_body(health))
            if page != updated:
                problems.append(f'{relative} source breakdown differs from the current catalogue')
                page = updated
        page = (page.replace('>Mapped records</span>', '>Record entries</span>')
                .replace(' mapped documentary associations</span>', ' record entries</span>')
                .replace('Record entries linked to people', 'Record entries')
                .replace(' record entries linked to people · ', ' record entries · '))
        if relative == "records/index.html" and expected_links is not None:
            strip = re.search(r'<div class="records-status-strip"[^>]*>(.*?)<p id="records-scope"', page, re.S)
            if strip:
                displayed = sum(int(number.replace(",", "")) for number in re.findall(r'<strong>([\d,]+)</strong>', strip[1]))
                if displayed != totals["Mapped records"]:
                    problems.append(f"{relative} citation-status counts: {displayed:,} != {totals['Mapped records']:,}")
        for label, pattern in patterns:
            value = totals[label]
            for match in pattern.finditer(page):
                if int(match[2].replace(",", "")) != value:
                    problems.append(f"{relative} '{label}': {match[2]} != {value:,}")
            page = pattern.sub(lambda m, v=value: f"{m[1]}{v:,}{m[3]}", page)
        for match in LEDE.finditer(page):
            if int(match[1].replace(",", "")) != people:
                problems.append(f"{relative} lede: {match[1]} != {people:,}")
        page = LEDE.sub(f"Search {people:,} historical people", page)
        total = re.search(r'<strong id="catalogue-total">([\d,]+)</strong>', page)
        if total and int(total[1].replace(",", "")) != people:
            problems.append(f"{relative} header total: {total[1]} != {people:,}")
            page = page.replace(total[0], f'<strong id="catalogue-total">{people:,}</strong>')
        if fix and page != original:
            if artifact is not None:
                artifact['html'] = page
                page = json.dumps(artifact, ensure_ascii=False) + "\n"
            path.write_text(page, encoding="utf-8")
    llms = WEB / "llms.txt"
    if llms.exists() and "Mapped records" in totals:
        text = llms.read_text(encoding="utf-8")
        updated = LLMS.sub(catalogue_scope(people, totals["Mapped records"]), text)
        updated = updated.replace('/data/people.csv): one row per individual', '/data/people.csv): one row per catalogue entry')
        if updated != text:
            problems.append("llms.txt catalogue totals or row descriptions are stale")
            if fix:
                llms.write_text(updated, encoding="utf-8")
    return problems


def repair_totals() -> list[str]:
    """Report completed repairs and return discrepancies still present."""
    before = check(fix=True)
    if not before:
        return []
    remaining = check(fix=False)
    unresolved = set(remaining)
    for problem in before:
        if problem not in unresolved:
            print("fixed:", problem)
    return remaining


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fix", action="store_true", help="rewrite verified totals in place")
    parser.add_argument("--no-research", action="store_true", help="skip the research publication check")
    args = parser.parse_args()
    problems = repair_totals() if args.fix else check(fix=False)
    for problem in problems:
        print("MISMATCH:", problem)
    research_failed = False if args.no_research else research_check() != 0
    if problems or research_failed:
        sys.exit(1)
    print("Release totals consistent.")


def research_check() -> int:
    """Research written in findings.md, the register and the queue must reach the site."""
    root = WEB.parent
    if not (root / "data/wikitree/research-catalogue-cases.json").exists():
        print("Research publication check skipped: no research data here.")
        return 0
    try:
        from tools import check_research_publication as research
    except ModuleNotFoundError:
        sys.path.insert(0, str(root))
        from tools import check_research_publication as research
    return research.main(["--baseline", str(root / research.DEFAULT_BASELINE)])


if __name__ == "__main__":
    main()
