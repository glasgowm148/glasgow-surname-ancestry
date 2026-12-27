#!/usr/bin/env python3
"""Publish small, fingerprinted indexes and HTML routes without rebuilding research."""
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from html import escape
from itertools import islice
import json
from pathlib import Path
import re
try:
    from tools.site_identity import SITE_NAME, page_title
    from tools.record_exports import record_rows, refresh_rows, write_records
    from tools.reader_metadata import browse_page, obsolete_browse_pages, vital_years
    from tools.project_paths import normalized_profile_redirects
except ModuleNotFoundError:
    from site_identity import SITE_NAME, page_title
    from record_exports import record_rows, refresh_rows, write_records
    from reader_metadata import browse_page, obsolete_browse_pages, vital_years
    from project_paths import normalized_profile_redirects
try:
    from tools.public_privacy import safe_href
except ModuleNotFoundError:
    from public_privacy import safe_href

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'www'
CHUNK_SIZE = 100


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n' if not isinstance(value, str) else value
    if not path.exists() or path.read_text() != text:
        path.write_text(text)


def block(path, name, content):
    text = path.read_text()
    pattern = rf'<!-- {name}:start -->.*?<!-- {name}:end -->'
    replacement = f'<!-- {name}:start -->{content}<!-- {name}:end -->'
    if name == 'static-browse' and path.parent.name == 'catalogue':
        text = re.sub(pattern, '', text, flags=re.S)
        text = text.replace('</main>', replacement + '</main>', 1)
    elif re.search(pattern, text, re.S):
        text = re.sub(pattern, lambda _: replacement, text, flags=re.S)
    else:
        text = re.sub(r'(<main\b[^>]*>)', lambda m: m[1] + replacement, text, count=1)
    write(path, text)


def page(template, title, body, url):
    text = re.sub(r'<title>.*?</title>', lambda _: '<title>' + escape(page_title(title)) + '</title>', template, count=1)
    text = re.sub(r'<main\b[^>]*>.*?</main>', lambda _: '<main id="main"><h1>' + escape(title) + '</h1>' + body + '</main>', text, count=1, flags=re.S)
    text = re.sub(r'<script data-clean-index-redirect>.*?</script>', '', text, flags=re.S)
    # Browse pages are written at several depths (/catalogue/browse/page-N.html,
    # /branches/browse/); the data/ template's ../-relative asset and nav links
    # only resolve from /data/, so hoist local refs to root-relative.
    text = re.sub(r'((?:href|src)=["\'])(?:\.\./)+', r'\1/', text)
    return browse_page(text, url)


def merged_labels(people, redirects, web):
    """A redirect is still a working index entry, but its old dates are superseded."""
    current = {row['id']: row for row in people if row.get('id')
               and row.get('catalogue_id') == row['id'].casefold()}
    labels = {}
    for old, new in normalized_profile_redirects(redirects).items():
        if old not in current or new not in current:
            continue
        slug = current[new]['catalogue_id']
        if re.fullmatch(r'[\w-]+', slug) and (web / 'people' / (slug + '.html')).is_file():
            labels[current[old]['catalogue_id']] = f"Merged into {current[new]['name']} ({new})"
    return labels


def refresh_people_csv(web, people):
    """Case dossiers and later reviews can change the catalogue after its first export."""
    from tools.build_research_catalog import write_people_csv
    from tools.catalogue_location_assessments import load_associations
    from tools.catalogue_locations import project

    data = web / 'data'
    expected = {row['catalogue_id'] for row in people}
    if len(expected) != len(people) or not all(expected):
        raise ValueError('Missing or duplicate catalogue ID in the people index')
    # Targeted releases can retain reviewed geography only in the workbench.
    # Apply the same public claims as the full catalogue, never infer locations.
    associations = load_associations(web.parent, eligible_catalogue_ids=expected)
    health = json.loads((web / 'health.json').read_text())

    def rows():
        remaining = expected.copy()
        for person in record_rows(data / 'people.json', people_metadata={}):
            if any(person.get(key) for key in ('private', 'living', 'likely_living', 'withheld', 'withdrawn')):
                raise ValueError('Refusing a non-public person in the download')
            if person.get('catalogue_id') not in remaining:
                raise ValueError('Unexpected or duplicate catalogue ID in people.json')
            remaining.remove(person['catalogue_id'])
            project([person], associations)
            yield person
        if remaining:
            raise ValueError(f'{len(remaining)} catalogue IDs absent from people.json')

    write_people_csv(data, rows(), health['generated'], health['source_export'])
    return len(expected)


def repair():
    template = (WEB / 'data/index.html').read_text()
    people = json.loads((WEB / 'data/people-index.json').read_text())
    overrides = ROOT / 'data/wikitree/live-profile-overrides.json'
    redirects = json.loads(overrides.read_text()).get('redirects', {}) if overrides.exists() else {}
    merged = merged_labels(people, redirects, WEB)
    records = record_rows(WEB / 'data/records-index.json')
    if (WEB / 'data/records.csv').exists():
        counts = write_records(WEB / 'data', refresh_rows(WEB))
        counts['people.csv'] = refresh_people_csv(WEB, people)
        updated = template
        for name in ['people.csv', 'records.csv', 'source-gaps.csv']:
            updated = re.sub(r'(<strong>' + re.escape(name) + r'</strong><span>)[\d,]+',
                             lambda m: m[1] + f'{counts[name]:,}', updated)
        if updated != template:
            write(WEB / 'data/index.html', updated)
            template = updated
    dates = []
    person_dates = {}
    reviewed = set()
    dossier_hash = sha256()
    dossier_count = 0
    for path in sorted((WEB / 'people').glob('*.json')):
        if path.name.endswith('.network.json'):
            continue
        data = json.loads(path.read_text())
        if 'vitals' not in data:
            continue
        if data.get('catalogue_id') == path.stem:
            person_dates[path.stem] = vital_years({}, data['vitals'])
            if any(s.get('category') == 'conclusion' and s.get('markdown', '').strip()
                   not in {'', 'No sourced conclusion recorded yet.'}
                   for finding in data.get('research_findings', []) for s in finding.get('sections', [])):
                reviewed.add(path.stem)
        dossier_count += 1
        dossier_hash.update(path.name.encode() + b'\0' + path.read_bytes())
        dates.extend(f['updated'] for f in data.get('research_findings', []) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', f.get('updated') or ''))
    branch_path = WEB / 'assets/research/branches.json'
    branches = json.loads(branch_path.read_text())
    if (branch_path.parent / 'branches-directory.json').is_file():
        try:
            from tools.branch_indexes import refresh
            from tools.repair_research_groups import restore_studies
        except ModuleNotFoundError:
            from branch_indexes import refresh
            from repair_research_groups import restore_studies
        public = {row['catalogue_id']: row.get('id') or row['catalogue_id'] for row in people}
        complete = refresh(WEB, restore_studies(WEB, branches), public, reviewed)
        if complete != branches:
            write(branch_path, complete)
            branches = complete
    datasets = []
    for name, rows, scope in [
        ('people', people, 'Public historical-person discovery index; follow json_url for the resolved dossier and field provenance.'),
        ('records', records, 'Public record associations, including qualified and unresolved leads; these are not unique historical events.'),
        ('families', branches, 'Maintained family studies and imported tree groups; membership does not establish kinship.'),
    ]:
        chunks = []
        start = 0
        iterator = iter(rows)
        while batch := list(islice(iterator, CHUNK_SIZE)):
            number = len(chunks) + 1
            path = WEB / f'data/chunks/{name}-{number:04d}.json'
            write(path, {'schema_version': '1.0', 'scope': scope, 'offset': start, 'count': len(batch), 'items': batch})
            raw = path.read_bytes()
            chunks.append({'url': '/' + str(path.relative_to(WEB)), 'count': len(batch), 'bytes': len(raw), 'sha256': sha256(raw).hexdigest()})
            start += len(batch)
        datasets.append({'name': name, 'scope': scope, 'count': start, 'chunks': chunks})
    assessments = json.loads((WEB / 'assets/research/assessments.json').read_text())
    dates.extend(a['reviewed'] for a in assessments.get('assessments', []) if a.get('reviewed'))
    releases = []
    for relative, scope in [
        ('data/people.json', 'Imported people and records; not the resolved reviewed dossier interface.'),
        ('data/people-index.json', 'Discovery index; use the linked resolved person dossiers for conclusions.'),
        ('data/records.csv.txt', 'Public record-association bulk text export; interpretation and source-status fields must be retained.'),
        ('assets/research/assessments.json', 'Published review register; approved structured assessments are applied to the resolved dossiers.'),
        ('data/schema/person.schema.json', 'Resolved person dossier schema.'),
        ('assets/research/free-space-index.json', 'External-study directory, availability and links to dated public summaries; not full external page contents.'),
    ]:
        digest = sha256()
        with (WEB / relative).open('rb') as handle:
            for chunk in iter(lambda: handle.read(131072), b''):
                digest.update(chunk)
        releases.append({'url': '/' + relative, 'scope': scope, 'bytes': (WEB / relative).stat().st_size, 'sha256': digest.hexdigest()})
    manifest = {'schema_version': '1.0', 'scope': 'Published public research only. Local notes, staged decisions, private originals and external full studies are not included unless explicitly linked as published content.',
                'latest_research_update': max(dates) if dates else None,
                'research_date_basis': 'Latest explicit research_findings.updated or assessment.reviewed date in the published dossiers/register; not a rebuild date or a claim every page was reviewed then.',
                'datasets': datasets, 'bulk_exports': releases,
                'resolved_dossiers': {'count': dossier_count, 'sha256': dossier_hash.hexdigest(), 'fingerprint_basis': 'Sorted dossier filenames, NUL separator, then exact file bytes.', 'url_template': '/people/{catalogue_id}.json', 'scope': 'Current reviewed structured values where an approved assessment exists; otherwise imported evidence with its existing uncertainty. Original values remain under imported.'}}
    build_id = sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()[:20]
    old_path = WEB / 'data/manifest.json'
    old = json.loads(old_path.read_text()) if old_path.exists() else {}
    manifest.update(build_id=build_id, generated_at=old.get('generated_at') if old.get('build_id') == build_id else datetime.now(timezone.utc).isoformat(timespec='seconds'))
    write(old_path, manifest)
    chunk_links = ''.join(f'<li>{escape(d["name"].title())}: {d["count"]:,} entries — ' + ' · '.join(f'<a href="{c["url"]}">{i + 1}</a>' for i, c in enumerate(d['chunks'])) + '</li>' for d in datasets)
    body = f'<section class="data-access" aria-labelledby="access-title"><div class="data-section-head"><span class="r-kicker">Current release</span><h2 id="access-title">Current data and small downloads.</h2></div><p><a href="/data/manifest.json"><strong>Build manifest (JSON)</strong></a> · Build <code>{build_id}</code> · Assembled {escape(manifest["generated_at"])}. Latest dated person research or review: {escape(manifest["latest_research_update"] or "not recorded")}.</p><p>Start with the small indexes below, then follow each person’s JSON link for the current resolved dossier. Approved reviews override imported fields; <code>imported</code> preserves the original values and provenance. Unreviewed fields retain their existing qualifications. The bulk <code>people.json</code> export is an imported research snapshot, not the reviewed interface.</p><p>The manifest records dataset scopes, entry counts, byte sizes and SHA-256 hashes. Re-fetch it when resuming research; a changed build identifier means the listed data changed. Build time is separate from research dates.</p><details class="data-chunks"><summary>Browse small JSON chunks</summary><ul>{chunk_links}</ul></details><p class="data-browse-links"><a href="/catalogue/browse/">Browse all people without JavaScript</a> · <a href="/branches/browse/">Browse all family groups without JavaScript</a></p></section>'
    block(WEB / 'data/index.html', 'research-access', body)
    llms_path = WEB / 'llms.txt'
    if llms_path.exists():
        text = llms_path.read_text()
        intro = ('<!-- research-access:start -->\n'
                 '## Current research interface\n\n'
                 '- Start at https://glasgow.phenotype.dev/data/manifest.json for the current content fingerprint, separate research dates, scopes, counts and small index chunks.\n'
                 '- Follow person json_url links for resolved dossiers: approved reviews override imported fields, with originals under imported and provenance preserved. Bulk people.json is an imported snapshot.\n'
                 '- Static browse routes: https://glasgow.phenotype.dev/catalogue/browse/ and https://glasgow.phenotype.dev/branches/browse/. Source pages include published evidence without JavaScript.\n'
                 '- External studies and private originals are not included in full. Dated safe study summaries: https://glasgow.phenotype.dev/free-space/. Browser-local decisions are unpublished until exported and deployed.\n'
                 '<!-- research-access:end -->\n\n')
        text = re.sub(r'<!-- research-access:start -->.*?<!-- research-access:end -->\s*', '', text, flags=re.S)
        write(llms_path, intro + text)
    for name, rows in [('catalogue', people), ('branches', branches)]:
        count = (len(rows) + CHUNK_SIZE - 1) // CHUNK_SIZE
        for i in range(count):
            url = f'/{name}/browse/' + (f'page-{i + 1}.html' if i else '')
            links = []
            for row in rows[i * CHUNK_SIZE:(i + 1) * CHUNK_SIZE]:
                label = row.get('name') or row.get('label')
                target = safe_href(row.get('html_url') or row.get('url'))
                if name == 'catalogue' and row.get('catalogue_id') in merged:
                    label = row['id']
                    detail = merged[row['catalogue_id']]
                elif name == 'catalogue':
                    years = person_dates.get(row.get('catalogue_id'), vital_years(row))
                    detail = ' · '.join(str(v) for v in (row.get('id'), years) if v)
                else:
                    detail = row.get('description') or 'Imported tree group. Relationships require independent evidence.'
                # A withheld row has no page: print its name without a link.
                name_html = f'<a href="{escape(target, quote=True)}">{escape(label)}</a>' if target else escape(label)
                links.append(f'<li>{name_html} — {escape(detail)}</li>')
            nav = ' · '.join(f'<strong aria-current="page">{n + 1}</strong>' if n == i else
                             f'<a href="/{name}/browse/{"" if n == 0 else f"page-{n + 1}.html"}">{n + 1}</a>'
                             for n in range(count))
            content = f'<p>{len(rows):,} entries. Page {i + 1} of {count}. These links work without JavaScript. Use the <a href="/{name}/">interactive page</a> to filter results.</p><nav aria-label="Index pages" style="overflow-wrap:anywhere;line-height:2">{nav}</nav><ul>{"".join(links)}</ul>'
            destination = WEB / url.lstrip('/') / 'index.html' if url.endswith('/') else WEB / url.lstrip('/')
            write(destination, page(template, 'Browse people' if name == 'catalogue' else 'Browse family groups', content, url))
        for path, redirect in obsolete_browse_pages(WEB / name / 'browse', count):
            write(path, redirect)
        block(WEB / name / 'index.html', 'static-browse', f'<p><a href="/{name}/browse/">Browse {"the name index" if name == "catalogue" else "family groups"}</a> · <a href="/data/">Download research data</a></p>')
    return Counter(research_access=1, index_chunks=sum(len(d['chunks']) for d in datasets))


if __name__ == '__main__':
    print(dict(repair()))
