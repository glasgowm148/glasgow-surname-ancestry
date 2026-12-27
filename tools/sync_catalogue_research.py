"""Check or refresh existing person research without rebuilding the whole site.

Only reviewed findings sections and the maintained WikiTree update queue are
published. This does not infer amendments, create people, or change tree data.
"""
import argparse
import contextlib
import json
import re
import sys
from copy import deepcopy
from collections import Counter
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.relationship_update_changes import catalogue_changes

try:
    import build_research_catalog as catalogue
    from public_privacy import from_sources, public_capture
    from site_html import read_html
    import repair_person_hierarchy as hierarchy
    from repair_person_hierarchy import _profile_update_panel, revise, render_person_dossier
except ModuleNotFoundError:
    from tools import build_research_catalog as catalogue
    from tools.public_privacy import from_sources, public_capture
    from tools.site_html import read_html
    from tools import repair_person_hierarchy as hierarchy
    from tools.repair_person_hierarchy import _profile_update_panel, revise, render_person_dossier

WEB = ROOT / "www"


cached_hierarchy_sources = hierarchy.cached_hierarchy_sources


def refresh_family_branch_parents(profile_ids, *, site_root=WEB, write=False):
    """Refresh family cards and counts from current public research accounts."""
    requested = {str(ident).casefold() for ident in profile_ids}
    branch_path = site_root / 'assets/research/branches.json'
    if not branch_path.is_file():
        return []
    branches = read_json(branch_path)
    changed = []
    metadata_changed = False
    record_path = site_root / 'assets/research/record-index.json'
    records = read_json(record_path) if record_path.exists() else None
    catalogue_path = site_root / 'data/catalogue-search-index.json'
    registry_path = site_root / 'assets/research/registry.json'
    packed_path = site_root / 'assets/v3/registry-packed.json'
    catalogue = read_json(catalogue_path) if catalogue_path.exists() else []
    registry = read_json(registry_path) if registry_path.exists() else []
    by_catalogue = {str(row.get('id') or '').casefold(): row for row in catalogue}
    by_registry = {str(row.get('slug') or '').casefold(): row for row in registry}
    added_members = set()
    added_branches = set()
    projection_changed = False
    projection_branches = set()
    affected_roots = set()
    candidate_fathers = {}
    for child_slug in requested & by_catalogue.keys() & by_registry.keys():
        account_path = site_root / 'people' / (child_slug + '.json')
        if not account_path.is_file():
            continue
        account = read_json(account_path)
        fathers = [relation for relation in account.get('relationships', {}).get('parents', [])
                   if relation.get('relationship') == 'father'
                   and relation.get('publication_status') == 'approved'
                   and relation.get('lifecycle') == 'current'
                   and relation.get('display') == 'current'
                   and relation.get('status') not in
                   {None, '', 'unknown', 'unmarked', 'rejected', 'excluded', 'contradicted', 'non_biological'}]
        if len(fathers) == 1:
            candidate_fathers[child_slug] = str(fathers[0].get('id') or '').casefold()
    for branch in branches:
        if branch.get('kind') != 'family' or not branch.get('rootId'):
            continue
        root_id = str(branch['rootId'])
        root_slug = root_id.casefold()
        members = {str(member).casefold() for member in branch.get('members', [])}
        prior_members = members.copy()
        for child_slug, father_slug in sorted(candidate_fathers.items()):
            father_row = by_catalogue.get(father_slug)
            if father_row is None:
                continue
            father_root = (father_row or {}).get('family_root') or {}
            if (father_slug not in members or father_slug != root_slug
                    and str(father_root.get('id') or '').casefold() != root_slug):
                continue
            child_row = by_catalogue[child_slug]
            prior_root = child_row.get('family_root') or {}
            if prior_root and str(prior_root.get('id') or '').casefold() != root_slug:
                continue
            root = deepcopy(prior_root or father_root) if prior_root or father_root else {
                'id': root_id, 'name': by_registry.get(root_slug, {}).get('name') or root_id,
                'catalogue_id': root_slug, 'distance': 0,
            }
            if not prior_root:
                root['distance'] = int(root.get('distance') or 0) + 1
            existing_root = next((item for item in child_row.get('family_roots', [])
                                  if str(item.get('id') or '').casefold() == root_slug), None)
            roots = [*[
                item for item in child_row.get('family_roots', [])
                if str(item.get('id') or '').casefold() != root_slug
            ], deepcopy(existing_root or root)]
            if child_row.get('family_root') != root or child_row.get('family_roots') != roots:
                child_row['family_root'] = root
                child_row['family_roots'] = roots
                projection_changed = True
                projection_branches.add(branch['id'])
                affected_roots.add(root_slug)
            child_id = by_registry[child_slug].get('id') or child_slug
            children = father_row.setdefault('children', [])
            if not any(str(item.get('id') or '').casefold() == child_slug for item in children):
                children.append({'id': child_id, 'name': by_registry[child_slug].get('name') or child_id,
                                 'withheld': False, 'outside_export': False})
                projection_changed = True
                projection_branches.add(branch['id'])
                affected_roots.add(root_slug)
            members.add(child_slug)
            if child_slug not in prior_members:
                added_members.add(child_slug)
                affected_roots.add(root_slug)
        if members != prior_members:
            branch['members'] = sorted(members)
            branch['count'] = len(members)
            branch['countries'] = dict(Counter(
                (by_registry[member].get('country') or 'other')
                for member in members if member in by_registry
            ))
            metadata_changed = True
            added_branches.add(branch['id'])
            for member in members:
                row = by_registry.get(member)
                if row is not None and branch['id'] not in row.get('branches', []):
                    row['branches'] = [*row.get('branches', []), branch['id']]
    if added_members or projection_changed:
        root_counts = Counter(
            str((row.get('family_root') or {}).get('id') or '').casefold()
            for row in catalogue if row.get('family_root')
        )
        for row in catalogue:
            primary = row.get('family_root') or {}
            root_id = str(primary.get('id') or '').casefold()
            if root_id in affected_roots:
                primary['catalogued_members'] = root_counts[root_id]
                for item in row.get('family_roots', []):
                    if str(item.get('id') or '').casefold() == root_id:
                        item['catalogued_members'] = root_counts[root_id]
        if write:
            write_json(catalogue_path, catalogue)
            (site_root / 'data/people-index.js').write_text(
                'window.glasgowPeopleIndex=' + json.dumps(catalogue, ensure_ascii=False, separators=(',', ':')) + ';\n',
                encoding='utf-8',
            )
            if added_members:
                write_json(registry_path, registry)
            if added_members and packed_path.exists():
                packed = read_json(packed_path)
                slug_index = packed['fields'].index('slug')
                branch_index = packed['fields'].index('branches')
                for row in packed['rows']:
                    member = by_registry.get(str(row[slug_index]).casefold())
                    if member is not None:
                        row[branch_index] = member.get('branches', [])
                write_json(packed_path, packed)
    for branch in branches:
        ident = str(branch.get('rootId') or branch.get('root') or '')
        members = {str(member).casefold() for member in branch.get('members', [])}
        if ident.casefold() not in requested and not members.intersection(requested):
            continue
        person_path = site_root / 'people' / (ident.lower() + '.json')
        page_path = site_root / 'branches' / branch['id'] / 'index.html'
        if not person_path.is_file() or not page_path.is_file():
            continue
        person = read_json(person_path)
        page = BeautifulSoup(page_path.read_text(encoding='utf-8'), 'html.parser')
        before_page = str(page)
        tree = page.select_one('.r-family-tree')
        row = tree.find('div', class_='r-family-row', recursive=False) if tree else None
        if row is None:
            continue
        parents = [p for p in person.get('relationships', {}).get('parents', [])
                   if p.get('display') not in {'hidden', 'withheld', 'historical', 'alternative', 'superseded'}
                   and p.get('lifecycle') not in {'historical', 'alternative', 'superseded', 'retired'}]
        cards = []
        for parent in parents:
            name = escape(str(parent.get('name') or parent.get('id') or 'Parent'))
            href = str(parent.get('url') or parent.get('wikitree_url') or '')
            # An attached relative need not have a published person page.
            if href.startswith('/people/') and not (site_root / urlsplit(href).path.lstrip('/')).is_file():
                href = ''
            link = (f'<a data-r-person-link="{escape(str(parent.get("id") or ""), quote=True)}" '
                    f'href="{escape(href, quote=True)}">{name}</a>') if href.startswith(('/', 'https://')) else name
            probability = parent.get('probability') or {}
            label = parent.get('status_label') or 'Unassessed parent'
            if parent.get('status') in (None, 'unknown') and parent.get('tree_status_label'):
                label = parent['tree_status_label']
            if probability.get('value') is not None:
                label = probability.get('label') or f'{label} · {probability["value"] * 100:g}%'
            cards.append(f'<div class="r-family-person">{link}'
                         f'<span class="r-caption">{escape(str(parent.get("relationship") or "parent").title())}</span>'
                         f'<span class="r-chip" data-status="{escape(str(parent.get("status") or "unknown"), quote=True)}">'
                         f'{escape(str(label))}</span></div>')
        markup = '<div class="r-family-row">' + (''.join(cards) or '<span class="r-caption">No parents attached in this model</span>') + '</div>'
        replacement = BeautifulSoup(markup, 'html.parser').div
        if str(row) != str(replacement):
            row.replace_with(replacement)
        # A child's parent regrade must also reach the parent's child card.
        relatives = {str(relative.get('id') or '').casefold(): relative
                     for group in ('parents', 'spouses', 'children')
                     for relative in person.get('relationships', {}).get(group, [])
                     if relative.get('display') not in {'hidden', 'withheld', 'historical', 'alternative', 'superseded'}
                     and relative.get('lifecycle') not in {'historical', 'alternative', 'superseded', 'retired'}}
        for card in tree.select('.r-family-person'):
            anchor = card.select_one('a[data-r-person-link]')
            relative = relatives.get(str(anchor.get('data-r-person-link')).casefold()) if anchor else None
            chip = card.select_one('.r-chip')
            if not relative or chip is None:
                continue
            rating = relative.get('probability') or {}
            label = relative.get('status_label') or 'Unassessed relationship'
            if relative.get('status') in (None, 'unknown'):
                label = relative.get('tree_status_label') or label
            if rating.get('value') is not None:
                label = rating.get('label') or f'{label} · {rating["value"] * 100:g}%'
            chip.string = str(label)
            chip['data-status'] = relative.get('status') or 'unknown'
        before_counts = (branch.get('record_count'), branch.get('review_count'))
        if members:
            reviewed = 0
            for member in members:
                account_path = site_root / 'people' / (member + '.json')
                if account_path.exists():
                    account = read_json(account_path)
                    reviewed += any(section.get('category') == 'conclusion'
                                    and section.get('markdown', '').strip() not in {'', 'No sourced conclusion recorded yet.'}
                                    for finding in account.get('research_findings', [])
                                    for section in finding.get('sections', []))
            branch['review_count'] = reviewed
            if records is not None:
                branch['record_count'] = len({record['id'] for record in records
                                             if str(record.get('p') or '').casefold() in members})
            totals = page.select('.r-group-stats > span > strong')
            if len(totals) == 3:
                if branch['id'] in added_branches:
                    totals[0].string = str(branch.get('count', len(members)))
                totals[1].string = str(branch.get('record_count', 0))
                totals[2].string = str(branch['review_count'])
            if branch['id'] in added_branches and branch.get('countries'):
                legend = page.select_one('.r-country-legend')
                if legend is not None:
                    colours = {'america': ('#aa7036', 'United States'),
                               'scotland': ('#496e95', 'Scotland'),
                               'ireland': ('#33786b', 'Ireland / Ulster'),
                               'canada': ('#8b5f40', 'Canada'),
                               'oceania': ('#776499', 'Australia / New Zealand')}
                    markup = ''.join(
                        '<span class="r-country" style="--c:{}">{}</span><span class="r-caption">{}</span>'.format(
                            *colours.get(country, ('#777c76', 'Other / unknown')), count)
                        for country, count in sorted(branch['countries'].items(), key=lambda pair: -pair[1])
                    )
                    legend.replace_with(BeautifulSoup('<div class="r-country-legend">' + markup + '</div>', 'html.parser').div)
            if branch['id'] in added_branches:
                earliest = page.select_one('.r-linklist')
                if earliest is not None and by_registry:
                    items = sorted((by_registry[m] for m in members if m in by_registry),
                                   key=lambda item: (item.get('from') or 9999, item.get('name') or ''))[:5]
                    markup = ''.join(
                        f'<a href="{escape(item.get("url") or "", quote=True)}"><span><strong>{escape(item.get("name") or "")}</strong><br/><small>{escape(item.get("birth") or "Date not established")} · {escape(item.get("birthPlace") or "Place not established")}</small></span><span>→</span></a>'
                        for item in items
                    )
                    earliest.clear()
                    earliest.append(BeautifulSoup(markup, 'html.parser'))
        counts_changed = before_counts != (branch.get('record_count'), branch.get('review_count'))
        metadata_changed |= counts_changed
        if str(page) == before_page and not counts_changed and branch['id'] not in projection_branches:
            continue
        changed.append(branch['id'])
        if write:
            page_path.write_text(str(page), encoding='utf-8')
    if write and metadata_changed:
        branch_path.write_text(json.dumps(branches, ensure_ascii=False, indent=2) + '\n')
    return changed


def public_findings(identifiers, policy):
    """Apply the public boundary to maintained notes before dossier rendering."""
    return policy.project(catalogue._load_research_findings(identifiers))

CATEGORIES = {
    "conclusion": ("research-update", "Current research conclusion"),
    "sources": ("research-findings", "Case-file source findings"),
    "assessment": ("evidence", "Identity and relationship assessments"),
    "actions": ("questions", "Unresolved questions and next steps"),
    "notes": ("research-notes", "Other research notes"),
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


CATALOGUE_UPDATE_FIELDS = (
    "needs_wikitree_update", "wikitree_update_summary",
    "wikitree_update_relationship_changes", "wikitree_update_significance",
)


def awaiting_creation(row, update):
    """A reviewed person awaiting a new WikiTree profile: WikiTree work with no correction to queue.

    queue_catalogue_creations sets its flag and summary; the sync keeps them.
    """
    return not update and bool(row.get("pending_profile_creation"))


def select_profile_update(queued, dossier, row):
    """Keep reviewed pending creations when there is no queued amendment.

    These updates come from the creation publisher, not the existing-profile
    amendment queue. The caller still applies its normal privacy filter.
    """
    if queued is not None:
        return queued
    stored = dossier.get("wikitree_update") or {}
    if (dossier.get("pending_profile_creation") is True
            and row.get("pending_profile_creation") is True
            and stored.get("pending") is True
            and stored.get("new_profile") is True):
        return stored
    return None


def merge_catalogue_updates(updates):
    """Apply this sync's update fields to the latest shared rows, never its snapshot."""
    path = WEB / "data/catalogue-search-index.json"
    rows = read_json(path)
    for row in rows:
        changes = updates.get(row["id"], {})
        row.update({key: changes[key] for key in CATALOGUE_UPDATE_FIELDS if key in changes})
    write_json(path, rows)
    (WEB / "data/people-index.js").write_text(
        "window.glasgowPeopleIndex=" + json.dumps(rows, ensure_ascii=False, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )
    return rows


def update_data(update):
    if not update:
        return None
    draft = update.get("proposed_wikitext") or update.get("draft_wikitext") or ""
    return {
        "profile_id": update["profile_id"],
        "significance": int(update.get("significance") or 0),
        "summary": update.get("summary") or "",
        "remote_captured_at": update.get("remote_captured_at") or "",
        "remote_revision": update.get("remote_revision") or "",
        "remote_wikitext": update.get("remote_wikitext") or "",
        "draft_wikitext": draft,
        "manual_update": bool(update.get("manual_update")),
        "pending": bool(update.get("pending", True)),
        **({"requires_draft_reconciliation": True}
           if update.get("requires_draft_reconciliation") else {}),
        **({"comparison_withheld": True, "public_addition_wikitext": update["public_addition_wikitext"]}
           if update.get("comparison_withheld") else {}),
        **({key: update[key] for key in ("new_profile", "action", "assessment", "profile_url")
            if key in update} if update.get("new_profile") else {}),
        **({"relationship_changes": update["relationship_changes"]} if update.get("relationship_changes") else {}),
        **({"application_review": {key: update["application_review"][key]
                                   for key in ("reviewed_on", "status", "assessment")
                                   if key in update["application_review"]}}
           if update.get("application_review") else {}),
    }


def completed_comparisons(evidence, queue_payload, policy=None):
    """Materialise a read-only current-vs-draft comparison for completed work."""
    policy = policy or from_sources(evidence)
    profiles = evidence.get("profiles", {})
    reopened = set(queue_payload.get("reopened_completed_profiles", []))
    entries = queue_payload.get("entries", {})
    completed = set(queue_payload.get("completed_live_profiles", [])) - reopened
    comparisons = {}
    for profile_id in sorted(completed):
        capture = profiles.get(profile_id) or {}
        if profile_id.casefold() in policy.blocked or not public_capture(capture):
            continue
        current = str(capture.get("biography_wikitext") or "").strip()
        if not current:
            continue
        spec = entries.get(profile_id) or {}
        if spec.get("private_comparison"):
            # Closing a review does not clear the restriction on the full text.
            continue
        revision = capture.get("last_updated") or ""
        try:
            revision = catalogue._format_profile_timestamp(revision)
        except (AttributeError, TypeError, ValueError):
            revision = str(revision)
        comparisons[profile_id] = policy.project({
            "profile_id": profile_id,
            "remote_wikitext": current,
            "draft_wikitext": current,
            "remote_captured_at": capture.get("captured_at") or "",
            "remote_revision": revision,
            "summary": "The prepared amendment is already on WikiTree; no pending biography change.",
            "pending": False,
            "significance": int(spec.get("significance") or 0),
            "profile_url": capture.get("profile_url") or f"https://www.wikitree.com/wiki/{profile_id}",
        })
    return comparisons


def article_html(finding, section, links):
    meta = escape(finding["profile_id"])
    if finding.get("updated"):
        meta += " · updated " + escape(finding["updated"])
    return (f'<article class="research-finding"><h3>{escape(section["title"])}</h3>'
            f'<p class="finding-meta">{meta}</p>'
            + catalogue._render_findings_markdown(section["markdown"], links) + "</article>")


def plain(node):
    return " ".join(node.get_text(" ", strip=True).split())


def reconciliation_panel_issues(panel, display):
    """A held replacement has a warning and a live link, never an editable draft."""
    link = panel.select_one("a[href]")
    if (panel.select_one("textarea, #profile-update-draft, #profile-update-current")
            or " ".join(display["summary"].split()) not in plain(panel)
            or not link or link["href"] != display["profile_url"]):
        return ["draft reconciliation notice"]
    return []


def maintained_vitals(root, web):
    """Include approved revisions and withdrawals, leaving other reviews alone."""
    path = root / "research/vital_assessments.json"
    if not path.is_file():
        return None
    registry = web / "assets/research/assessments.json"
    public = read_json(registry) if registry.is_file() else {}
    managed = set(public.get("maintained_assessment_ids", []))
    by_subject = {}
    for review in read_json(path)["assessments"]:
        managed.add(review["id"])
        if review.get("status") == "approved":
            by_subject.setdefault(review["subject"].casefold(), {})[review["id"]] = review
    return managed, by_subject


def discrepancies(dossier, soup, findings, update, row, links, comparison=None, *, vitals=None):
    issues = []
    new_layout = bool(soup.select_one(".person-dossier-readable"))
    if dossier.get("research_findings", []) != findings:
        issues.append("findings data")
    if vitals is not None:
        managed, by_subject = vitals
        published = {r["id"]: r for r in dossier.get("research_assessments", []) if r.get("id") in managed}
        if published != by_subject.get(dossier["id"].casefold(), {}):
            issues.append("vital assessment")
    if new_layout:
        # The shared presentation reads the refreshed dossier model and keeps
        # the full finding text in Archive and tools; the old per-category
        # disclosure checks no longer describe the primary reading view.
        desired = update_data(update)
        if dossier.get("wikitree_update") != desired:
            issues.append("update data")
        if comparison and dossier.get("wikitree_comparison") != comparison:
            issues.append("comparison data")
        display = update or comparison
        panel = soup.select_one("#wikitree-update")
        if bool(panel) != bool(display):
            issues.append("update panel")
        elif display and display.get("requires_draft_reconciliation"):
            issues.extend(reconciliation_panel_issues(panel, display))
        elif display:
            expected_draft = display.get("proposed_wikitext") or display.get("draft_wikitext") or ""
            draft = panel.select_one("#profile-update-draft")
            if not draft or draft.get_text() != expected_draft:
                issues.append("visible draft")
            if display.get("remote_wikitext") and not panel.select_one("#profile-update-current"):
                issues.append("visible current capture")
        if bool(row.get("needs_wikitree_update")) != (bool(update) or awaiting_creation(row, update)):
            issues.append("update flag")
        if not awaiting_creation(row, update) and row.get("wikitree_update_summary", "") != (update["summary"] if update else ""):
            issues.append("search update summary")
        if (row.get('wikitree_update_relationship_changes') or []) != catalogue_changes(update):
            issues.append('search relationship changes')
        if int(row.get("wikitree_update_significance") or 0) != (int(update["significance"]) if update else 0):
            issues.append("search update significance")
        # Only a relationship-only change needs this expensive comparison.
        # Any other discrepancy already schedules the final hierarchy render.
        if not issues:
            rendered = render_person_dossier(dossier['id'])
            if rendered:
                expected_family = BeautifulSoup(rendered, 'html.parser').select_one('#family')
                visible_family = soup.select_one('#family')
                if expected_family is not None and str(expected_family) != str(visible_family):
                    issues.append('visible relationships')
        return issues
    for finding in findings:
        for section in finding["sections"]:
            target = soup.find(id=CATEGORIES[section["category"]][0])
            expected = plain(BeautifulSoup(article_html(finding, section, links), "html.parser"))
            if not target or re.sub(r"\s+", "", expected) not in re.sub(r"\s+", "", plain(target)):
                issues.append("visible finding: " + section["title"])
    desired = update_data(update)
    actual = dossier.get("wikitree_update")
    if actual != desired:
        issues.append("update data")
    if comparison and dossier.get("wikitree_comparison") != comparison:
        issues.append("comparison data")
    panel = soup.select_one("#wikitree-update")
    display = update or comparison
    if bool(panel) != bool(display):
        issues.append("update panel")
    elif display and display.get("requires_draft_reconciliation"):
        issues.extend(reconciliation_panel_issues(panel, display))
    elif display:
        draft = panel.select_one("#profile-update-draft")
        summary = panel.select_one(".lede")
        expected_draft = display.get("proposed_wikitext") or display.get("draft_wikitext") or ""
        if not draft or draft.get_text() != expected_draft:
            issues.append("visible draft")
        if not summary or plain(summary) != " ".join(display.get("summary", "").split()):
            issues.append("visible update summary")
        if display.get("remote_wikitext") and not panel.select_one("#profile-update-current"):
            issues.append("visible current capture")
    if bool(row.get("needs_wikitree_update")) != (bool(update) or awaiting_creation(row, update)):
        issues.append("update flag")
    if not awaiting_creation(row, update) and row.get("wikitree_update_summary", "") != (update["summary"] if update else ""):
        issues.append("search update summary")
    if (row.get('wikitree_update_relationship_changes') or []) != catalogue_changes(update):
        issues.append('search relationship changes')
    if int(row.get("wikitree_update_significance") or 0) != (int(update["significance"]) if update else 0):
        issues.append("search update significance")
    return issues


def refresh_person(soup, findings, update, links):
    research = soup.select_one("#research, #research-stack")
    if not research:
        raise ValueError("Existing dossier has no research container")
    for category, (identifier, title) in CATEGORIES.items():
        sections = [(f, s) for f in findings for s in f["sections"] if s["category"] == category]
        target = soup.find(id=identifier)
        if not target and sections:
            target = soup.new_tag("details", id=identifier, attrs={"class": "r-disclosure r-original-research"})
            summary = soup.new_tag("summary"); summary.string = title; target.append(summary)
            target.append(soup.new_tag("div", attrs={"class": "disclosure-body"}))
            research.append(target)
        if not target:
            continue
        body = target.select_one(".disclosure-body") or target.select_one(".research-section-body")
        if body is None and target.name == "section" and identifier == "research-update":
            for placeholder in target.select(".r-caption"):
                if plain(placeholder).startswith("No separately maintained research assessment"):
                    placeholder.decompose()
            body = soup.new_tag("div", attrs={"class": "disclosure-body"})
            target.append(body)
        if body is None:
            raise ValueError(f"Unknown research section layout: {identifier}")
        for old in body.select(".research-finding"):
            old.decompose()
        for finding, section in sections:
            body.append(BeautifulSoup(article_html(finding, section, links), "html.parser"))
        if sections:
            for p in body.find_all("p", recursive=False):
                if plain(p).startswith("No formal open question"):
                    p.decompose()
    for old in soup.select("#wikitree-update"):
        parent = old.parent
        heading = parent.find("summary", recursive=False)
        if parent.name == "details" and heading and "Prepared WikiTree updates" in plain(heading):
            parent.decompose()
        else:
            old.decompose()
    for link in soup.select('.v3-inline-links a[href="#wikitree-update"]'):
        link.decompose()
    if update:
        tools = soup.select_one("#research-tools")
        if tools is None:
            tools = soup.new_tag("div", id="research-tools")
            research.append(tools)
        wrapper = soup.new_tag("details", attrs={"class": "r-disclosure"})
        heading = soup.new_tag("summary"); heading.string = "Prepared WikiTree comparison" if not update.get("pending", True) else "Prepared WikiTree updates — Needs updated on WikiTree"
        wrapper.append(heading)
        wrapper.append(BeautifulSoup(_profile_update_panel(update), "html.parser"))
        tools.insert(1, wrapper)
        inline = soup.select_one(".v3-inline-links")
        if inline is not None:
            link = soup.new_tag("a", href="#wikitree-update"); link.string = "WikiTree comparison →" if not update.get("pending", True) else "Needs updated on WikiTree →"; inline.append(link)
        if not any("profile-update.js" in script.get("src", "") for script in soup.select("script[src]")):
            soup.body.append(soup.new_tag("script", src=f"/people/profile-update.js?v={catalogue.CATALOGUE_ASSET_VERSION}", defer=True))
    return revise(str(soup))[0]


def refresh_catalogue_summaries(rows):
    pending = sorted((r for r in rows if r.get("needs_wikitree_update")),
                     key=lambda r: (-r["wikitree_update_significance"], r["name"].casefold()))
    for relative in ("catalogue.html", "catalogue/index.html", "catalogue/advanced.html", "people/index.html"):
        path = WEB / relative
        if not path.is_file():
            continue
        old = path.read_text(encoding="utf-8")
        soup = BeautifulSoup(old, "html.parser")
        for link in soup.select('a[href]'):
            href = link["href"]
            if href.startswith(("?missingProfile=", "/?missingProfile=")):
                link["href"] = "/catalogue/?missingProfile=1&sort=birth%3Aasc#catalogue-filters"
            elif href.startswith(("?needsUpdate=", "/?needsUpdate=")):
                link["href"] = "/catalogue/?needsUpdate=1&sort=significance%3Adesc#catalogue-filters"
        for statistic in soup.select(".statistics-summary > div"):
            label = statistic.find("span")
            if label and plain(label) == "Historical people":
                statistic.find("strong").string = f"{len(rows):,}"
        for link in soup.select('a[href*="needsUpdate"]'):
            label, count = link.find("strong"), link.find("span")
            if label and count and plain(label) in {"Needs updated on WikiTree", "WikiTree profiles to update"}:
                count.string = f"{len(pending):,} profiles ranked by update priority, with paste-ready or exact manual corrections"
        missing = [row for row in rows if row.get("missing_profile")]
        for link in soup.select('a.browse-card[href*="missingProfile"]'):
            count = link.find("span")
            if count:
                ready = sum(row.get("profile_work_status") == "creation_ready" for row in missing)
                candidates = sum(row.get("profile_work_status") == "existing_profile_candidate" for row in missing)
                held = len(missing) - ready - candidates
                count.string = f"{len(missing):,} documentary identities without confirmed destinations: {ready:,} creation-ready, {candidates:,} possible existing-profile matches on HOLD, and {held:,} with identity, source or supporting-page work remaining"
        preview = soup.select_one(".wikitree-update-preview")
        if preview:
            description = preview.find("p", recursive=False)
            if description:
                description.string = f"{len(pending):,} entries await WikiTree review. The queue includes suggested corrections and draft profiles. Some drafts are on hold while their identity or sources are checked."
            grid = preview.select_one(".wikitree-update-grid")
            if grid:
                grid.clear()
                for row in pending[:8]:
                    ident = read_json(WEB / "people" / (row["id"] + ".json"))["wikitree_update"]["profile_id"]
                    destination = (f'<a href="https://www.wikitree.com/wiki/{ident}">{ident}</a>'
                                   if row.get("has_profile") else "New profile draft")
                    grid.append(BeautifulSoup(
                        f'<article><div><p class="kicker">Significance {row["wikitree_update_significance"]}/100</p>'
                        f'<h3><a href="/people/{row["id"]}.html#wikitree-update">{escape(row["name"])}</a></h3>'
                        f'<p>{destination}</p></div>'
                        f'<p>{escape(row["wikitree_update_summary"])}</p></article>', "html.parser"))
        if str(soup) != old:
            path.write_text(str(soup), encoding="utf-8")


def _run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles", nargs="*", help="Profile IDs; default: every case with findings or an update")
    parser.add_argument("--write", action="store_true", help="Refresh reviewed existing dossiers and queue presentation")
    args = parser.parse_args()
    evidence = catalogue._load_wikitree_evidence()
    policy = from_sources(evidence)
    update_report = []
    updates = catalogue._load_profile_updates(
        evidence, report=update_report, profile_ids=set(args.profiles) or None)
    queue_payload = read_json(catalogue.PROFILE_UPDATE_QUEUE)
    comparisons = completed_comparisons(evidence, queue_payload)
    vitals = maintained_vitals(ROOT, WEB)
    rows = read_json(WEB / "data/catalogue-search-index.json")
    by_slug = {r["id"]: r for r in rows}
    links = {p["id"]: p.get("slug", p["id"].lower()) for p in read_json(WEB / "data/people-index.json")}
    requested = set(args.profiles) or ({p.parent.name for p in (ROOT / "research").glob("*/findings.md")} | set(updates) | set(comparisons))
    manifest_path = ROOT / "data/wikitree/research-catalogue-cases.json"
    cases = read_json(manifest_path).get("cases", {}) if manifest_path.exists() else {}
    from tools.publish_retired_record_redirects import merged_accounts, publish_merged_findings
    merged = merged_accounts(ROOT, WEB, by_slug) if (ROOT / 'genealogy.toml').is_file() else {}
    archive_targets = set()
    report, missing, checked, refreshed_profiles = {}, [], 0, []
    catalogue_updates = {}
    branch_profiles = set()
    no_research_section = []
    updates_withheld = []
    for ident in sorted(requested):
        decision = cases.get(ident, {})
        if decision.get("status") in {"internal", "withheld"}:
            continue
        if decision.get("status") == "covered":
            target = WEB / "people" / (decision["profile_id"].lower() + ".html")
            if not target.exists():
                missing.append(ident)
            # An existing page needs both sides of the queue transition, even
            # when its findings are also published on the covering profile.
            own_slug = links.get(ident, ident.lower())
            own_page = WEB / "people" / (own_slug + ".json")
            was_pending = by_slug.get(own_slug, {}).get("needs_wikitree_update")
            if not own_page.exists() or (ident not in updates and not was_pending):
                continue
        if decision.get("status") == "include_record":
            ident = decision["profile_id"]
        slug = links.get(ident, ident.lower())
        if slug in merged:
            archive_targets.add(merged[slug])
            continue
        archive_targets.add(slug)
        path = WEB / "people" / (slug + ".json")
        if not path.exists() or slug not in by_slug:
            if catalogue._load_research_findings([ident]) or ident in updates:
                missing.append(ident)
            continue
        dossier = read_json(path)
        identifiers = list(dict.fromkeys([dossier["id"], *by_slug[slug].get("profile_ids", [])]))
        findings = public_findings(identifiers, policy)
        update = select_profile_update(updates.get(ident), dossier, by_slug[slug])
        if update and (update.get("private_comparison") or policy.contains_private_id(json.dumps(update_data(update), ensure_ascii=False))):
            # The captured profile text or the draft names a living person or
            # a DNA tester, or has an explicit private-comparison assessment.
            # The queued change stays in the register and the
            # queue file for the owner; it is not shown on the public page.
            updates_withheld.append(ident)
            if update.get("private_comparison") and update.get("public_addition_wikitext"):
                try:
                    from queue_profile_amendments import public_additive_update
                except ModuleNotFoundError:
                    from tools.queue_profile_amendments import public_additive_update
                update = public_additive_update(update)
                if policy.contains_private_id(json.dumps(update, ensure_ascii=False)):
                    raise ValueError("Unsafe public historical addition: " + ident)
            else:
                update = None
        html_path = path.with_suffix(".html")
        soup = BeautifulSoup(read_html(html_path, site_root=WEB), "html.parser")
        comparison = comparisons.get(ident)
        if not soup.select_one(".person-dossier-readable") and not soup.select_one("#research, #research-stack"):
            # A merge redirect or another page with no research section: there
            # is nothing to refresh here. Its findings belong on the profile it
            # was merged into; tools/check_research_publication.py reports any
            # source that has not been carried across.
            no_research_section.append(ident)
            continue
        issues = discrepancies(dossier, soup, findings, update, by_slug[slug], links, comparison, vitals=vitals)
        checked += 1
        branch_profiles.add(dossier['id'])
        if not issues:
            continue
        report[ident] = issues
        if not args.write:
            continue
        display_update = update or comparison
        rendered = None if soup.select_one(".person-dossier-readable") else refresh_person(soup, findings, display_update, links)
        dossier["research_findings"] = findings
        if update:
            dossier["wikitree_update"] = update_data(update)
        else:
            dossier.pop("wikitree_update", None)
        if comparison:
            dossier["wikitree_comparison"] = comparison
        else:
            dossier.pop("wikitree_comparison", None)
        creation = awaiting_creation(by_slug[slug], update)
        by_slug[slug].update(needs_wikitree_update=bool(update) or creation,
                            wikitree_update_summary=update["summary"] if update else
                            by_slug[slug].get("wikitree_update_summary", "") if creation else "",
                            wikitree_update_relationship_changes=catalogue_changes(update),
                            wikitree_update_significance=int(update["significance"]) if update else 0)
        catalogue_updates[slug] = {key: by_slug[slug][key] for key in CATALOGUE_UPDATE_FIELDS}
        write_json(path, dossier)
        if not soup.select_one(".person-dossier-readable"):
            html_path.write_text(rendered, encoding="utf-8")
        elif display_update is None:
            stale_update_panels = soup.select("#wikitree-update")
            if stale_update_panels:
                # The hierarchy renderer can recover legacy comparisons from HTML.
                # During queue sync, the current inputs decide whether one exists.
                for panel in stale_update_panels:
                    panel.decompose()
                html_path.write_text(str(soup), encoding="utf-8")
        # The hierarchy pass below renders new-layout pages once from the
        # updated dossier model; legacy pages keep their direct refresh.
        refreshed_profiles.append(dossier["id"])
    if args.write and report:
        rows = merge_catalogue_updates(catalogue_updates)
        # The hierarchy pass writes the approved presentation fields, then
        # refreshes the derived Bio/Marriage catalogue search fields.
        from repair_person_hierarchy import repair as repair_person_hierarchy
        repair_person_hierarchy(refreshed_profiles)
        rows = read_json(WEB / "data/catalogue-search-index.json")
        refresh_catalogue_summaries(rows)
    if args.write:
        publish_merged_findings(ROOT, web=WEB, policy=policy, only=archive_targets if args.profiles else None)
    branch_changes = refresh_family_branch_parents(branch_profiles, write=args.write)
    index_exit = 0
    if args.write and not missing:
        # The browser reads the compact worker index and detail shards.
        # Repair stale derivatives even when profile bodies need no changes.
        from tools.catalogue_search_index import refresh as refresh_catalogue_search
        refresh_catalogue_search(WEB)
        from tools.genealogy.batch_complete import refresh_after_batch
        index_exit = refresh_after_batch()
    print(json.dumps({"checked": checked, "refreshed" if args.write else "stale": report,
                      "missing_public_cases": missing,
                      "pages_without_research_section": no_research_section,
                      "updates_withheld_for_privacy": updates_withheld,
                      "refreshed_family_branches" if args.write else "stale_family_branches": branch_changes}, indent=2))
    # What the builders will still not publish for these profiles (text above
    # the first heading, sources only in editing logs, no overall conclusion,
    # register or queue entries dropped). Printed on stderr so the JSON above
    # stays machine-readable.
    try:
        from check_research_publication import main as check_publication
    except ModuleNotFoundError:
        from tools.check_research_publication import main as check_publication
    check_args = ["--baseline", str(ROOT / "data/site/research-publication-baseline.json")]
    if args.profiles:
        check_args += ["--id", *args.profiles]
    with contextlib.redirect_stdout(sys.stderr):
        publication_exit = check_publication(
            check_args, wikitree_evidence=evidence,
            profile_updates=updates, profile_update_report=update_report,
        )
    return int(bool(missing or ((report or branch_changes) and not args.write) or index_exit or publication_exit))


def main():
    with cached_hierarchy_sources():
        return _run()


if __name__ == "__main__":
    raise SystemExit(main())
