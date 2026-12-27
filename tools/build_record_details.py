#!/usr/bin/env python3
"""Refresh the compact record index and individual record details from the public catalogue.

Each file is the record's row in ``data/records-index.json`` (written by the
catalogue and the canonical-record ingest), with four fields filled in:

* ``country``: the region or existing map colour group for a legacy record;
* ``document_id``: the source library document listing the record;
* ``person_url``: the person's catalogue page;
* ``research_date``: whether the compact index marks a research date.

Fields a file has that the row does not (map-lead details, reviewed-location
history) are kept. A file whose record is no longer in the index is left as it
is. The compact index retains leads referenced only by published map points
with an explicit map_only marker. Run with ``--check`` to report what would change.

    .venv/bin/python tools/build_record_details.py [--check]
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from tools.catalogue_location_regions import map_country
from tools.project_paths import atomic_write_text
from tools.record_exports import record_rows
RETIRED_URLS = Path("data/site/retired-record-urls.json")
RECORD_ID = re.compile(r"[0-9a-f]{16}")
LEGACY_PROVIDER_ID = re.compile(r"ancestry-\d+-\d+")
CURRENT_RECORD_ID = re.compile(r"[a-zA-Z0-9_-]+")
SOURCE_ID = re.compile(r"s-[0-9a-f]{16}")
NON_PUBLIC = ("private", "living", "likely_living", "withheld", "withdrawn")


def documents_by_record(web: Path) -> dict[str, set[str]]:
    owners = defaultdict(set)
    for path in sorted((web / "assets/v3/sources").glob("s-*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        for record in doc.get("records") or []:
            rid = isinstance(record, dict) and (record.get("id") or record.get("record_id"))
            if rid:
                owners[rid].add(doc["id"])
    return owners


def compact_row(detail: dict, previous: dict) -> dict:
    """The worker searches the catalogue's current person, place and date fields."""
    row = {k: previous[k] for k in ('canonical_source_ids', 'location_review', 'legacy_profile_id')
           if k in previous}
    if detail.get('native_merge_original_person'):
        row['native_merge_original_person'] = detail['native_merge_original_person']
    association = detail.get('association') or ''
    # Reviewed entries can carry extra per-person roles in their compact label.
    if association and (previous.get('association') or '').startswith(association + ' — '):
        association = previous['association']
    row.update(id=detail['record_id'], person=detail.get('person') or '', p=detail.get('catalogue_id') or '',
               year=detail.get('year') or '', y=detail.get('filter_year'),
               place=detail.get('record_location') or '', location_id=detail.get('location_id') or '',
               country=map_country(detail.get('region') or detail.get('country')),
               category=detail.get('record_category') or 'Other records', association=association,
               status=detail.get('evidence') or detail.get('source_status') or '',
               quality=detail.get('supporting_source_quality') or 'unknown',
               title=detail.get('source_title') or detail.get('supporting_source_title') or '',
               research_date=bool(detail.get('research_date')), document_id=detail.get('document_id'),
               citation=detail.get('supporting_source_status') or 'unresolved')
    return row


def _projection(web: Path):
    index = web / "assets/research/record-index.json"
    original = json.loads(index.read_text()) if index.is_file() else []
    compact = {row["id"]: row for row in original}
    current = set()
    if len(compact) != len(original):
        raise ValueError("Duplicate public record ID")
    if any(not CURRENT_RECORD_ID.fullmatch(rid) for rid in compact):
        raise ValueError("Unsafe public record ID")
    owners = documents_by_record(web)
    folder = web / "assets/research/records"
    counts: Counter = Counter()
    changed: dict[str, dict] = {}
    summaries = []
    for row in record_rows(web / 'data/records-index.json'):
        rid = row["record_id"]
        if not CURRENT_RECORD_ID.fullmatch(rid):
            raise ValueError("Unsafe public record ID")
        if rid in current:
            raise ValueError("Duplicate public record ID")
        current.add(rid)
        path = folder / f"{rid}.json"
        existing = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        brief = compact.get(rid, {})
        prior = existing or {}
        if any(item.get(flag) for item in (row, prior) for flag in NON_PUBLIC):
            raise ValueError(f'Non-public record in the current index: {rid}')
        candidates = owners.get(rid, set())
        linked = row.get('document_id') or prior.get('document_id') or brief.get('document_id')
        if candidates and linked not in candidates:
            linked = next(iter(candidates)) if len(candidates) == 1 else None
        detail = {**{k: v for k, v in prior.items() if k not in row and k != 'native_merge_original_person'}, **row,
                  "country": row.get("country") or map_country(row.get("region") or brief.get("country") or prior.get("country")),
                  "document_id": linked,
                  "person_url": f"/people/{row['catalogue_id']}.html" if row.get("catalogue_id")
                  else row.get("person_url") or (existing or {}).get("person_url"),
                  "research_date": bool(row.get("research_date", brief.get("research_date", prior.get("research_date"))))}
        summaries.append(compact_row(detail, brief))
        if detail == existing:
            continue
        changed[rid] = detail
        counts["new record files" if existing is None else "record files updated"] += 1
    # Existing map leads have their own public evidence and coordinates. They
    # do not become catalogue records simply because the map references them.
    mapped = set()
    for relative in ('assets/research/map-points.json', 'assets/v3/map-country-associations.json'):
        path = web / relative
        if path.is_file():
            mapped.update((item[0], item[1]) for point in json.loads(path.read_text())
                          for item in point['items'] if len(item) >= 2)
    for rid, previous in compact.items():
        if rid in current or (rid, previous.get('p')) not in mapped:
            continue
        path = folder / f'{rid}.json'
        detail = json.loads(path.read_text()) if path.is_file() else {}
        if (detail.get('record_id') != rid or detail.get('catalogue_id') != previous.get('p')
                or any(item.get(flag) for item in (detail, previous) for flag in NON_PUBLIC)):
            raise ValueError(f'Unverified map record: {rid}')
        summaries.append(dict(previous, map_only=True))
    return changed, counts, summaries if original != summaries else None


def build(web: Path) -> tuple[dict[str, dict], Counter]:
    """Return (detail files to write, counts) without writing anything."""
    changed, counts, _ = _projection(web)
    return changed, counts


def publish(web: Path, *, write=True) -> Counter:
    changed, counts, summaries = _projection(web)
    if summaries is not None:
        counts['compact_record_index'] += 1
    if write:
        folder = web / 'assets/research/records'
        folder.mkdir(parents=True, exist_ok=True)
        for rid, detail in changed.items():
            atomic_write_text(folder / f'{rid}.json', json.dumps(detail, ensure_ascii=False, separators=(',', ':')) + '\n')
        if summaries is not None:
            atomic_write_text(folder.parent / 'record-index.json', json.dumps(summaries, ensure_ascii=False, separators=(',', ':')) + '\n')
    return counts


def repair_legacy_lookups(web: Path) -> Counter:
    """Retain verified public record lookups after canonical publication."""
    from tools.source_collection_index import _safe_url

    counts: Counter = Counter()
    path = web.parent / RETIRED_URLS
    lookups = []
    if path.is_file():
        original = json.loads(path.read_text(encoding="utf-8")).get("record_lookups")
        if original:
            lookups.append(original)
    for additional in sorted(path.parent.glob('legacy-record-lookups-*.json')):
        lookups.append(json.loads(additional.read_text(encoding='utf-8')))
    bindings = {}
    for lookup in lookups:
        if not re.fullmatch(r"[0-9a-f]{64}", lookup["bundle_sha256"]):
            raise ValueError("Legacy record lookups require a verified release bundle")
        for old_id, (target_id, source_id, url) in lookup['records'].items():
            earlier = bindings.get(old_id)
            if (not (RECORD_ID.fullmatch(old_id) or LEGACY_PROVIDER_ID.fullmatch(old_id))
                    or not CURRENT_RECORD_ID.fullmatch(target_id)
                    or (earlier and earlier[1:3] != (source_id, url))
                    or not SOURCE_ID.fullmatch(source_id) or not url or _safe_url(url) != url):
                raise ValueError(f"Invalid legacy record lookup: {old_id}")
            if not earlier or lookup['published_on'] >= earlier[3]:
                bindings[old_id] = (target_id, source_id, url, lookup['published_on'])
    if not bindings:
        return counts

    def read(path):
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}

    # Only the reviewed lookup chains can supply an old or target ID here.
    wanted = set(bindings) | {target for target, *_ in bindings.values()}

    def lookup_rows(relative, key):
        path = web / relative
        if not path.is_file():
            return {}
        return {row[key]: row for row in record_rows(path) if row[key] in wanted}

    full = lookup_rows("data/records-index.json", "record_id")
    resolved = {}
    for old_id, (target_id, source_id, url, release) in bindings.items():
        if old_id in full:
            continue  # A formerly aliased ID can become the canonical indexed record again.
        visited = {old_id}
        while target_id in bindings and target_id not in full:
            if target_id in visited:
                raise ValueError('Cycle in verified legacy record lookups')
            visited.add(target_id)
            target_id, linked_source, linked_url, linked_release = bindings[target_id]
            if (linked_source, linked_url) != (source_id, url):
                raise ValueError('Legacy record lookup links distinct provider entries')
            release = max(release, linked_release)
        resolved[old_id] = (target_id, source_id, url, release)

    def unavailable(row):
        return any(row.get(key) for key in NON_PUBLIC) or row.get("publish_to_record_index") is False

    compact = lookup_rows("assets/research/record-index.json", "id")
    folder = web / "assets/research/records"
    for old_id, (target_id, source_id, url, release) in resolved.items():
        if old_id in full or old_id in compact:
            continue
        alias = folder / f"{old_id}.json"
        existing = read(alias)
        if existing.get("withdrawn"):
            continue
        owns_existing = existing.get("legacy_lookup_release") == release or (
            existing.get("record_id") == old_id and existing.get("source_url") == url
            and existing.get("document_id") == source_id and existing.get("superseded_by") in (None, target_id)
        )
        target = full.get(target_id, {})
        summary = compact.get(target_id, {})
        detail = read(folder / f"{target_id}.json")
        source = read(web / f"assets/v3/sources/{source_id}.json")
        source_records = {row.get("id") or row.get("record_id") for row in source.get("records", [])}
        if (target.get("source_url") != url or target.get("document_id") != source_id
                or summary.get("document_id") != source_id or detail.get("record_id") != target_id
                or detail.get("source_url") != url or detail.get("document_id") != source_id
                or source.get("url") != url or source.get("id") != source_id
                or source_records.isdisjoint((old_id, target_id))
                or (source.get("annotations") or {}).get("publication_withdrawal")
                or any(unavailable(row) for row in (target, summary, detail, source))):
            if owns_existing:
                alias.unlink()
                counts["removed_legacy_record_lookups"] += 1
            continue
        if existing.get("superseded_by") not in (None, target_id) and not existing.get("legacy_lookup_release"):
            continue

        payload = dict(target, record_id=old_id, canonical_record_id=target_id, superseded_by=target_id,
                       superseded_reason="Record lookup ID changed; the original provider entry is unchanged.",
                       legacy_lookup_release=release)
        if payload != existing:
            atomic_write_text(alias, json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
            counts["legacy_record_lookups"] += 1
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--web", type=Path, default=ROOT / "www")
    parser.add_argument("--check", action="store_true", help="report what would change; write nothing")
    args = parser.parse_args(argv)
    counts = publish(args.web, write=not args.check)
    print(json.dumps({"written": not args.check, **dict(sorted(counts.items()))}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
