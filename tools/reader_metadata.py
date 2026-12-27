"""Page titles, descriptions and addresses for approved public catalogue readers."""
from __future__ import annotations

from collections import Counter
from html import escape, unescape
import json
from pathlib import Path
import re

try:
    from tools import repair_primary_navigation as nav
    from tools.publish_clean_urls import _with_canonical, with_page_metadata
    from tools.site_identity import SITE_NAME, SITE_URL, TITLE_SEPARATOR, page_title
    from tools.site_analytics import with_analytics
except ModuleNotFoundError:
    import repair_primary_navigation as nav
    from publish_clean_urls import _with_canonical, with_page_metadata
    from site_identity import SITE_NAME, SITE_URL, TITLE_SEPARATOR, page_title
    from site_analytics import with_analytics


TITLE = re.compile(r'<title\b[^>]*>(.*?)</title>', re.I | re.S)
DESCRIPTION = re.compile(r"""<meta\b(?=[^>]*\bname=["']description["'])[^>]*>""", re.I)
BROWSE_LABELS = {'catalogue': 'Browse people', 'branches': 'Browse family groups', 'sources': 'Source index'}
RETIRED = 'data-retired-browse-page'
MONTH = r'(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*'
PLAIN_DATE = re.compile(rf'(?:[1-9]\d{{2,3}}(?:-\d\d){{0,2}}|(?:\d\d? )?{MONTH} \d{{3,4}})', re.I)


def with_title(page, title):
    tag = '<title>' + escape(title) + '</title>'
    page, count = TITLE.subn(lambda _: tag, page, count=1)
    return page if count else page.replace('</head>', tag + '</head>', 1)


def browse_page(page, route):
    """Replace the page-one or downloads template's address, rail and description."""
    relative = Path(route.lstrip('/') + ('index.html' if route.endswith('/') else ''))
    section = relative.parts[0]
    number = '1' if relative.name == 'index.html' else relative.stem.removeprefix('page-')
    title = BROWSE_LABELS[section]
    detail = {
        'catalogue': 'Follow the links to individual entries for names, dates and evidence.',
        'branches': 'Explore family studies and tree groups. Membership alone does not establish kinship.',
        'sources': 'Browse references in order of associated date. The date may differ from the publication date.',
    }[section]
    label = f'{title}, page {number}'
    page = with_title(page, page_title(title, f'Page {number}'))
    page = with_page_metadata(page, route, f'{label}. {detail}')
    page = re.sub(r'data-g-path="[^"]*"', lambda _: f'data-g-path="{route}"', page, count=1)
    page = nav.CRUMBS.sub(lambda _: nav.render_breadcrumbs(relative, label), page, count=1)
    return nav.NAV.sub(lambda _: nav.render_primary_navigation(relative), page, count=1)


def obsolete_browse_pages(folder, count):
    """Keep old bookmarks working after a list shrinks. Leave unrelated files alone."""
    section = folder.parent.name
    label = BROWSE_LABELS[section]
    url = f'/{section}/browse/' if count else f'/{section}/'
    marker = ('aria-label="Source index pages"' if section == 'sources'
              else 'aria-label="Index pages"')
    for path in folder.glob('page-*.html'):
        match = re.fullmatch(r'page-(\d+)', path.stem)
        if not match or int(match[1]) <= count or path.is_symlink():
            continue
        old = path.read_text()
        if marker not in old or not re.search(r'Page \d+ of \d+', old):
            continue
        page = (f'<!doctype html><html lang="en" {RETIRED}><head><meta charset="utf-8">'
                f'<title>{page_title(label)}</title><meta name="robots" content="noindex">'
                f'<link rel="canonical" href="{SITE_URL}{url}">'
                f'<meta http-equiv="refresh" content="0;url={url}"></head>'
                f'<body><main><p>The index has changed. <a href="{url}">{label}</a>.</p></main></body></html>')
        yield path, with_analytics(page)


def vital_years(person, vitals=None):
    """Prefer the dossier. The index's numeric year can be a bound or a search key."""
    dates = []
    for kind, verb in (('birth', 'born'), ('death', 'died')):
        if vitals is None:
            year = person.get(kind + '_year')
            status = person.get(kind + '_status')
            if status == 'uncertain':
                # "before 1845" and "1845?" share the same index representation.
                continue
        else:
            event = vitals.get(kind) or {}
            status = event.get('status')
            raw = ' '.join(str(event.get('date') or '').split())
            match = re.fullmatch(r'((?:on or )?(?:before|after)|by|between) (.{1,32})', raw, re.I)
            if match and re.fullmatch(r'[\w. ,?–-]*\d{3,4}[\w. ,?–-]*', match[2]):
                dates.append(f'{verb} {match[1].lower()} {match[2]}')
                continue
            year_match = re.search(r'\b[1-9]\d{2,3}\b', raw)
            if not year_match:
                continue
            year = int(year_match[0])
            if status in {'before', 'after'}:
                if re.fullmatch(r'[\d -]+', raw):
                    dates.append(f'{verb} {status} {raw}')
                continue
            if re.match(r'^(?:abt\.?|c\.?|circa|about|guess)\s+', raw, re.I):
                status = 'estimated'
            elif not PLAIN_DATE.fullmatch(raw):
                # Compound dates and explanations stay on the dossier.
                continue
        if type(year) is not int or not 0 < year < 10000:
            continue
        if status in {'exact', 'certain', 'documented'}:
            dates.append(f'{verb} {year}')
        elif status in {'before', 'after'}:
            dates.append(f'{verb} {status} {year}')
        elif status == 'estimated':
            dates.append(f'{verb} about {year}')
        elif status in {'uncertain', 'probable', 'possible', 'supported', 'strongly_supported', 'identity-dependent', 'qualified'}:
            dates.append(f'possibly {verb} {year}')
    return ', '.join(dates)


def person_labels(rows, *, web=None):
    """Distinguish namesakes using the public entry, including unresolved identity splits."""
    subjects = []
    for person in rows:
        name = person.get('name')
        slug = person.get('catalogue_id')
        route = person.get('html_url', '')
        if not name or not re.fullmatch(r'[\w-]+', slug or '') or route != f'/people/{slug}.html':
            continue
        vitals = None
        if web is not None:
            path = web / 'people' / (slug + '.json')
            if path.is_file() and not path.is_symlink():
                dossier = json.loads(path.read_text())
                if dossier.get('catalogue_id') != slug:
                    continue
                vitals = dossier.get('vitals') or {}
        dates = vital_years(person, vitals)
        label = f'{name} ({dates})' if dates else name
        subjects.append((route, name, label, person.get('id') or slug, slug))
    duplicates = Counter(item[2] for item in subjects)
    links = Counter(item[3] for item in subjects)
    for route, name, label, ident, slug in subjects:
        code = ident if links[ident] == 1 else slug
        extra = code if duplicates[label] > 1 else None
        title = page_title(label, extra)
        description = f'{label}. Catalogue entry {code} with sources and research notes.'
        yield route, (name, title, description)


def _description(head):
    tag = DESCRIPTION.search(head)
    content = re.search(r"""\bcontent=(["'])(.*?)\1""", tag[0], re.I | re.S) if tag else None
    return unescape(content[2]).strip() if content else ''


def _summary(route, title, public_routes):
    if route in public_routes:
        name, detail = public_routes[route]
        return f'{name}. {detail.rstrip(".")}.'
    short = title.removesuffix(TITLE_SEPARATOR + SITE_NAME).removesuffix(' · Source library')
    if route.startswith('/sources/'):
        # Citation titles sometimes contain full provider URLs or WikiTree markup.
        short = re.sub(r'https?://\S+|<[^>]+>', '', short)
        short = ' '.join(short.split()).strip(' ()[]')
        if len(short) > 140:
            short = short[:140].rsplit(' ', 1)[0] + '…'
        if re.fullmatch(r'/sources/s-[a-f0-9]{16}/', route):
            return f'{short or "Source reference"}. View the reference in the Glasgow Surname Project source library.'
        return f'{short}. Browse the source library by collection and follow links to individual references.'
    if route.startswith('/branches/'):
        return f'{short}. Family history and related catalogue entries in the Glasgow Surname Project.'
    if route.startswith('/research/'):
        return f'{short}. Research notes and evidence in the Glasgow Surname Project.'
    return ''


def reader_head(head, route, public_routes, person=None):
    """Update a head, preserving authored titles and descriptions and all body text."""
    match = TITLE.search(head)
    if not match or '</head>' not in head:
        return head
    title = unescape(match[1]).strip()
    previous = _description(head)
    description = ''
    if person:
        name, new_title, summary = person
        # Avoid overriding an editorial title, or taking a title from a different
        # subject when the reader and its index are out of sync.
        marker = '<!-- catalogue-title -->'
        if title == page_title(name) or (name == 'Glasgow' and title == SITE_NAME) or marker in head:
            head = with_title(head.replace(marker, ''), new_title).replace('</title>', '</title>' + marker, 1)
            defaults = ('Genealogical record for ', 'Sources, conclusions and unresolved questions for ')
            if not previous or previous.startswith(defaults) or 'data-catalogue-summary' in head:
                tag = f'<meta name="description" data-catalogue-summary="1" content="{escape(summary, quote=True)}">'
                head, count = DESCRIPTION.subn(lambda _: tag, head, count=1)
                if not count:
                    head = head.replace('</head>', tag + '</head>', 1)
    elif route == '/onetree/' and title == SITE_NAME:
        head = with_title(head, page_title('Family tree'))
    if not person and (not previous or previous.startswith('The Glasgow Surname Project: people, places, documentary records')):
        description = _summary(route, title, public_routes)
    if description:
        head = with_page_metadata(head, route, description)
    # Directory readers use a slash. A person file ends in .html.
    if not re.search(r'\brel=["\']canonical["\']', head, re.I) or route in {'/timeline/', '/data/'}:
        head = _with_canonical(head, route)
    return head


def refresh_readers(web, entries):
    """Operate only on the existing sitemap allowlist, never on captures or redirects."""
    from tools.site_sitemap import eligible, read_index, safe_route, PUBLIC_ROUTES
    from tools.project_paths import atomic_write_text
    people = dict(person_labels((row for row in read_index(web, 'data/people-index.json') if eligible(row)), web=web))
    routes = {item[1]: (item[0], item[3]) for item in PUBLIC_ROUTES}
    changed = 0
    for route in entries:
        item = safe_route(route, web)
        if not item or item[0] != route:
            continue
        path = item[1]
        with path.open(encoding='utf-8') as handle:
            first = handle.read(65536)
            before, end, rest = first.partition('</head>')
            if not end:
                continue
            updated = reader_head(before + end, route, routes, people.get(route))
            if updated == before + end:
                continue
            content = updated + rest + handle.read()
        atomic_write_text(path, content)
        changed += 1
    return changed
