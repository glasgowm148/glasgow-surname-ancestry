"""Keep public record downloads and the reader index on the same set of entries."""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack
import csv
import filecmp
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

FIELDS = (
    "record_id", "catalogue_id", "person", "profile_ids", "year", "filter_year",
    "region", "family_group", "subcluster", "evidence", "association", "note",
    "location_id", "record_location", "record_precision", "location_basis",
    "latitude", "longitude", "source_title", "source_url", "source_type",
    "source_status", "record_category", "place_url", "supporting_source_title",
    "supporting_source_url", "supporting_source_quality", "supporting_source_status",
    "supporting_source_reason", "export_version", "catalogue_generated", "catalogue_url",
)
EXTRA = ('family_group', 'subcluster', 'location_basis', 'latitude', 'longitude')
NAMES = ('records.csv', 'source-gaps.csv', 'source-review.csv')


def catalogue_scope(people, records):
    return (f"The public static catalogue contains {people:,} people index entries and {records:,} record entries. "
            "Use catalogue_id to distinguish entries. A profile can appear in more than one entry, "
            "and one document can support several records.")


def project_subject(row, retired, restored, *, field='catalogue_id'):
    """Follow a reviewed catalogue merge in either index, including its reversal."""
    old = row.get(field)
    original = row.get('native_merge_original_person') or old
    if original in retired or old in retired:
        target = retired[original if original in retired else old]
        row['native_merge_original_person'] = original
    elif original in restored and 'native_merge_original_person' in row:
        target = row.pop('native_merge_original_person')
    else:
        return False
    row[field] = target
    for key in ('person_url', 'catalogue_url'):
        if (row.get(key) or '').endswith(f'/people/{old}.html'):
            row[key] = row[key].removesuffix(f'{old}.html') + f'{target}.html'
    return old != target


def update_record_subjects(path, retired, restored):
    """Update the full public index without retaining the entire export."""
    if not path.is_file() or not (retired or restored):
        return 0
    changes = 0
    with TemporaryDirectory(dir=path.parent) as directory:
        output = Path(directory) / path.name
        with output.open('w', encoding='utf-8') as handle:
            handle.write('[')
            for index, row in enumerate(record_rows(path)):
                changes += project_subject(row, retired, restored)
                if index:
                    handle.write(',')
                handle.write(json.dumps(row, ensure_ascii=False, separators=(',', ':')))
            handle.write(']\n')
        if changes:
            output.replace(path)
    return changes


def record_rows(path: Path, *, block_size=131072, people_metadata=None):
    """Read a public index array, or the people array inside a bulk download.

    Keep one input block plus the current row in memory. Decode complete JSON
    values so embedded quotes, brackets and newlines are safe at block edges.
    """
    decoder = json.JSONDecoder()
    with path.open(encoding='utf-8-sig') as handle:
        buffer = ''
        offset = 0

        def more():
            nonlocal buffer, offset
            chunk = handle.read(block_size)
            if not chunk:
                return False
            buffer, offset = buffer[offset:] + chunk, 0
            return True

        def peek():
            nonlocal offset
            while True:
                while offset < len(buffer) and buffer[offset] in ' \t\r\n':
                    offset += 1
                if offset < len(buffer):
                    return buffer[offset]
                if not more():
                    return ''

        def take(token):
            nonlocal offset
            if peek() != token:
                raise ValueError(f'Expected {token!r} in {path}')
            offset += 1

        def value():
            nonlocal offset
            peek()
            while True:
                try:
                    result, end = decoder.raw_decode(buffer, offset)
                except json.JSONDecodeError:
                    if more():
                        continue
                    raise
                # raw_decode accepts a numeric prefix when the decimal or
                # exponent is split between two blocks of envelope metadata.
                if (end == len(buffer) or
                        (isinstance(result, (int, float)) and buffer[end] in '.eE')) and more():
                    continue
                offset = end
                return result

        def array():
            take('[')
            if peek() != ']':
                while True:
                    if peek() != '{':
                        raise ValueError(f'Expected a public record in {path}')
                    yield value()
                    if peek() == ']':
                        break
                    take(',')
            take(']')

        if people_metadata is None:
            yield from array()
        else:
            take('{')
            seen = set()
            while peek() != '}':
                if seen:
                    take(',')
                name = value()
                if not isinstance(name, str) or name in seen:
                    raise ValueError(f'Expected a unique field in {path}')
                seen.add(name)
                take(':')
                if name == 'people':
                    yield from array()
                else:
                    people_metadata[name] = value()
            take('}')
            if 'people' not in seen:
                raise ValueError(f'Missing people array in {path}')
        if peek():
            raise ValueError(f'Trailing data in {path}')


def refresh_rows(web: Path):
    """Keep CSV-only metadata solely for the same published entry and place."""
    csv_path = web / 'data/records.csv'
    previous = {}
    if csv_path.is_file():
        with csv_path.open(encoding='utf-8-sig', newline='') as handle:
            for row in csv.DictReader(handle):
                previous[_identity(row)] = {k: row.get(k, '') for k in EXTRA}
    health = web / 'health.json'
    metadata = json.loads(health.read_text()) if health.is_file() else {}
    for row in record_rows(web / 'data/records-index.json'):
        if any(row.get(key) for key in ('private', 'living', 'likely_living', 'withheld', 'withdrawn')):
            raise ValueError('Refusing a non-public record in the download')
        row = {**previous.get(_identity(row), {}), **row}
        row.setdefault('export_version', metadata.get('source_export', ''))
        row.setdefault('catalogue_generated', metadata.get('generated', ''))
        target = row.get('catalogue_url') or ''
        if target.startswith('/') and not target.startswith('//'):
            row['catalogue_url'] = 'https://glasgow.phenotype.dev' + target
        yield row


def _identity(row):
    return tuple(row.get(k) or '' for k in ('record_id', 'catalogue_id', 'source_url', 'location_id', 'record_location'))


def write_records(data: Path, rows) -> Counter:
    """Build all three downloads and byte-identical text mirrors in a single pass."""
    counts = Counter()
    seen = set()
    with TemporaryDirectory(dir=data) as directory:
        tmp = Path(directory)
        with ExitStack() as stack:
            writers = {}
            for filename in NAMES:
                handle = stack.enter_context((tmp / filename).open('w', encoding='utf-8-sig', newline=''))
                writers[filename] = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction='ignore')
                writers[filename].writeheader()
            for row in rows:
                rid = row['record_id']
                if not rid or rid in seen:
                    raise ValueError('Missing or duplicate record ID in public download')
                seen.add(rid)
                status = row.get('supporting_source_status')
                for filename in NAMES:
                    if filename == 'source-gaps.csv' and (status == 'explicit' or row.get('source_type') == 'explicit'):
                        continue
                    if filename == 'source-review.csv' and status not in {'candidate', 'unresolved'}:
                        continue
                    writers[filename].writerow(row)
                    counts[filename] += 1
        for filename in NAMES:
            shutil.copyfile(tmp / filename, tmp / (filename + '.txt'))
        for path in tmp.iterdir():
            target = data / path.name
            if not target.exists() or not filecmp.cmp(path, target, shallow=False):
                path.replace(target)
    return counts
