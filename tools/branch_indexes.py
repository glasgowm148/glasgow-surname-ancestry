"""Keep group downloads, the interactive directory and its static counts together."""
from collections import Counter, defaultdict
from html import escape
import json
import re

from bs4 import BeautifulSoup

try:
    from tools.build_branches_directory import REGION_COUNT_NOTE, study_grid
    from tools.record_exports import record_rows
    from tools.project_paths import atomic_write_text
    from tools.site_identity import page_title
    from tools.site_routes import read_routes
except ModuleNotFoundError:
    from build_branches_directory import REGION_COUNT_NOTE, study_grid
    from record_exports import record_rows
    from project_paths import atomic_write_text
    from site_identity import page_title
    from site_routes import read_routes


def _resolve(web, slug, public):
    """Follow published local redirects only. A name or a shared date is insufficient."""
    original = slug
    seen = set()
    while slug and slug not in seen and re.fullmatch(r'[\w-]+', slug):
        if slug in public:
            return slug
        seen.add(slug)
        page = web / 'people' / f'{slug}.html'
        if not page.is_file():
            break
        with page.open(encoding='utf-8') as source:
            head = source.read(8192).split('</head>', 1)[0]
        redirect = re.search(r'<meta http-equiv="refresh" content="0; url=([\w-]+)\.html"', head)
        if redirect and f'rel="canonical" href="https://glasgow.phenotype.dev/people/{redirect[1]}.html"' in head:
            slug = redirect[1]
            continue
        # Some dossiers preserve an accessible account beside the survivor.
        if page.with_suffix('.json').is_file():
            receipt = json.loads(page.with_suffix('.json').read_text())
            target = receipt.get('native_merge_redirect')
            if (target and receipt.get('id') == slug and receipt.get('superseded_documentary_account')
                    and receipt.get('redirect_to') == f'/people/{target}.json'):
                slug = target
                continue
        break
    raise ValueError(f'Study member has no current public page or verified redirect: {original}')


def _story(branch, text):
    """Index the visible study introduction, which can supersede the original brief."""
    intro = re.search(r'<h1>(.*?)</h1>\s*<p(?: class="sp-standfirst")?>(.*?)</p>', text, re.S)
    if not intro:
        return
    for field, markup in zip(('label', 'description'), intro.groups()):
        value = ' '.join(BeautifulSoup(markup, 'html.parser').get_text().split())
        if value:
            branch[field] = value


def _replace(path, before, after):
    if before != after:
        atomic_write_text(path, after)


def _stats(text, branch, palette):
    """Change only the generated counters and legend, never the research body."""
    count = branch['count']
    totals = iter((count, branch['record_count'], branch['review_count']))

    def update(match):
        return re.sub(r'<strong>[\d,]+</strong>', lambda _: f'<strong>{next(totals)}</strong>', match[0], count=3)

    text = re.sub(r'<div class="r-inline r-group-stats">.*?</div>', update, text, count=1, flags=re.S)
    if branch['kind'] == 'place':
        text = re.sub(r'<strong>[\d,]+</strong>(?=<span>(?:members and record subjects|reviewed local people)</span>)',
                      f'<strong>{count}</strong>', text, count=1)
    if palette and branch['kind'] == 'family':
        legend = []
        for key, total in sorted(branch['countries'].items(), key=lambda pair: -pair[1]):
            item = palette.get(key, palette['other'])
            legend.append(f'<span class="r-country" style="--c:{escape(item["color"])}">{escape(item["label"])}</span>'
                          f'<span class="r-caption">{total}</span>')
        text = re.sub(r'(<div class="r-country-legend">).*?</div>',
                      lambda m: m[1] + ''.join(legend) + '</div>', text, count=1, flags=re.S)
    return text


def _cards(text, groups):
    def totals(match):
        row = groups.get(match['id'])
        if not row:
            return match[0]
        n = row['count']
        people = f'{n:,} {"person" if n == 1 else "people"}'
        if row['kind'] == 'region':
            people = f'{n:,} catalogue {"entry" if n == 1 else "entries"}'
        if match['records']:
            records = row['record_count']
            people += f' &middot; {records:,} record {"association" if records == 1 else "associations"}'
        return match['start'] + people

    return re.sub(r'(?P<start><a class="(?:experience-topic|bd-region-card)" href="/branches/(?P<id>[\w-]+)/">'
                  r'(?:(?!</a>).)*?<small>)[\d,]+ (?:person|people|catalogue entr(?:y|ies))'
                  r'(?P<records> (?:·|&middot;) [\d,]+ record associations?)?(?=</small>)', totals, text, flags=re.S)


def _directory(web, groups):
    path = web / 'assets/research/branches-directory.json'
    old = path.read_text()
    data = json.loads(old)
    for row in data['groups'] + data['regions']:
        branch = groups.get(row['id'])
        if not branch:
            continue
        row['people'] = branch['count']
        if 'records' in row:
            row['records'] = branch['record_count']
        if branch['kind'] in ('research', 'place'):
            row.update(label=branch['label'], summary=branch['description'])
        elif branch['kind'] == 'family':
            row['summary'] = re.sub(r'^[\d,]+ (?:people|person)(?= · )', f"{branch['count']} {'person' if branch['count'] == 1 else 'people'}", row.get('summary', ''))
    _replace(path, old, json.dumps(data, ensure_ascii=False, separators=(',', ':')) + '\n')
    page = web / 'branches/index.html'
    if not page.is_file():
        return
    before = page.read_text()
    by_id = {x['id']: x for x in data['groups']}

    def item(match):
        row = by_id.get(match[1])
        if not row:
            return match[0]
        n = row['people']
        return re.sub(r'(?<= · )[\d,]+ (?:person|people)', f'{n} {"person" if n == 1 else "people"}',
                      match[0], count=1)

    text = re.sub(r'<li data-group-id="([\w-]+)">.*?</li>', item, _cards(before, groups), flags=re.S)
    text = re.sub(r'(<p class="bd-region-note">)[^<]*(</p>)',
                  lambda m: m[1] + escape(REGION_COUNT_NOTE) + m[2], text, count=1)
    for section, region in [('research-studies', 'scottish-families'), ('irish-research-studies', 'early-ireland')]:
        pattern = (rf'(<section id="{section}">(?:(?!</section>).)*?)'
                   r'<div class="bd-study-grid">.*?</div>(?=\s*</section>)')
        text = re.sub(pattern, lambda m: m[1] + study_grid(data['groups'], region), text, count=1, flags=re.S)
    _replace(page, before, text)


def _record_totals(web, groups):
    """Mirror recordMatchesScope in record_search.js. Count a shared entry once per group."""
    path = web / 'assets/unified/routes.js'
    routes = read_routes(path.read_text())[0] if path.is_file() else {}
    by_member = defaultdict(set)
    for group in groups.values():
        for slug in group.get('members', []):
            by_member[slug].add(group['id'])
    totals = Counter()
    for record in record_rows(web / 'data/records-index.json'):
        if record.get('map_only'):
            continue
        selected = set()
        for value in [record.get('catalogue_id'), *(record.get('profile_ids') or '').split('|')]:
            slug = (value or '').strip().lower()
            if slug:
                selected.update(by_member.get(routes.get(slug) or slug, ()))
        totals.update(selected)
    return totals


def refresh(web, branches, public, reviewed):
    """Count the current entries selected by each filter, excluding unassigned and map-only rows."""
    assets = web / 'assets/research'
    if not (assets / 'branches-directory.json').is_file() or not (assets / 'registry.json').is_file():
        return branches
    countries = {row['slug']: row.get('country') or 'other' for row in record_rows(assets / 'registry.json')}
    palette = json.loads((assets / 'palette.json').read_text()) if (assets / 'palette.json').is_file() else {}
    missing = {slug for branch in branches for slug in branch.get('members', []) if slug and slug not in public}
    resolved = {slug: _resolve(web, slug, public) for slug in missing}
    if len({row['id'] for row in branches}) != len(branches):
        raise ValueError('Duplicate group in the family index')
    groups = {}
    pages = {}
    for original in branches:
        branch = dict(original)
        groups[branch['id']] = branch
        if 'members' not in branch:
            continue
        members = list(dict.fromkeys(resolved.get(slug, slug) for slug in branch['members'] if slug))
        branch.update(members=members, count=len(members),
                      review_count=sum(m in reviewed for m in members),
                      countries=dict(Counter(countries.get(m, 'other') for m in members)))
        if 'anchorIds' in branch:
            branch['anchorIds'] = [public[m] for m in members]
    totals = _record_totals(web, groups)
    for branch in groups.values():
        if 'members' not in branch:
            continue
        branch['record_count'] = totals[branch['id']]
        page = web / 'branches' / branch['id'] / 'index.html'
        if page.is_file():
            before = text = page.read_text()
            if branch['kind'] in ('research', 'place'):
                old_title = escape(page_title(branch['label']))
                _story(branch, text)
                text = text.replace(f'<title>{old_title}</title>',
                                    f'<title>{escape(page_title(branch["label"]))}</title>', 1)
            if branch['kind'] == 'region':
                pages[page] = text
            elif branch['kind'] in ('family', 'place'):
                text = _stats(text, branch, palette)
            _replace(page, before, text)
    for page, text in pages.items():
        _replace(page, text, _cards(text, groups))
    _directory(web, groups)
    return list(groups.values())
