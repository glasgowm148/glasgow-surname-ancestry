#!/usr/bin/env python3
"""Expose only catalogue-confirmed WikiTree destinations on person pages."""
from html import escape
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'www'
STYLE = '<link rel="stylesheet" href="/assets/repair/profile-wikitree.css?v=1">'
MARKER = 'profile-wikitree-actions'
WIKITREE = 'https://www.wikitree.com/wiki/'


def rows(value):
    return value if isinstance(value, list) else value.get('people', value.get('items', []))


def ids(person):
    return {str(value).casefold() for value in person.get('profile_ids', []) if value}


def trusted_free_space(person):
    value = str(person.get('wikitree_free_space_url') or '').strip()
    return value if value.startswith(WIKITREE + 'Space:') else ''


def action(person):
    profile_ids = list(dict.fromkeys(str(value) for value in person.get('profile_ids', []) if value))
    links = [(profile_id, WIKITREE + profile_id) for profile_id in profile_ids]
    if not links:
        free_space = trusted_free_space(person)
        if free_space:
            links = [('Maintained Space page', free_space)]
    if not links:
        return ''
    label = 'WikiTree profiles' if len(links) > 1 else 'WikiTree destination'
    actions = ''.join(
        '<a href="' + escape(url, quote=True) + '" target="_blank" rel="noopener noreferrer">'
        + ('View on WikiTree' if ident != 'Maintained Space page' else 'Read the maintained Space page')
        + '<small>' + escape(ident) + ' ↗</small></a>'
        for ident, url in links
    )
    return '<div class="profile-wikitree-actions" aria-label="' + label + '"><span>' + label + '</span>' + actions + '</div>'


def publish_supporting_pages(catalogue_ids):
    """Refresh confirmed study links for documentary subjects outside the creation queue."""
    import csv
    import io
    from tools.build_research_catalog import _load_catalogue_profile_links
    from tools.catalogue_search_index import refresh
    from tools.project_paths import atomic_write_text
    from tools.queue_catalogue_creations import refresh_creation_statistics

    wanted = set(catalogue_ids)
    if not wanted:
        return
    links = _load_catalogue_profile_links()
    data = WEB / 'data'
    people = json.loads((data / 'people.json').read_text())
    searches = json.loads((data / 'catalogue-search-index.json').read_text())
    by_id = {p['catalogue_id']: p for p in rows(people)}
    search = {p['id']: p for p in searches}
    dossiers = {}
    for slug in wanted:
        item, result, link = by_id[slug], search[slug], links[slug]
        path = WEB / 'people' / (slug + '.json')
        dossier = json.loads(path.read_text())
        url = link.get('free_space_url', '')
        if (link.get('profile_disposition') != 'free_space_only' or not link.get('wikitree_page_id')
                or not re.fullmatch(r'https://www\.wikitree\.com/wiki/Space:[^\s?#]+', url)
                or link.get('profile_id') or ids(item) or ids(result) or dossier.get('wikitree_url')
                or dossier.get('profile_creation', {}).get('status') != 'do_not_create'
                or any(p.get('wikitree_free_space_url') not in (None, '', url) for p in (item, result))):
            raise ValueError(f'{slug}: expected a reviewed supporting page without a person match')
        for row in (item, result):
            row.update(wikitree_free_space_url=url, has_wikitree_destination=True,
                       profile_disposition='free_space_only', profile_work_status='linked_free_space')
        result['missing_profile'] = False
        item['free_space_draft_path'] = link['free_space_draft_path']
        dossier['profile_creation'].update(draft_path=link['free_space_draft_path'], identity_note=link['evidence_note'])
        dossier['wikitree_free_space_url'] = url
        dossiers[path] = dossier
    csv_path = data / 'people.csv'
    updated = io.StringIO(newline='')
    with csv_path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        writer = csv.DictWriter(updated, fieldnames=reader.fieldnames)
        writer.writeheader()
        for row in reader:
            if row['catalogue_id'] in wanted:
                person = by_id[row['catalogue_id']]
                for field in ('wikitree_free_space_url', 'profile_disposition', 'has_wikitree_destination', 'profile_work_status'):
                    row[field] = person[field]
                row['wikitree_urls'] = person['wikitree_free_space_url']
            writer.writerow(row)
    atomic_write_text(csv_path, '\ufeff' + updated.getvalue())
    for path, obj in [(data / 'people.json', people), (data / 'catalogue-search-index.json', searches), *dossiers.items()]:
        atomic_write_text(path, json.dumps(obj, ensure_ascii=False, separators=(',', ':')) + '\n')
    repair(wanted)
    refresh_creation_statistics(ROOT)
    refresh(WEB)


def repair(catalogue_ids=None):
    # The compact search index intentionally omits identity-work metadata.
    # Use the full catalogue export, where confirmed IDs and canonical Space
    # destinations are maintained.
    index = rows(json.loads((WEB / 'data/people.json').read_text(encoding='utf-8')))
    by_id = {}
    for person in index:
        for ident in ids(person) | {str(person.get(key) or '').casefold() for key in ('id', 'selection_id', 'catalogue_id')}:
            if ident:
                by_id.setdefault(ident, person)
    changed = 0
    pages = ((WEB / 'people' / (slug + '.html') for slug in catalogue_ids)
             if catalogue_ids is not None else (WEB / 'people').glob('*.html'))
    for page in pages:
        text = page.read_text(encoding='utf-8')
        person_id = re.search(r'data-r-person="([^"]+)"', text)
        person = by_id.get((person_id.group(1) if person_id else page.stem).casefold())
        if not person:
            continue
        text = re.sub(r'<div class="profile-wikitree-actions".*?</div>', '', text, flags=re.S)
        insert = action(person)
        if not insert:
            continue
        text, count = re.subn(r'(<h1\b[^>]*>.*?</h1>)', r'\1' + insert, text, count=1, flags=re.S)
        if not count:
            continue
        if STYLE not in text:
            text = text.replace('</head>', STYLE + '</head>', 1)
        if text != page.read_text(encoding='utf-8'):
            page.write_text(text, encoding='utf-8')
            changed += 1
    return {'profile_wikitree_actions': changed} if changed else {}


if __name__ == '__main__':
    print(repair())
