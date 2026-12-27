#!/usr/bin/env python3
"""Keep the URLs of retired record subjects usable: each redirects to its survivor.

A record-defined subject (``record-…``) retired into an existing person has no
page of its own once the catalogue is rebuilt. Its old URL redirects to the
person it became, like the WikiTree merge aliases
(``publish_wikitree_redirect_aliases.py``). The survivors come from the research
itself, never from guesses:

* ``retired_catalogue_id`` decisions in research JSON, with the person in
  ``canonical_profile_id``, ``existing_profile_id`` or ``profile_id``;
* catalogue-profile links (``research/<Person>/catalogue-profile-link.json``
  with ``catalogue_id`` and ``wikitree_id``);
* Findmypast drafts kept in a person's research folder
  (``research/<Person>/*.md`` containing ``BEGIN FMP-GLASGOW-fmp-glasgow-<id>``);
* the superseded 1577 Andrew reading (``reconcile_retired_record_subjects.py``).

Only URLs that were published are kept: those listed in
``data/site/retired-record-urls.json`` and any retired subject whose page exists
when this runs. A page the catalogue currently makes is never replaced, and
nothing is written unless the survivor's page exists.
"""
from __future__ import annotations

from html import escape
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = Path("data/site/retired-record-urls.json")
VERIFIED_ALIASES = Path("data/site/legacy-published-record-aliases.json")
SKIP = ("gray-backup", "/backups/", "/before/")
DRAFT = re.compile(r"BEGIN FMP-GLASGOW-fmp-glasgow-([0-9a-f]{12})")
PERSON = re.compile(r"[A-Z][A-Za-z'_-]+-\d+")

# These two legacy Ancestry slugs were public redirect URLs before the
# catalogue IDs gained their ``record-`` prefix.  Keep them through the same
# retired-record resolver; they are aliases only, not new identity decisions.
LEGACY_ROUTE_ALIASES = {
    "ancestry-glasgow-f6955358d5e4": "record-ancestry-glasgow-f6955358d5e4",
    "ancestry-glasgow-17b6fc36789d": "record-ancestry-glasgow-17b6fc36789d",
}


def _decisions(value):
    if isinstance(value, dict):
        if "retired_catalogue_id" in value:
            yield value
        for item in value.values():
            yield from _decisions(item)
    elif isinstance(value, list):
        for item in value:
            yield from _decisions(item)


def retired_subjects(root: Path = ROOT) -> dict[str, str]:
    """Retired record subject id -> the WikiTree id of the person it became."""
    found: dict[str, str] = {}
    for path in sorted((root / "research").rglob("*.json")):
        if any(part in path.as_posix() for part in SKIP):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for decision in _decisions(data):
            survivor = (decision.get("canonical_profile_id") or decision.get("existing_profile_id")
                        or decision.get("profile_id"))
            if isinstance(survivor, str) and PERSON.fullmatch(survivor):
                found.setdefault(str(decision["retired_catalogue_id"]), survivor)
    for path in sorted((root / "research").glob("*/catalogue-profile-link.json")):
        try:
            link = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if str(link.get("catalogue_id", "")).startswith("record-") and PERSON.fullmatch(str(link.get("wikitree_id", ""))):
            found.setdefault(link["catalogue_id"], link["wikitree_id"])
    for path in sorted((root / "research").glob("*/*.md")):
        if not PERSON.fullmatch(path.parent.name):
            continue
        for match in DRAFT.finditer(path.read_text(encoding="utf-8", errors="ignore")):
            found.setdefault(f"record-fmp-glasgow-{match[1]}", path.parent.name)
    try:
        from reconcile_retired_record_subjects import OLD, PROFILE
    except ModuleNotFoundError:
        from tools.reconcile_retired_record_subjects import OLD, PROFILE
    found.setdefault(OLD, PROFILE)
    return found


def redirect_page(old: str, new: str) -> str:
    href = f"{new.lower()}.html"
    canonical = f"https://glasgow.phenotype.dev/people/{href}"
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        f"<title>{escape(old)} is now part of {escape(new)}</title>"
        f"<link rel=\"canonical\" href=\"{escape(canonical, quote=True)}\">"
        f'<script>location.replace({json.dumps(href)}+location.search+location.hash)</script>'
        f"<meta http-equiv=\"refresh\" content=\"0; url={escape(href, quote=True)}\">"
        "</head><body><main>"
        f"<h1>This record subject is now part of {escape(new)}</h1><p>The research on this record is in "
        f"<a href=\"{escape(href, quote=True)}\">{escape(new)}</a>'s account.</p>"
        "</main></body></html>\n"
    )


def publish_verified_legacy_routes(root: Path = ROOT) -> int:
    """Retain verified, previously published redirects that a rebuild removed."""
    from tools.site_analytics import with_analytics

    manifest = root / VERIFIED_ALIASES
    if not manifest.is_file():
        return 0
    people = root / 'www/people'
    aliases = json.loads(manifest.read_text(encoding='utf-8'))['aliases']
    written = 0
    for old, new in sorted(aliases.items()):
        if old == new or not all(re.fullmatch(r'[a-z0-9-]+', ident) for ident in (old, new)):
            raise ValueError('Invalid verified legacy redirect')
        route = people / f'{old}.html'
        target = people / f'{new}.html'
        if not route.exists() and target.is_file():
            route.write_text(with_analytics(redirect_page(old, new)), encoding='utf-8')
            written += 1
    return written


def bookmark_issues(web: Path) -> list[str]:
    """Check public bookmarks even when the last inbound link was retired."""
    listed = web.parent / PUBLISHED
    verified = web.parent / VERIFIED_ALIASES
    published = set(json.loads(listed.read_text())['published']) if listed.is_file() else set()
    aliases = json.loads(verified.read_text())['aliases'] if verified.is_file() else {}
    issues = []
    for old in sorted(published | aliases.keys()):
        page = web / 'people' / f'{old}.html'
        if not page.is_file():
            issues.append(f'Missing published bookmark: {page.name}')
            continue
        # A restored dossier or a retained evidence archive can replace a redirect.
        with page.open(encoding='utf-8') as handle:
            head = handle.read(8192).split('</head>', 1)[0]
        if 'http-equiv="refresh"' not in head:
            if not page.with_suffix('.json').is_file():
                issues.append(f'Bookmark without a redirect or dossier: {page.name}')
            continue
        match = re.search(r'content="0; url=([\w-]+)\.html"', head)
        if (not match or match[1] == old or (old in aliases and match[1] != aliases[old])
                or not (page.parent / f'{match[1]}.html').is_file()):
            issues.append(f'Invalid bookmark destination: {page.name}')
    return issues


MERGED_BLOCK = re.compile(r'<!-- merged-findings:start -->.*?<!-- merged-findings:end -->', re.S)
ARCHIVE_OPEN = re.compile(r'<details\b(?=[^>]*\bid="archive-tools")[^>]*>.*?<div class="archive-body">', re.S)


def archived_findings_html(old, findings, survivor):
    """Render earlier notes in the existing archive, outside current conclusions and actions."""
    from tools.repair_person_hierarchy import _finding_entries, _safe_markdown_html, _wrap_tables
    entries = _finding_entries(old, {'research_findings': findings})
    if not entries:
        return ''
    blocks = [f'<details id="merged-notes-{escape(old)}"><summary>Research before the entries were merged</summary>'
              '<div class="archive-copy"><p>These notes came from an earlier catalogue entry. '
              'Its conclusions and proposed changes may be out of date. See the current profile for the latest assessment.</p>']
    for entry in entries:
        title = entry['title']
        if title.casefold() == 'current conclusion':
            title = 'Conclusion at the time'
        rendered = _wrap_tables(_safe_markdown_html(
            entry['markdown'], entry['base_url'], current_page=f'/people/{survivor}.html'))
        blocks.append(f'<details id="{entry["anchor"]}"><summary>{escape(title)}</summary>'
                      f'<div class="archive-copy">{rendered}</div></details>')
    return ''.join(blocks) + '</div></details>'


def merged_accounts(root, web, active):
    """A current workbench decision and its published redirect must agree."""
    from tools.queue_catalogue_creations import native_creation_merges
    merges, _ = native_creation_merges(root)
    confirmed = {}
    for old, survivor in merges.items():
        target = survivor.casefold()
        if (old in active or target not in active or not re.fullmatch(r'record-[a-z0-9_-]+', old)
                or not re.fullmatch(r'[a-z0-9_-]+', target)):
            continue
        site = web / 'people'
        path = site / (old + '.json')
        if not (path.is_file() and path.with_suffix('.html').is_file() and (site / (target + '.html')).is_file()):
            continue
        receipt = json.loads(path.read_text())
        if (receipt.get('id') == old and receipt.get('native_merge_redirect') == target
                and receipt.get('redirect_to') == f'/people/{target}.json'):
            confirmed[old] = target
    return confirmed


def publish_merged_findings(root=ROOT, *, web=None, policy=None, only=None):
    """Keep notes from retired accounts accessible without reviving an old identity."""
    from tools import build_research_catalog as catalogue
    from tools.project_paths import atomic_write_text
    from tools.public_privacy import from_sources
    from tools.record_exports import record_rows

    web = web or root / 'www'
    index = web / 'data/people-index.json'
    if not index.is_file() or not (root / 'genealogy.toml').is_file():
        return 0
    active = {row['catalogue_id'] for row in record_rows(index) if row.get('catalogue_id')}
    merged = merged_accounts(root, web, active)
    cases_path = root / 'data/wikitree/research-catalogue-cases.json'
    cases = json.loads(cases_path.read_text()).get('cases', {}) if cases_path.exists() else {}
    site = web / 'people'
    updates = {}
    blocks = {}
    # Rebuild the complete archive for each affected survivor, including when
    # several separately researched drafts have moved to the same person.
    for old, target in sorted(merged.items()):
        if only is not None and target not in only:
            continue
        path = site / (old + '.json')
        receipt = json.loads(path.read_text())
        excluded = {'internal', 'withheld', 'covered'}
        findings = [] if cases.get(old, {}).get('status') in excluded else [
            item for item in catalogue._load_research_findings([old])
            if cases.get(item['profile_id'], {}).get('status') not in excluded]
        if findings:
            if policy is None:
                policy = from_sources()
            findings = policy.project(findings)
        if not findings and not receipt.get('research_findings'):
            continue
        if findings != receipt.get('research_findings', []):
            # Leave the original superseded_documentary_account intact. These
            # are the current public sections for this source, just as on a dossier.
            receipt['research_findings'] = findings
            updates[path] = json.dumps(receipt, ensure_ascii=False, separators=(',', ':')) + '\n'
        if findings:
            block = archived_findings_html(old, findings, target)
            if policy.contains_private_id(block):
                raise ValueError(f'Withheld identifier in earlier findings for {old}')
            blocks.setdefault(target, []).append(block)

    # Remove stale blocks on reversal or reassignment. Never replace any
    # existing part of the survivor's current research or editorial copy.
    targets = set(only) & active if only is not None else active
    for target in sorted(targets):
        if not re.fullmatch(r'[a-z0-9_-]+', target):
            continue
        path = site / (target + '.html')
        if not path.is_file():
            continue
        raw = path.read_bytes()
        if target not in blocks and b'<!-- merged-findings:start -->' not in raw:
            continue
        original = raw.decode('utf-8')
        page = MERGED_BLOCK.sub('', original)
        if target in blocks:
            opening = ARCHIVE_OPEN.search(page)
            if not opening:
                raise ValueError(f'No original notes archive for {target}')
            block = '<!-- merged-findings:start -->' + ''.join(blocks[target]) + '<!-- merged-findings:end -->'
            page = page[:opening.end()] + block + page[opening.end():]
        if page != original:
            updates[path] = page
    for path, text in updates.items():
        atomic_write_text(path, text)
    return len(updates)


def publish(root: Path = ROOT) -> int:
    from tools.site_analytics import with_analytics

    site = root / "www" / "people"
    people = root / "www" / "data" / "people.json"
    current = {row.get("catalogue_id") for row in json.loads(people.read_text(encoding="utf-8"))["people"]} \
        if people.is_file() else set()
    listed = root / PUBLISHED
    published = set(json.loads(listed.read_text(encoding="utf-8"))["published"]) if listed.is_file() else set()
    written = 0
    for old, new in sorted(retired_subjects(root).items()):
        if old in current or not (site / f"{new.lower()}.html").is_file():
            continue
        aliases = [old]
        aliases.extend(alias for alias, target in LEGACY_ROUTE_ALIASES.items() if target == old)
        for alias_name in aliases:
            if alias_name != old and alias_name not in LEGACY_ROUTE_ALIASES:
                continue
            if alias_name == old and old not in published and not (site / f"{old}.html").is_file():
                continue   # never had a public URL: nothing to keep
            alias = site / f"{alias_name}.html"
            # A reviewed archive keeps the original evidence and links forward.
            # Replace it only when the surviving identity has changed.
            metadata = alias.with_suffix(".json")
            if alias.is_file() and metadata.is_file():
                account = json.loads(metadata.read_text(encoding="utf-8"))
                if (account.get("native_merge_redirect") == new.lower()
                        and account.get("superseded_documentary_account")
                        and 'id="archived-documentary-account"' in alias.read_text(encoding="utf-8")):
                    continue
            page = with_analytics(redirect_page(alias_name, new))
            if not alias.exists() or alias.read_text(encoding="utf-8") != page:
                alias.write_text(page, encoding="utf-8")
                written += 1
    publish_merged_findings(root)
    return written + publish_verified_legacy_routes(root)


if __name__ == "__main__":
    print(f"Published {publish()} retired record redirect page(s).")
