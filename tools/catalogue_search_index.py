"""Build a prepared, column-packed search index and demand-loaded result details.

Preparation and worker matching are extracted from the maintained catalogue JS,
so the compact index shares its surname and filter semantics with the legacy data.
Only approved public website data is read here.
"""
from __future__ import annotations
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.project_paths import atomic_write_text
from tools.sync_familysearch_links import load_matches, validated_snapshot


def write_index(path, data):
    content = json.dumps(data, ensure_ascii=False, separators=(',', ':')) + '\n'
    if not path.exists() or path.read_text() != content:
        atomic_write_text(path, content)
    return content


def map_person(row):
    """Keep the fields used by mapFamilies and mapPeopleList, including confidence."""
    person = {key: row[key] for key in ('id', 'name', 'profile_ids', 'birth', 'birth_year', 'death', 'death_year')
              if row.get(key)}
    for role in ('father', 'mother'):
        links = [{key: link[key] for key in ('id', 'certainty', 'data_status') if link.get(key)}
                 for link in (row.get(role) or []) if link.get('id') and not link.get('outside_export')]
        if links:
            person[role] = links
    return person


def area_person(row):
    """Place associations for county, parish and distance filters."""
    person = {key: row[key] for key in ('id', 'birth_location', 'death_location', 'locations') if row.get(key)}
    marriages = [*(row.get('marriage_locations') or []),
                 *(spouse.get('marriage_location') for spouse in (row.get('spouses') or []))]
    if any(marriages):
        person['marriage_locations'] = list(dict.fromkeys(filter(None, marriages)))
    if row.get('location_groups'):
        person['location_groups'] = [{'country': group.get('country'), 'area': group.get('area')}
                                     for group in row['location_groups']]
    return person


def build(site_root=ROOT / 'www', *, familysearch=None):
    # Validate before any index/shard output (and before running preparation).
    links = (load_matches(ROOT / 'data/familysearch/person-links.json')
             if familysearch is None else validated_snapshot(familysearch))
    source = (ROOT / 'tools/catalogue_search.js').read_text()
    normalizers = source[source.index('  const normaliseLiteral='):source.index('  const esc=')]
    prepare = source[source.index('  const defaultBirthYear='):source.index('  function loadPeople(')]
    sorter = source[source.index('  function relationSurname('):source.index('  function comparePeople(')]
    comparator = source[source.index('  function comparePeople('):source.index('  function sortHeader(')]
    script = normalizers + prepare + sorter + comparator + '''
const fs=require('node:fs');
const rows=prepare(JSON.parse(fs.readFileSync(process.argv[1],'utf8')));
for(const p of rows){
 p._search=[...new Set(p._search.split(' '))].join(' ');
 p._sortValues=Object.fromEntries(['name','birth','death','birthLocation','deathLocation','spouse','father','mother','recorded','cluster','profile','significance','updatePriority','fatherConfidence','changeConfidence'].map(k=>[k,sortValue(p,k)]));
 p._identityExactTokens=[...p._identityExactTokens];
}
// Assign detail files in the default view's exact order, including tied and missing dates.
// Keep the original row order for search postings, relevance ties and the advanced index.
const sortMode='birth:asc';
const cohort=p=>p._birthLastNames.includes('glasgow')&&Number.isFinite(p.birth_year)&&p.birth_year>=defaultBirthYear;
const ordered=rows.slice().sort((a,b)=>Number(cohort(b))-Number(cohort(a))||comparePeople(a,b,{}));
ordered.forEach((p,i)=>{p._detailOrder=i});
process.stdout.write(JSON.stringify({rows, matches:rows.filter(cohort).length}));
'''
    full_path = site_root / 'data/catalogue-search-index.json'
    prepared = json.loads(subprocess.run(['node', '-e', script, str(full_path)], check=True, capture_output=True, text=True).stdout)
    rows = prepared['rows']
    # Reuse the same curated matches as the person-page FamilySearch buttons.
    for person in rows:
        matches = {}
        for profile_id in [person['id'], *person.get('profile_ids', [])]:
            match = links.get(profile_id.lower())
            if match:
                matches.setdefault(match['id'], match)
        if matches:
            person['familysearch_links'] = list(matches.values())
    details = site_root / 'data/catalogue-details'
    details.mkdir(parents=True, exist_ok=True)
    sorted_rows = sorted(rows, key=lambda p: p['_detailOrder'])
    for person in rows:
        del person['_detailOrder']
    for start in range(0, len(sorted_rows), 50):
        chunk = sorted_rows[start:start + 50]
        raw = [{k: v for k, v in p.items() if not k.startswith('_') and k not in {'evidence_terms', 'biography_text'}} for p in chunk]
        content = json.dumps(raw, ensure_ascii=False, separators=(',', ':')) + '\n'
        name = hashlib.sha256(content.encode()).hexdigest()[:16] + '.json'
        target = details / name
        if not target.exists() or target.read_text() != content:
            target.write_text(content)
        for p in chunk:
            p['_detailShard'] = '/data/catalogue-details/' + name
    keep = {'id','name','profile_ids','familysearch_links','birth','death','date_years','birth_year','death_year','gender','record_count','has_original_record','has_profile','wikitree_update_significance','wikitree_update_relationship_changes','missing_father','missing_mother','missing_profile','needs_wikitree_update','descendants','woman_married_glasgow','has_suffix'}
    compact = [{k:v for k,v in p.items() if k.startswith('_') or k in keep} for p in rows]
    search, location_search = {}, {}
    advanced = []
    sort_keys = ['name','birth','death','birthLocation','deathLocation','spouse','father','mother','recorded','cluster','profile','significance','updatePriority','fatherConfidence','changeConfidence']
    for i, person in enumerate(compact):
        for word in dict.fromkeys(person.pop('_search').split()): search.setdefault(word, []).append(i)
        for word in dict.fromkeys(person['_location'].split()): location_search.setdefault(word, []).append(i)
        advanced.append({k:person.pop(k) for k in ['_location','_siblings','_biography','_recordLocation']})
        person['_sortValues'] = [person['_sortValues'][k] for k in sort_keys]
    for posting_index in [search, location_search]:
        for word, ids in posting_index.items():
            posting_index[word] = [ids[0]] + [ids[i]-ids[i-1] for i in range(1,len(ids))]
    # Large maps and geographic filters need a few fields from many different detail files.
    write_index(site_root / 'data/catalogue-search-advanced.json', advanced)
    write_index(site_root / 'data/catalogue-map-people.json', [map_person(row) for row in rows])
    write_index(site_root / 'data/catalogue-areas.json', [area_person(row) for row in rows])
    fields = sorted(set().union(*(p.keys() for p in compact)))
    strings, string_ids = [], {}
    def pack(value):
        if isinstance(value, str):
            if value not in string_ids:
                string_ids[value] = len(strings); strings.append(value)
            return -string_ids[value] - 1
        if isinstance(value, list): return [pack(x) for x in value]
        if isinstance(value, dict): return {k:pack(v) for k,v in value.items()}
        if isinstance(value, (int,float)) and value < 0: return {'number':value}
        return value
    packed_rows = [[pack(p.get(k)) for k in fields] for p in compact]
    payload = {'schema_version':1,'fields':fields,'strings':strings,'rows':packed_rows,'sort_keys':sort_keys,'search':search,'location_search':location_search}
    target = site_root / 'data/catalogue-search-fast.json'
    content = write_index(target, payload)
    predicate = source[source.index('  function matches('):source.index('  function relevance(')]
    predicate = predicate.replace('selectedGender()', 'filters.gender')
    import re
    predicate = re.sub(r'controls\.(\w+)\.checked', r'filters.flags.\1', predicate)
    ranking = source[source.index('  function relevance('):source.index('  function relationSurname(')].replace('person._location.includes(term)', 'queryLocationMatches.get(term)?.has(person.id)')
    compare = source[source.index('  function comparePeople('):source.index('  function sortHeader(')]
    worker_source = normalizers + sorter + ranking + compare + (ROOT / 'tools/catalogue_search_worker.js').read_text().replace('/* MATCH_PREDICATE */', predicate)
    # The worker can describe the ordinary opening page before loading the search corpus.
    first = {'total': len(rows), 'matches': prepared['matches'],
             'url': sorted_rows[0]['_detailShard'] if prepared['matches'] else '',
             'version': hashlib.sha256(content.encode()).hexdigest()[:10]}
    worker_source = worker_source.replace('/* FIRST_PAGE */null', json.dumps(first, separators=(',', ':')))
    worker = site_root / 'people/catalogue-worker.js'
    worker.parent.mkdir(parents=True, exist_ok=True)
    if not worker.exists() or worker.read_text() != worker_source:
        worker.write_text(worker_source)
    return {'catalogue_fast_bytes':target.stat().st_size,'catalogue_full_bytes':full_path.stat().st_size,'catalogue_people':len(rows)}


def profile_record_summary(search_rows, people, records, dossiers):
    """Update selected people from maintained mapped and documented published records."""
    from tools.catalogue_machine_data import _profile_citation_quality
    from tools.ingest_canonical_records import provider_key

    dossiers = {ident.casefold(): row for ident, row in dossiers.items()}
    selected = set(dossiers)
    direct = {ident: set() for ident in selected}
    source_qualities = {ident: [] for ident in selected}

    def record_key(row):
        key = provider_key(row)
        url = urlsplit(row.get('source_url') or row.get('url') or '')
        if (key[0] == 'findmypast'
                or (url.hostname in {'ancestry.com', 'www.ancestry.com', 'ancestry.co.uk', 'www.ancestry.co.uk'}
                    and re.fullmatch(r'/search/collections/\d+/records/\d+/?', url.path))
                or (url.hostname == 'discovery.nationalarchives.gov.uk'
                    and re.fullmatch(r'/details/r/[CD]\d+/?', url.path))):
            return key
        return (*key, row.get('record_id') or row.get('id') or row.get('association'))

    for row in people:
        slug = row.get('catalogue_id', '').casefold()
        if slug not in selected:
            continue
        for record in row.get('records', []):
            direct[slug].add(record_key(record))
            quality = next((q for q in (record.get('supporting_source_quality'), record.get('source_quality'))
                            if q and q != 'unknown'), None)
            if not quality:
                description = ' '.join(str(record.get(key) or '')
                                       for key in ('source_title', 'source_type', 'source_status'))
                quality = _profile_citation_quality(description, record.get('source_url'))
            source_qualities[slug].append(quality)
    for record in records:
        for ident, role in (record.get('profile_context') or {}).items():
            slug = ident.casefold()
            if (slug in selected and isinstance(role, dict)
                    and role.get('assessment') in {'documentary', 'proved', 'certain'}
                    and role.get('timeline_group') not in {'Records for identity comparison', 'Possible family records'}):
                direct[slug].add(record_key(record))
                source_qualities[slug].append(record.get('supporting_source_quality'))
    matched = set()
    for row in search_rows:
        slug = row.get('id', '').casefold()
        if slug not in selected:
            continue
        matched.add(slug)
        evidence = dossiers[slug].get('evidence', [])
        qualities = list(dict.fromkeys(q for q in [
            *(item.get('source_quality') for item in evidence), *source_qualities[slug],
        ] if q))
        row.update(record_count=len(direct[slug]), source_qualities=qualities,
                   has_original_record='original' in qualities)
    if matched != selected:
        raise ValueError('Selected profile missing from the public catalogue')


def refresh_profile_record_summary(site_root, profile_ids):
    """Reconcile exact numbered profiles before rebuilding packed search views."""
    slugs = {profile_id.casefold() for profile_id in profile_ids}
    if not slugs or any(not re.fullmatch(r'[a-z][a-z0-9_-]*-\d+', slug) for slug in slugs):
        raise ValueError('Supply explicit numbered profiles')
    pathname = site_root / 'data/catalogue-search-index.json'
    before = json.loads(pathname.read_text())
    rows = [dict(row) for row in before]
    people = json.loads((site_root / 'data/people.json').read_text())['people']
    records = json.loads((site_root / 'data/records-index.json').read_text())
    dossiers = {slug: json.loads((site_root / 'people' / (slug + '.json')).read_text()) for slug in slugs}
    if any(row.get('id', '').casefold() != slug or row.get('redirect_to') for slug, row in dossiers.items()):
        raise ValueError('Selected dossier is not its canonical numbered profile')
    profile_record_summary(rows, people, records, dossiers)
    if rows != before:
        atomic_write_text(pathname, json.dumps(rows, ensure_ascii=False, separators=(',', ':')) + '\n')


def refresh(site_root=ROOT / 'www', *, familysearch=None, pages=None, profile_ids=None):
    """Refresh browser indexes, detail shards and content-versioned URLs."""
    from tools.catalogue_search_markup import PAGES
    from tools.stamp_asset_versions import VERSIONED_ASSET, asset_path, content_hash
    if profile_ids is not None:
        refresh_profile_record_summary(site_root, profile_ids)
    result = build(site_root, familysearch=familysearch)
    paths = [site_root / 'people/search.js', site_root / 'people/catalogue-worker.js',
             *(site_root / relative for relative in (PAGES if pages is None else pages))]
    changed = 0
    for path in paths:
        if not path.exists() and path != site_root / 'people/search.js':
            continue
        def version(match):
            target = asset_path(site_root, path, match['url'])
            return match[0] if target is None or not target.is_file() else (
                match['quote'] + match['url'] + '?v=' + content_hash(target) + match['quote'])
        before = path.read_text() if path.exists() else ''
        authored = (ROOT / 'tools/catalogue_search.js').read_text() if path == site_root / 'people/search.js' else before
        after = VERSIONED_ASSET.sub(version, authored)
        if after != before:
            path.write_text(after)
            changed += 1
    return {**result, 'catalogue_versioned_files': changed}


if __name__ == '__main__':
    print(refresh())
