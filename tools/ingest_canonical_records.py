#!/usr/bin/env python3
"""Merge explicitly selected reviewed canonical records into public indexes.

Dry-run by default. Does not change people, dates, relationships or map points.
Existing source IDs are reused by provider identity; unrelated rows survive.
Finalization replays only canonical rows with publish_to_record_index=true.
Standalone replay (including Sources collections): --reviewed --apply. Explicit
--record-id/--source-file batches remain useful for review before opting in.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from copy import deepcopy
from datetime import date
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

from tools.project_paths import ROOT, atomic_write_text
from tools.record_exports import project_subject
from tools.catalogue_location_regions import map_country, vital_region
from tools.records_page import records_body
from tools.source_collection_index import _safe_url
from tools.repair_sources_page import SOURCE_INDEX_FIELDS, source_row
from tools.reader_metadata import RETIRED, browse_page, obsolete_browse_pages


def read(path):
    return json.loads(path.read_text())


def provider_key(row):
    """Findmypast tab/parameter variations identify the same provider record."""
    url = row.get('source_url') or row.get('url') or ''
    parsed = urlsplit(url)
    if parsed.hostname and re.fullmatch(r'(?:www\.)?findmypast\.(?:co\.uk|com|ie|com\.au)', parsed.hostname):
        query = parse_qs(parsed.query)
        # Newspaper image references can be prose ("5 October 1849, p. 3").
        # The issue and page URL identifies the image, even on a replay
        # where the source document has no provider_record_id field.
        if parsed.path.rstrip('/') == '/image-viewer' and query.get('issue') and not query.get('id'):
            return ('url', url)
        ident = (query.get('id') or [row.get('provider_record_id')])[0]
        if ident:
            return ('findmypast', ident)
    return ('url', url)


def entry_subjects(row):
    """People an entry names: canonical ``profiles`` keys or an index row's ``profile_ids``."""
    value = row.get('profiles') or row.get('profile_ids') or []
    if isinstance(value, dict):
        value = list(value)
    if isinstance(value, str):
        value = value.split('|')
    return frozenset(str(item).strip().casefold() for item in value if str(item).strip())


def archive_portal(provider):
    """The URL identifies a collection or register, rather than one specific entry."""
    if provider[0] != 'url':
        return False
    parsed = urlsplit(provider[1])
    # Maryland county microfilm links open a whole volume. Even the same
    # family can have several instruments in it (sale, debts, distribution).
    # Keep each reviewed record ID and its entry-specific source citation.
    if (parsed.hostname == 'guide.msa.maryland.gov'
            and parsed.path.casefold() == '/pages/item.aspx'
            and re.fullmatch(r'ID=CM[0-9]+-[0-9]+', parsed.query, re.I)
            and not parsed.fragment):
        return True
    if parsed.query or parsed.fragment:
        return False
    return ((parsed.hostname in {'scotlandspeople.gov.uk', 'www.scotlandspeople.gov.uk'}
             and parsed.path in {'', '/'})
            or (parsed.hostname == 'apps.proni.gov.uk'
                and parsed.path.casefold() == '/proninames_ie/searchpage.aspx'))


def scotlandspeople_search_form(provider):
    """A generic search form identifies neither a register page nor its entries."""
    if provider[0] != 'url':
        return False
    parsed = urlsplit(provider[1])
    return (parsed.hostname in {'scotlandspeople.gov.uk', 'www.scotlandspeople.gov.uk'}
            and parsed.path.startswith('/search-records/') and not parsed.query and not parsed.fragment)


def dated_index_year(row):
    """A name index can cite several years for the same research subjects."""
    if row.get('record_type') in {'Tax index', 'Testament index'} and entry_subjects(row):
        year = str(row.get('year') or '')
        if re.fullmatch(r'[1-9][0-9]{3}', year):
            return year
    return None


def entry_key(row):
    """A provider record id names one record; a page URL can hold many entries.

    On a page (any provider key other than a record id), the entry is told
    apart by the people it names, so two baptisms on one register page are two
    records rather than a conflict.
    """
    provider = provider_key(row)
    if provider[0] == 'findmypast':
        return provider
    if archive_portal(provider) or scotlandspeople_search_form(provider):
        return (*provider, row['record_id'])
    key = (*provider, entry_subjects(row))
    year = dated_index_year(row)
    return (*key, year) if year else key


def same_entry_rows(row, rows):
    """Existing rows that are the same entry as ``row`` (see :func:`entry_key`)."""
    provider = provider_key(row)
    previous = [r for r in rows if provider_key(r) == provider]
    if archive_portal(provider) or scotlandspeople_search_form(provider):
        return [r for r in previous if r['record_id'] == row['record_id']]
    if provider[0] == 'findmypast' or not entry_subjects(row):
        return previous
    matched = [r for r in previous if entry_subjects(r) == entry_subjects(row)]
    if year := dated_index_year(row):
        # Preserve stable IDs on corrections. Undated legacy rows remain
        # candidates, so an ambiguous match still requires review.
        matched = [r for r in matched if r['record_id'] == row['record_id']
                   or not r.get('filter_year') or str(r['filter_year']) == year]
    if not matched and len(previous) == 1 and not entry_subjects(previous[0]):
        return previous   # an earlier row that names nobody can only be this entry
    return matched


def merge(rows, supplied, key):
    by_id = {r[key]: r for r in supplied}
    if len(by_id) != len(supplied) or len({r[key] for r in rows}) != len(rows):
        raise ValueError(f"Duplicate {key}")
    return [by_id.pop(r[key], r) for r in rows] + list(by_id.values())


def merge_citations(rows, supplied):
    """A shared evidence item may retain a separate citation for each person."""
    def identity(row):
        return row['evidence_id'], row['person']

    by_id = {identity(row): row for row in supplied}
    if len(by_id) != len(supplied) or len({identity(row) for row in rows}) != len(rows):
        raise ValueError('Duplicate (evidence_id, person)')
    return [by_id.pop(identity(row), row) for row in rows] + list(by_id.values())


def reviewed_event_rows(events, selected):
    """Apply explicit per-profile source scope without changing recorded dates."""
    entries = defaultdict(list)
    for source in selected:
        for profile, detail in (source.get('profiles') or {}).items():
            entries[source['source_url'], profile.casefold()].append((source, detail))
    result = []
    for previous in events:
        matches = entries.get((previous.get('source_url'), str(previous.get('p', '')).casefold()), ())
        if matches and previous.get('record_id'):
            matches = [(s, d) for s, d in matches if s['record_id'] == previous['record_id']]
        elif matches:
            provider = provider_key(matches[0][0])
            if archive_portal(provider) or scotlandspeople_search_form(provider):
                matches = ()
        row = deepcopy(previous)
        if len(matches) == 1 and matches[0][1]:
            source, detail = matches[0]
            if detail.get('timeline_group') == 'Possible family records':
                row.update(kind='unresolved', research=True, event_type='identity_comparison',
                           status='possible', role=detail['role'], label='Possible record identity comparison',
                           note=detail['role'])
            elif source.get('event_role') == 'child born (indexed birth)':
                row.update(event_type='birth_index', role=detail['role'],
                           label='Indexed birth: ' + str(source.get('person') or ''),
                           note=source.get('note') or '')
            if row != previous:
                row.setdefault('source_scope_correction', {'previous': deepcopy(previous)})
        result.append(row)
    return result


def main_body(shell, body):
    result, count = re.subn(r'(<main\b[^>]*>)[\s\S]*?(</main>)',
                          lambda m: m[1] + body + m[2], shell, count=1, flags=re.I)
    if count != 1:
        raise ValueError("Maintained page shell has no main container")
    return result


READER = '<div id="v3-reader"'


def ensure_reader(page, doc):
    """Give a source page the standard reader container if it lacks one.

    Every source page carries ``<div id="v3-reader">``, where the reader script
    opens the record and other publishers (``publish_static_sources``) anchor
    their sections; a page made from the canonical block alone had none.
    """
    if READER in page:
        return page
    url = escape(doc.get('url') or '', quote=True)
    title = escape(' '.join((doc.get('title') or 'this source').split()))
    archive = f'<a href="{url}">Open the cited archive</a>' if url else ''
    reader = (f'{READER} aria-live="polite"><p class="r-loading">Opening the record, text and linked people…</p>'
              f'<noscript><p>This reading workspace needs JavaScript. The original citation is still available: '
              f'{title}.</p>{archive}</noscript></div>')
    result, count = re.subn(r'</main>', lambda _: reader + '</main>', page, count=1, flags=re.I)
    if count != 1:
        raise ValueError('Source page has no main container')
    return result


def repair_layout(root=ROOT):
    """Add the standard reader to every source page that lacks it; returns the pages changed."""
    web = Path(root) / 'www'
    changed = []
    for source in sorted((web / 'assets/v3/sources').glob('s-*.json')):
        page = web / 'sources' / source.stem / 'index.html'
        if page.is_file():
            text = page.read_text(encoding='utf-8')
            updated = ensure_reader(text, json.loads(source.read_text(encoding='utf-8')))
            if updated != text:
                page.write_text(updated, encoding='utf-8')
                changed.append(page.relative_to(web).as_posix())
    return changed


def _inline_source_note(text, site_root=None):
    """Escape source prose; link only safe external URLs or verified person pages."""
    text = str(text or '')
    parts, cursor = [], 0
    root = Path(site_root).resolve() if site_root is not None else None
    for match in re.finditer(r"\[([^\]\n]+)\]\(([^\s()]+)\)", text):
        parts.append(escape(text[cursor:match.start()]))
        label, url = match.groups()
        safe = False
        if not any(ord(c) < 32 or c in '\\<>\"\'' for c in url):
            local = re.fullmatch(r"/people/[a-z0-9][a-z0-9_.-]*\.html(?:#[A-Za-z0-9_-]+)?", url)
            if local and root is not None:
                target = (root / url.split('#', 1)[0].lstrip('/')).resolve()
                safe = target.is_relative_to(root) and target.is_file()
            else:
                try:
                    parsed = urlsplit(url)
                    safe = (parsed.scheme.lower() in {'http', 'https'} and bool(parsed.hostname)
                            and _safe_url(url) == url)
                except ValueError:
                    pass
        parts.append(f'<a href="{escape(url, quote=True)}">{escape(label)}</a>'
                     if safe else escape(match.group(0)))
        cursor = match.end()
    parts.append(escape(text[cursor:]))
    return ''.join(parts)


def source_page(shell, doc, *, existing=False, site_root=None):
    site_root = Path(site_root) if site_root is not None else None
    canonical_ids = set()
    for citation in doc.get('citations', []):
        for claim in citation.get('claims', []):
            canonical_ids.update(str(item) for item in (claim.get('subject_ids') or []) if item)
    for record in doc.get('records', []):
        profiles = record.get('profiles') or {}
        canonical_ids.update(str(item) for item in profiles if item)
    canonical_by_key = {item.casefold(): item for item in canonical_ids
                        if re.fullmatch(r"[A-Z][A-Za-z'-]+-\d+", item)}
    title = escape(' '.join(doc['title'].split()))
    start, end = '<!-- canonical-record-ingest:start -->', '<!-- canonical-record-ingest:end -->'
    outside = re.sub(re.escape(start) + r'[\s\S]*?' + re.escape(end), '', shell, count=1)
    secondary = '<p class="r-kicker">Source item</p><h2>' in shell
    heading = 'h2' if existing and (start not in shell or secondary or re.search(r'<h1\b', outside, re.I)) else 'h1'
    body = f'<header><p class="r-kicker">Source item</p><{heading}>{title}</{heading}></header>'
    body += f'<p><a href="{escape(doc["url"], quote=True)}">Inspect the provider record</a></p>'
    title_correction = (doc.get('annotations') or {}).get('title_correction')
    if title_correction:
        body += '<p><strong>Source-title correction:</strong> ' + escape(title_correction['reason']) + '</p>'
    withdrawal = (doc.get('annotations') or {}).get('publication_withdrawal')
    if withdrawal:
        body += '<p><strong>Attribution withdrawn:</strong> ' + escape(withdrawal['reason']) + '</p>'
    body += '<p>Reviewed source details and inspection limits are stated with each maintained record; an entry is not treated as an original image reading unless its assessment says so.</p>'
    for row in doc.get('records', []):
        body += '<article><h2>' + escape(' '.join((row.get('association') or row.get('name') or 'Record association').split())) + '</h2>'
        body += '<p>' + escape(' · '.join(str(row[k]) for k in ('date', 'place', 'country', 'status') if row.get(k))) + '</p>'
        body += '<p>' + _inline_source_note(row.get('note') or '', site_root) + '</p></article>'
    body += '<h2>Linked people and record roles</h2><ul>'
    for row in doc.get('citations', []):
        who = escape(row.get('name') or row.get('person') or 'Unnamed record subject')
        person = str(row.get('person') or '')
        local = site_root / 'people' / f'{person}.html' if site_root and person else None
        if person and local and local.is_file():
            who = f'<a href="/people/{escape(person, quote=True)}.html">{who}</a>'
        elif person:
            target = canonical_by_key.get(person.casefold())
            if target:
                who = f'<a href="https://www.wikitree.com/wiki/{escape(target, quote=True)}">{who}</a>'
        earlier = (title_correction and (row.get('source') or {}).get('title') == title_correction['previous'])
        label = '<strong>Earlier reading, superseded:</strong> ' if earlier else ''
        body += '<li>' + label + who + ': ' + _inline_source_note(row.get('assertion') or '', site_root) + '</li>'
    body += '</ul>'
    body = start + '<section aria-label="Reviewed canonical records">' + body + '</section>' + end
    if withdrawal:
        # A withdrawal must replace the old source body, including source-reader
        # blocks outside the canonical ingest section; a notice appended below
        # the stale account would still present the withdrawn dates as facts.
        result = main_body(shell, body)
    elif start in shell:
        result = re.sub(re.escape(start) + r'[\s\S]*?' + re.escape(end), lambda _: body, shell, count=1)
    elif existing:
        result = re.sub(r'</main>', lambda _: body + '</main>', shell, count=1, flags=re.I)
    else:
        result = main_body(shell, body)
    result = re.sub(r'<title>.*?</title>', lambda _: '<title>' + title + ' · Source library</title>', result, count=1, flags=re.S)
    result = re.sub(r'(<link\b[^>]*rel=["\']canonical["\'][^>]*href=)["\'][^"\']*["\']',
                    lambda m: m[1] + '"https://glasgow.phenotype.dev/sources/' + doc['id'] + '/"', result)
    result = re.sub(r'data-v3-source="[^"]*"', 'data-v3-source="' + doc['id'] + '"', result)
    result = re.sub(r'data-g-path="[^"]*"', 'data-g-path="/sources/' + doc['id'] + '/"', result, count=1)
    from tools.publish_static_sources import START as static_start, END as static_end, block as static_block
    if static_start in result:
        before, rest = result.split(static_start, 1)
        _, after = rest.split(static_end, 1)
        result = before + static_block(doc) + after
    return ensure_reader(result, doc)


def packed_source_index(sources):
    return {'fields': SOURCE_INDEX_FIELDS, 'rows': [[row.get(k) for k in SOURCE_INDEX_FIELDS] for row in sources]}


def source_browse_pages(web, sources):
    """The complete no-script source index, 100 rows a page, from the source index rows."""
    web = Path(web)
    browse = web / 'sources/browse/index.html'
    if not browse.exists():
        return {}
    shell = browse.read_text()
    header = re.search(r'<main\b[^>]*>\s*(<header\b[\s\S]*?</header>)', shell, re.I)
    if not header:
        raise ValueError('Maintained Sources browse header missing')
    ordered = sorted(sources, key=lambda r: (r.get('from') if r.get('from') is not None else 9999, r['title'].casefold()))
    pages = max(1, (len(ordered) + 99) // 100)
    def route(number):
        return '/sources/browse/' if number == 1 else f'/sources/browse/page-{number}.html'
    writes = {}
    for number in range(1, pages + 1):
        path = browse if number == 1 else browse.parent / f'page-{number}.html'
        current = path.read_text() if path.exists() else shell
        if RETIRED in current:
            current = shell
        previous = f'<a href="{route(number-1)}">← Previous</a>' if number > 1 else '<span></span>'
        following = f'<a href="{route(number+1)}">Next →</a>' if number < pages else '<span></span>'
        nav = f'<nav class="r-pagination" aria-label="Source index pages">{previous}<span>Page {number} of {pages} · {len(ordered):,} references</span>{following}</nav>'
        body = header[1] + nav + ''.join(source_row(r) for r in ordered[(number-1)*100:number*100]) + nav
        rendered = main_body(current, body)
        writes[path] = browse_page(rendered, route(number))
    writes.update(obsolete_browse_pages(browse.parent, pages))
    return writes


def reconcile_record_subjects(web, full, compact, public):
    """Keep targeted imports aligned with explicit published merge receipts."""
    active = {person['id'] for person in public}
    retired = {}
    subjects = {row.get('native_merge_original_person') or row.get('catalogue_id') for row in full}
    for slug in subjects - active:
        if not slug or not re.fullmatch(r'record-[a-zA-Z0-9_-]+', slug):
            continue
        path = web / 'people' / (slug + '.json')
        if not path.is_file():
            continue
        receipt = read(path)
        target = receipt.get('native_merge_redirect')
        if (receipt.get('id') == slug and target in active
                and receipt.get('redirect_to') == f'/people/{target}.json'):
            retired[slug] = target
    for row in full:
        project_subject(row, retired, active)
    for row in compact:
        project_subject(row, retired, active, field='p')


def historical_date(row, rid):
    """Check a reviewed record's historical publication bound and display date."""
    year = row.get('year')
    if isinstance(year, str) and re.fullmatch(r'[0-9]{4}', year):
        year = int(year)
    current_year = date.today().year
    undated = 'year' in row and year is None and row.get('date_status') == 'undated'
    if undated:
        basis = row.get('historical_basis')
        source = basis.get('source_url') if isinstance(basis, dict) else None
        explanation = (basis.get('reason') or basis.get('explanation')) if isinstance(basis, dict) else None
        event = basis.get('latest_event_year') if isinstance(basis, dict) else None
        birth = basis.get('latest_birth_year') if isinstance(basis, dict) else None
        valid_year = lambda value: isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= current_year
        if (not isinstance(source, str) or _safe_url(source) != source
                or not isinstance(explanation, str) or not explanation.strip()
                or (event is not None and (not valid_year(event) or event > 1900))
                or (birth is not None and (not valid_year(birth) or birth >= current_year - 120))
                or (event is None and birth is None)):
            raise ValueError(f'{rid}: undated record requires a sourced historical event or birth bound and explanation')
        date_label = row.get('date', 'Undated')
        if not isinstance(date_label, str) or not date_label.strip() or any(ord(c) < 32 for c in date_label) or len(date_label) > 120:
            raise ValueError(f'{rid}: invalid undated display label')
        date_label = date_label.strip()
    elif not isinstance(year, int) or isinstance(year, bool) or not 1 <= year <= current_year or row.get('date_status') == 'undated':
        raise ValueError(f'{rid}: explicit historical record year required')
    elif year > 1900:
        basis = row.get('historical_basis') or {}
        latest_birth = basis.get('latest_birth_year') if isinstance(basis, dict) else None
        birth_source = basis.get('source_url') if isinstance(basis, dict) else None
        if (not isinstance(latest_birth, int) or isinstance(latest_birth, bool)
                or not 1 <= latest_birth < current_year - 120 or latest_birth > year
                or not birth_source or _safe_url(birth_source) != birth_source):
            raise ValueError(f'{rid}: post-1900 event requires a sourced historical birth bound')
    if not undated:
        date_label = row.get('date') or str(year)
    return year, undated, date_label


def plan(root: Path, record_ids: list[str], *, defer_unpublished_profiles=False):
    """Validate the complete batch before returning any proposed writes.

    With ``defer_unpublished_profiles`` a reviewed record whose profile is
    only a catalogue draft not yet published is still listed, without the
    profile link; the draft ID stays in ``pending_profile_ids`` so a later
    replay links it once the page exists. The default refuses such rows.
    """
    root = Path(root)
    web = root / 'www'
    canonical = read(root / 'research/canonical_records.json')
    lookup = {r['record_id']: r for r in canonical}
    if len(lookup) != len(canonical) or len(set(record_ids)) != len(record_ids):
        raise ValueError('Duplicate canonical or selected record IDs')
    if not record_ids or set(record_ids) - lookup.keys():
        raise ValueError('Select existing canonical record IDs explicitly')
    public = read(web / 'data/catalogue-search-index.json')
    destinations = {str(key).casefold(): p for p in public
                    for key in [p['id'], *p.get('profile_ids', [])]}
    full = read(web / 'data/records-index.json')
    # Index the existing entries once: a full release replays thousands of
    # reviewed records against this unchanged input before merging any rows.
    full_by_provider = defaultdict(list)
    full_by_id = defaultdict(list)
    entries_by_page = defaultdict(list)
    selected_ids = set(record_ids)
    for candidate in canonical:
        if candidate['record_id'] in selected_ids or candidate.get('publish_to_record_index') is True:
            entries_by_page[provider_key(candidate)].append(candidate)
    for existing in full:
        full_by_provider[provider_key(existing)].append(existing)
        full_by_id[existing['record_id']].append(existing)
    compact = read(web / 'assets/research/record-index.json')
    sources = read(web / 'assets/v3/source-index.json')
    first_source_by_id = {}
    for source in sources:
        first_source_by_id.setdefault(source['id'], source)
    # Provider lookup needs every source URL, but keeping every full source
    # document resident makes planning a large corpus unnecessarily costly.
    # Read each document for its URL, retain only lightweight lookup state,
    # then load full documents lazily for selected identities below.
    source_ids = list(dict.fromkeys(s['id'] for s in sources))
    source_id_set = set(source_ids)
    url_ids = {}
    for sid in source_ids:
        doc = read(web / f'assets/v3/sources/{sid}.json')
        if doc.get('url'):
            provider = provider_key(doc)
            if archive_portal(provider):
                for record_id in {r.get('id') for r in doc.get('records', [])}:
                    url_ids.setdefault((*provider, record_id), []).append(sid)
            else:
                url_ids.setdefault(provider, []).append(sid)
        del doc
    docs = {}
    source_template = next(iter(sorted((web / 'sources').glob('s-*/index.html'))), None)
    if source_template is None:
        raise ValueError('Existing maintained source-reader shell required')
    writes = {}
    new_full, new_compact, selected_docs = [], [], set()
    source_records = {}
    retired_generated_members = {}
    record_aliases = set()
    seen_providers = set()
    for rid in record_ids:
        row = lookup[rid]
        if not re.fullmatch(r'[a-zA-Z0-9_-]+', rid):
            raise ValueError('Unsafe record ID')
        if not row.get('reviewed_on') or not row.get('provenance') or not row.get('status'):
            raise ValueError(f'{rid}: reviewed date, provenance and assessment required')
        date.fromisoformat(row['reviewed_on'])
        if row.get('private') or row.get('living') or row.get('likely_living'):
            raise ValueError(f'{rid}: non-public subject')
        url = row.get('source_url')
        if not url or _safe_url(url) != url:
            raise ValueError(f'{rid}: safe public provider URL required')
        provider = provider_key(row)
        if provider[0] == 'findmypast' and row.get('provider_record_id') and row['provider_record_id'] != provider[1]:
            raise ValueError(f'{rid}: provider ID disagrees with transcript URL')
        if entry_key(row) in seen_providers:
            raise ValueError(f'{rid}: duplicate selected provider record')
        seen_providers.add(entry_key(row))
        retired_ids = row.get('supersedes_public_record_ids', [])
        if (not isinstance(retired_ids, list)
                or any(not isinstance(item, str) or not re.fullmatch(r'[a-zA-Z0-9_-]+', item)
                       or item == rid for item in retired_ids)
                or len(set(retired_ids)) != len(retired_ids)
                or (retired_ids and not row.get('public_record_replacement_reason'))):
            raise ValueError(f'{rid}: public record replacements need explicit IDs and a reason')
        for retired in retired_ids:
            originals = full_by_id.get(retired, ())
            if not originals:
                alias = web / f'assets/research/records/{retired}.json'
                originals = [read(alias)] if alias.is_file() else []
            if not originals or any(provider_key(item) != provider for item in originals):
                raise ValueError(f'{rid}: replacement record {retired} has a different or missing source')
            record_aliases.add(retired)
        previous_rows = [item for item in same_entry_rows(row, full_by_provider.get(provider, ()))
                         if item['record_id'] not in retired_ids]
        if (len(previous_rows) == 1 and not entry_subjects(previous_rows[0])
                and provider[0] == 'url' and len(entries_by_page[provider]) > 1
                and not archive_portal(provider) and not scotlandspeople_search_form(provider)):
            # One unnamed legacy row cannot give its ID to every entry on a
            # shared page. Only re-use it for an exact ID or a unique match
            # on both its reviewed description and its source title.
            old = previous_rows[0]
            matches = [r for r in entries_by_page[provider] if r['record_id'] == old['record_id']]
            if not matches:
                matches = [r for r in entries_by_page[provider] if all(
                    old.get(field) and old[field] == r.get(field) for field in ('association', 'source_title'))]
            if len(matches) != 1:
                raise ValueError(f'{rid}: ambiguous unnamed record on a shared page')
            if matches[0]['record_id'] != rid:
                previous_rows = []
        if len(previous_rows) > 1:
            raise ValueError(f'{rid}: multiple existing record IDs for this entry; review required')
        if previous_rows:
            rid = previous_rows[0]['record_id']
            if not re.fullmatch(r'[a-zA-Z0-9_-]+', rid):
                raise ValueError('Unsafe existing record ID')
            if rid != row['record_id']:
                aliases = full_by_id.get(row['record_id'], ())
                if any(provider_key(r) != provider for r in aliases):
                    raise ValueError('Canonical record alias has a different source URL')
                record_aliases.add(row['record_id'])
        year, undated, date_label = historical_date(row, rid)
        # A general archive search screen is not a shared source. Keep any
        # existing document for this record, otherwise give it its own page.
        portal = archive_portal(provider)
        source_key = (*provider, rid) if portal else provider
        ids = url_ids.get(source_key, [])
        if len(ids) > 1:
            # One register image can have several citation pages. Replay an
            # entry only on its unique existing source, leaving the other
            # citations and entries on the same image where they are.
            variants = [read(web / f'assets/v3/sources/{sid}.json') for sid in ids]
            exact = [doc for doc in variants if doc.get('url') == url]
            owners = [doc for doc in exact if any(
                record.get('id') in {rid, row['record_id']} for record in doc.get('records', [])
            )]
            if provider[0] == 'url' and len(owners) == 1 and not owners[0].get('is_collection'):
                ids = [owners[0]['id']]
            elif (provider[0] == 'findmypast' and len(exact) == 1
                  and not any(doc.get('records') or doc.get('events') or doc.get('is_collection')
                              for doc in variants if doc is not exact[0])):
                # A provider record ID can also have citation-only tab variants.
                ids = [exact[0]['id']]
            else:
                raise ValueError(f'{rid}: ambiguous existing exact-URL source IDs')
        source_identity = url + '\0' + rid if portal else url
        sid = ids[0] if ids else 's-' + sha256(source_identity.encode()).hexdigest()[:16]
        if sid in docs or sid in source_id_set:
            # Exact provider matches are loaded for enrichment. A generated
            # ID may already belong to another source, so read that one row
            # only when needed to preserve the collision guard.
            existing_doc = docs.get(sid)
            if existing_doc is None:
                existing_doc = read(web / f'assets/v3/sources/{sid}.json')
            if provider_key(existing_doc) != provider or (portal and not ids):
                raise ValueError('Source ID collision')
            docs[sid] = existing_doc
        # A later record on this image must resolve its own source independently.
        url_ids.setdefault(source_key, [sid])
        doc = docs.setdefault(sid, {'id': sid, 'title': row.get('source_title') or row.get('association') or rid,
                                  'url': url, 'reference': row.get('provider_record_id') or rid,
                                  'repository': '', 'grouping_basis': 'reviewed record ID' if portal else 'exact source URL',
                                  'members': [], 'citations': [], 'records': [], 'events': [],
                                  'transcription': None, 'image': None, 'annotations': {},
                                  'is_collection': False, 'date_basis': 'reviewed undated' if undated else 'reviewed record year'})
        prior_title = row.get('source_title_supersedes')
        if prior_title:
            corrected_title = row.get('source_title')
            reason = row.get('source_title_correction_reason')
            if (not isinstance(prior_title, str) or not corrected_title or not reason
                    or doc['title'] not in {prior_title, corrected_title}):
                raise ValueError(f'{rid}: source-title correction needs the reviewed previous title and reason')
            doc['title'] = corrected_title
            doc.setdefault('annotations', {})['title_correction'] = dict(
                previous=prior_title, corrected=corrected_title, reason=reason)
            for citation in doc.get('citations', []):
                if (citation.get('source') or {}).get('title') == prior_title:
                    prefix = 'Earlier source reading, superseded — '
                    if not str(citation.get('type') or '').startswith(prefix):
                        citation['type'] = prefix + (citation.get('type') or 'Citation')
        if rid != row['record_id']:
            # The exact-entry match above retained a published stable ID.
            # Its earlier canonical ID is an alias, not a second event.
            doc['records'] = [r for r in doc.get('records', []) if r['id'] != row['record_id']]
        context = row.get('profiles') or {}
        linked, pending = [], []
        for ident, assessment in context.items():
            person = destinations.get(ident.casefold())
            if not person or not (web / f'people/{person["id"]}.html').is_file():
                if defer_unpublished_profiles:
                    pending.append(ident)
                    continue
                raise ValueError(f'{rid}: profile destination is not public: {ident}')
            role = assessment.get('role') if isinstance(assessment, dict) else ''
            if not role:
                raise ValueError(f'{rid}: explicit per-profile role required')
            linked.append((person, role))
        label = row.get('association') or rid
        source_title = row.get('source_title') or label
        # The inspected image does not turn a compiled history into a primary
        # record, nor should ingestion relabel a reviewed manuscript derivative.
        reviewed_quality = row.get('source_quality')
        quality = ('original' if reviewed_quality in {'original', 'original_manuscript', 'original_register'}
                   else 'secondary' if reviewed_quality in {'secondary', 'late_compiled_history'}
                   else 'derivative')
        qualification = '; '.join(p['name'] + ': ' + role for p, role in linked)
        pending_note = ('Catalogue profile not yet published; the link follows when its page exists.' if pending else '')
        note = ' '.join(filter(None, [row.get('note'), qualification, pending_note, 'Reviewed ' + row['reviewed_on'] + '; ' + row['provenance']]))
        category = row.get('record_category') or ('Births and baptisms' if '/BAP/' in str(row.get('provider_record_id')) or 'baptis' in label.lower()
                    else 'Deaths and burials' if re.search(r'\b(?:burials?|buried|deaths?|obituar(?:y|ies))\b', label, re.I) or '/BUR/' in str(row.get('provider_record_id')) else 'Other records')
        # A subject's surname (Glasgow) is not a Scottish jurisdiction signal.
        geography = str(row.get('place') or '').strip()
        country = str(row.get('country') or vital_region(geography)).strip().casefold()
        if not country:
            locality = geography.split(',')[-1].strip().casefold()
            country = ('united states' if locality in {'ohio', 'pennsylvania'} else
                       'south africa' if locality == 'south africa' else
                       'scotland' if locality in {'glasgow', 'edinburgh', 'midcalder', 'kirkliston', 'leith', 'cambusnethan', 'kilmarnock'} else 'other')
        # A candidate link is navigation, never identification with the subject.
        slug = linked[0][0]['id'] if linked else ''
        person_url = '/people/' + slug + '.html' if slug else '/sources/' + sid + '/'
        person_label = row.get('person') or label
        if row.get('person') and any('candidate' in role.casefold() for _, role in linked):
            person_label += ' (candidate identity)'
        record = dict(record_id=rid, provider_record_id=row.get('provider_record_id'), catalogue_id=slug, person=person_label,
                      profile_ids=' | '.join(context), year=date_label,
                      filter_year=year, region=country.title(), record_category=category,
                      association=label, note=note, location_id='', record_location=row.get('place') or '',
                      record_precision=row.get('record_precision') or 'Provider transcript place; not geocoded', evidence=row['status'],
                      catalogue_url=person_url, person_url=person_url, place_url='', source_title=source_title,
                      source_url=url, source_type='Reviewed canonical record', source_status=row['status'],
                      supporting_source_title=source_title, supporting_source_url=url, supporting_source_quality=quality,
                      supporting_source_status='explicit', supporting_source_reason=row['status'],
                      country=country, research_date=False, document_id=sid, profile_context=deepcopy(context),
                      provenance=row['provenance'])
        if pending:
            record['pending_profile_ids'] = pending
        if undated:
            record['date_status'] = 'undated'
            record['historical_basis'] = deepcopy(row['historical_basis'])
        elif year > 1900:
            record['historical_basis'] = deepcopy(row['historical_basis'])
        previous = next(iter(full_by_id.get(rid, ())), None)
        if previous and provider_key(previous) != provider:
            raise ValueError(f'{rid}: existing record has a different source URL')
        new_full.append(record)
        new_compact.append(dict(id=rid, person=person_label, p=slug, year=record['year'], y=year,
                                place=record['record_location'], location_id='', country=map_country(country),
                                category=category, association=label + (' — ' + qualification if qualification else ''),
                                status=row['status'], quality=quality, title=source_title,
                                research_date=False, document_id=sid, citation='explicit'))
        source_records.setdefault(sid, []).append(dict(id=rid, person=slug, name=label, year=year, country=country.title(),
                                  date=record['year'], date_status='undated' if undated else 'dated',
                                  place=record['record_location'], association=label, note=note, status=row['status']))
        citations = []
        for person, role in linked or [({}, 'No identified catalogue person')]:
            eid = 'E-' + sha256((rid + '|' + person.get('id', '')).encode()).hexdigest()[:16]
            citations.append(dict(evidence_id=eid, person=person.get('id', ''), name=person.get('name', label),
                                  type=label, date=record['year'], place=record['record_location'],
                                  assertion=role + '. ' + note, status='unassessed', quality=quality,
                                  source={'title': source_title, 'url': url, 'reference': doc['reference']}, claims=[]))
        # Recognize this entry's generated citations directly: the public
        # record may already have been refreshed while source bindings are stale.
        # Never infer ownership from another entry's citation or a manual ID.
        current_people = {p['id'] for p, _ in linked} if linked else {''}
        previous_citations = doc.get('citations', [])
        if retired_ids:
            # An explicit reviewed replacement can retire an old catalogue
            # occurrence, including its generated claims. Handwritten claims
            # and other entries on the source remain protected.
            retired_citations = [c for c in previous_citations
                                 if (c.get('source') or {}).get('reference') in retired_ids
                                 or (isinstance(c.get('person'), str) and any(
                                     c.get('evidence_id') == 'E-' + sha256(
                                         (prior + '|' + c['person']).encode()).hexdigest()[:16]
                                     for prior in retired_ids))]
            for citation in retired_citations:
                if any(not isinstance(claim, dict) or claim.get('provenance') != 'mapped_record'
                       for claim in citation.get('claims', [])):
                    raise ValueError(f'{rid}: replacement citation has non-generated claims; review required')
                history = doc.setdefault('annotations', {}).setdefault('superseded_citations', [])
                if citation not in history:
                    history.append(deepcopy(citation))
                if citation.get('person'):
                    retired_generated_members.setdefault(sid, set()).add(citation['person'])
            previous_citations = [c for c in previous_citations if c not in retired_citations]
            doc['citations'] = previous_citations
            retired_records = [r for r in doc.get('records', []) if r.get('id') in retired_ids]
            for prior in retired_records:
                history = doc.setdefault('annotations', {}).setdefault('superseded_records', [])
                if prior not in history:
                    history.append(deepcopy(prior))
            doc['records'] = [r for r in doc.get('records', []) if r.get('id') not in retired_ids]
        superseded = []
        for citation in previous_citations:
            person_id = citation.get('person')
            if not isinstance(person_id, str) or person_id in current_people:
                continue
            generated_id = 'E-' + sha256((rid + '|' + person_id).encode()).hexdigest()[:16]
            if citation.get('evidence_id') == generated_id:
                if citation.get('claims'):
                    raise ValueError(f'{rid}: retiring generated citation has attached claims; review required')
                superseded.append(citation)
        if superseded:
            history = doc.setdefault('annotations', {}).setdefault('superseded_citations', [])
            for citation in superseded:
                if citation not in history:
                    history.append(deepcopy(citation))
                if citation['person']:
                    retired_generated_members.setdefault(sid, set()).add(citation['person'])
            doc['citations'] = [c for c in previous_citations if c not in superseded]
        doc['citations'] = merge_citations(doc.get('citations', []), citations)
        doc['members'] = list(dict.fromkeys([*doc.get('members', []), *(p['id'] for p, _ in linked)]))
        selected_docs.add(sid)
        writes[web / f'assets/research/records/{rid}.json'] = record
        # Discovery catalogue item URLs identify a single case. A verified
        # transfer can retain a stable public ID while leaving its prior
        # canonical lookup in circulation with the old owner.
        prior_alias = web / f'assets/research/records/{row["record_id"]}.json'
        discovery = urlsplit(url)
        retired_subject = row.get('retired_catalogue_id')
        owner = row.get('canonical_profile_id')
        if (rid != row['record_id'] and prior_alias.is_file()
                and discovery.hostname == 'discovery.nationalarchives.gov.uk'
                and re.fullmatch(r'/details/r/[CD]\d+/?', discovery.path)
                and retired_subject and owner and set(context) == {owner}):
            old_alias = read(prior_alias)
            if (provider_key(old_alias) == provider
                    and old_alias.get('record_id') == row['record_id']
                    and (entry_subjects(old_alias) == {retired_subject.casefold()}
                         or old_alias.get('canonical_record_id') == rid)):
                writes[prior_alias] = {
                    **record, 'record_id': row['record_id'], 'canonical_record_id': rid,
                    'superseded_by': rid, 'superseded_on': row['reviewed_on'],
                    'superseded_reason': 'Reviewed record retained at its stable public ID.',
                }
        for retired in retired_ids:
            # Old record lookups remain usable and expose the corrected
            # binding; original occurrence/citation context stays in history.
            writes[web / f'assets/research/records/{retired}.json'] = {
                **record, 'record_id': retired, 'canonical_record_id': rid,
                'superseded_by': rid, 'superseded_on': row['reviewed_on'],
                'superseded_reason': row['public_record_replacement_reason'],
            }
    full = merge([r for r in full if r['record_id'] not in record_aliases], new_full, 'record_id')
    compact = merge([r for r in compact if r['id'] not in record_aliases], new_compact, 'id')
    source_rows = []
    for sid in selected_docs:
        doc = docs[sid]
        doc['records'] = merge(doc.get('records', []), source_records[sid], 'id')
        active_people = {c.get('person') for c in doc['citations'] if c.get('person')}
        active_people.update(r.get('person') for r in doc['records'] if r.get('person'))
        retired = retired_generated_members.get(sid, set())
        doc['members'] = [member for member in doc['members']
                          if member not in retired or member in active_people]
        doc['record_count'], doc['citation_count'] = len(doc['records']), len(doc['citations'])
        years = [r['year'] if isinstance(r.get('year'), int) and not isinstance(r['year'], bool)
                 else int(str(r['date'])[:4])
                 for r in doc['records'] if r.get('date_status') != 'undated'
                 and ((isinstance(r.get('year'), int) and not isinstance(r['year'], bool))
                      or re.match(r'^\d{4}(?!\d)', str(r.get('date', ''))))]
        has_undated = any(r.get('year') is None for r in doc['records'])
        doc['date_basis'] = ('reviewed record years with undated records' if has_undated and years else
                             'reviewed undated' if has_undated else 'reviewed record year')
        old = first_source_by_id.get(sid, {})
        # Preserve maintained bounds for ordinary dated sources. When an
        # undated record is present, only actual record years may bound it.
        bounds = years if has_undated else [*years, *([old['from']] if old.get('from') is not None else []),
                                              *([old['to']] if old.get('to') is not None else [])]
        source_rows.append({**old, 'id': sid, 'title': doc['title'], 'members': doc['members'],
                            'records': doc['record_count'], 'citations': doc['citation_count'],
                            'from': min(bounds) if bounds else None,
                            'to': max(bounds) if bounds else None,
                            'image': bool(doc.get('image')), 'transcription': bool(doc.get('transcription')),
                            'basis': doc.get('grouping_basis', 'exact source URL'), 'date_basis': doc.get('date_basis', '')})
        writes[web / f'assets/v3/sources/{sid}.json'] = doc
        page = web / f'sources/{sid}/index.html'
        shell = page.read_text() if page.exists() else source_template.read_text()
        writes[page] = source_page(shell, doc, existing=page.exists(), site_root=web)
    sources = merge(sources, sorted(source_rows, key=lambda r: r['id']), 'id')
    reconcile_record_subjects(web, full, compact, public)
    writes[web / 'data/records-index.json'] = full
    writes[web / 'assets/research/record-index.json'] = compact
    event_path = web / 'assets/research/event-index.json'
    if event_path.exists():
        writes[event_path] = reviewed_event_rows(read(event_path), [lookup[rid] for rid in record_ids])
    writes[web / 'assets/v3/source-index.json'] = sources
    writes[web / 'assets/v3/source-index-packed.json'] = packed_source_index(sources)
    writes[web / 'records/index.html'] = main_body((web / 'records/index.html').read_text(), records_body(full))
    writes.update(source_browse_pages(web, sources))
    return writes


def apply(root, record_ids, *, refresh_sources=True, defer_unpublished_profiles=False):
    writes = plan(root, record_ids, defer_unpublished_profiles=defer_unpublished_profiles)
    if refresh_sources:
        from tools.build_source_collections import ready
        if not ready(Path(root) / 'www'):
            raise ValueError('Maintained Sources collection inputs are incomplete; no writes applied')
    changed = 0
    for path, value in writes.items():
        content = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n'
        if not path.exists() or path.read_text() != content:
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(path, content)
            changed += 1
    if refresh_sources:
        from tools.build_source_collections import repair
        repair(Path(root) / 'www')
    return {'selected_records': len(record_ids), 'changed_files': changed}


def reviewed_record_ids(root=ROOT):
    path = Path(root) / 'research/canonical_records.json'
    if not path.exists():
        return []
    rows = read(path)
    return [row['record_id'] for row in rows if row.get('publish_to_record_index') is True]


def publish_reviewed(root=ROOT):
    """Replay only explicit public-record opt-ins after broader generators."""
    from tools.withdraw_canonical_records import apply as withdraw
    withdrawal = withdraw(root, refresh_sources=False)
    ids = reviewed_record_ids(root)
    if not ids:
        return {'selected_records': 0, 'changed_files': withdrawal['changed_files'],
                **({'withdrawn_records': withdrawal['withdrawn_records']} if withdrawal['withdrawn_records'] else {})}
    # The finalizer rebuilds Sources collections immediately afterwards.
    # Reviewed rows may name drafts that stay unpublished (identity HOLD):
    # list them without the link, as the targeted ingest does, rather than
    # failing the whole site finalization.
    result = apply(Path(root), ids, refresh_sources=False, defer_unpublished_profiles=True)
    result['changed_files'] += withdrawal['changed_files']
    if withdrawal['withdrawn_records']:
        result['withdrawn_records'] = withdrawal['withdrawn_records']
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record-id', action='append', default=[])
    parser.add_argument('--source-file', type=Path, help='Reviewed canonical provenance file; select its exact rows')
    parser.add_argument('--reviewed', action='store_true', help='Replay only publish_to_record_index=true rows (also run by finalization)')
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--defer-unpublished-profiles', action='store_true',
                        help='list reviewed records whose profile is an unpublished catalogue draft, without the link')
    parser.add_argument('--repair-layout', action='store_true',
                        help='give every source page without the standard reader container one, then stop')
    args = parser.parse_args()
    if args.repair_layout:
        changed = repair_layout(args.root)
        print(json.dumps({'repaired_source_pages': len(changed)}))
        return
    if args.reviewed and (args.record_id or args.source_file):
        parser.error('--reviewed cannot be combined with explicit record selection')
    ids = args.record_id
    if args.reviewed:
        ids = reviewed_record_ids(args.root)
    if args.source_file:
        source = args.source_file.resolve().relative_to(args.root.resolve()).as_posix()
        ids += [r['record_id'] for r in read(args.root / 'research/canonical_records.json') if r.get('provenance') == source]
    if args.reviewed and not ids:
        print(json.dumps({'selected_records': 0, 'changed_files': 0} if args.apply else {'selected_records': 0, 'planned_files': 0}))
    else:
        defer = args.defer_unpublished_profiles
        if args.apply:
            result = apply(args.root, ids, defer_unpublished_profiles=defer)
        else:
            writes = plan(args.root, ids, defer_unpublished_profiles=defer)
            pending = sum(1 for path, value in writes.items() if isinstance(value, dict) and value.get('pending_profile_ids'))
            result = {'selected_records': len(ids), 'planned_files': len(writes), 'records_with_unpublished_profiles': pending}
        print(json.dumps(result))


if __name__ == '__main__':
    main()
