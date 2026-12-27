#!/usr/bin/env python3
"""Build the standalone viewer from the catalogue's canonical public data."""

from __future__ import annotations

import argparse
import csv
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PUBLIC_DIR = ROOT / "www" / "onetree" / "glasgow-one-tree-polished-3"
sys.path.insert(0, str(ROOT))

from tools.project_paths import merged_map_profiles  # noqa: E402
from tools.documentary_ancestry import load_chronology, load_people  # noqa: E402
from tools.sync_ancestry_atlas import CHRONOLOGY_DISPLAY_FIELDS, parent_order  # noqa: E402
from tools.captured_parent_aliases import (  # noqa: E402
    apply_parent_identity_repairs, current_parent, repairable_parent,
)


WIKITREE = "https://www.wikitree.com/wiki/"
CATALOGUE = "https://glasgow.phenotype.dev/people/"
STATUS = {"5": "non-biological", "10": "uncertain", "20": "confident", "30": "DNA-confirmed"}
WORKING_ASSESSMENTS = ROOT / "research" / "relationship_assessments.json"
DOCUMENTARY_PEOPLE = ROOT / 'research/ancestry-connections/documentary-people.json'

REGIONS = [
    {"id": "principal", "label": "Principal pedigrees", "short": "Principal pedigrees", "title": "Principal pedigrees", "sub": "The largest recorded family branches", "color": "#506b58"},
    {"id": "branches", "label": "Documented branches", "short": "Documented branches", "title": "Other documented branches", "sub": "Recorded family fragments with a shared root profile", "color": "#69785f"},
    {"id": "small", "label": "Smaller families", "short": "Smaller families", "title": "Smaller documented families", "sub": "Separate small recorded family fragments", "color": "#7d8175"},
]

LOCATIONS = [
    {"id": "scotland", "label": "Scotland", "color": "#4f7458"},
    {"id": "ireland", "label": "Ireland / Ulster", "color": "#378076"},
    {"id": "america", "label": "United States", "color": "#517da5"},
    {"id": "canada", "label": "Canada", "color": "#687f91"},
    {"id": "oceania", "label": "Australia / New Zealand", "color": "#766c9d"},
    {"id": "england", "label": "England / Wales", "color": "#8b735b"},
    {"id": "other", "label": "Other / unknown", "color": "#85887f"},
]
LOCATION_BY_ID = {item["id"]: item for item in LOCATIONS}


def profile_name(profile: dict) -> str:
    return profile.get("LongName") or profile.get("BirthName") or " ".join(
        str(profile.get(key) or "") for key in ("Prefix", "FirstName", "MiddleName", "LastNameCurrent", "Suffix")
    ).strip() or profile.get("Name") or "Unknown"


def year_of(value: str) -> int | None:
    match = re.search(r"\b(1\d{3}|20\d{2})\b", value or "")
    return int(match.group()) if match else None


def location_for(text: str) -> str:
    text = (text or "").casefold()
    if re.search(r"canada|ontario|quebec|nova scotia|new brunswick|british columbia|newfoundland|\bb\.?c\.?\b", text):
        return "canada"
    if re.search(r"new zealand|australia|queensland|tasmania|new south wales|\bvictoria\b|oromahoe", text):
        return "oceania"
    if re.search(r"united states|\busa\b|\bamerica\b|alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming|district of columbia|indian territory|\bs\.?\s*carolina\b|\bpa\b|\bmd\b|\bfla\b|\btn\b", text):
        return "america"
    if re.search(r"ireland|antrim|londonderry|\bderry\b|tyrone|donegal|belfast|ulster|leitrim|dublin|larne|armagh|laois|kilrea|kilwaughter|townland", text):
        return "ireland"
    if re.search(r"scotland|glasgow|lanark|ayr|lothian|edinburgh|renfrew|fife|roxburgh|peebles|stirling|paisley|inverness|aberdeen|perthshire|argyll|kirkurd|mid calder", text):
        return "scotland"
    if re.search(r"england|wales|london|yorkshire|norfolk|lancashire|\bkent\b|durham|northumberland|merseyside|cheshire|cornwall|devon|somerset|warwickshire|worcestershire", text):
        return "england"
    return "other"


def relation(row: dict, role: str, raw: dict, catalogue_by_id: dict[str, dict], public_ids: set[str]) -> list[dict]:
    status = STATUS.get(str((raw.get("DataStatus") or {}).get(role.title()) or ""), "unmarked")
    result = []
    for item in row.get(role, []) or []:
        profile_id = item.get("id") or ""
        if item.get("withheld"):
            result.append({"id": "", "name": "Private parent", "role": role, "status": status, "withheld": True})
            continue
        if not profile_id and not item.get("name"):
            continue
        result.append({
            "id": profile_id, "name": item.get("name") or profile_id, "role": role, "status": status,
            "inModel": profile_id in public_ids,
        })
    return result


def external_relations(items: list[dict], role: str, catalogue_by_id: dict[str, dict], public_ids: set[str]) -> list[dict]:
    result = []
    for item in items or []:
        profile_id = item.get("id") or ""
        if item.get("withheld"):
            result.append({"id": "", "name": f"Private {role}", "role": role, "withheld": True})
            continue
        result.append({
            "id": profile_id, "name": item.get("name") or profile_id or f"Unnamed {role}", "role": role,
            "inModel": profile_id in public_ids,
            "marriageDate": item.get("marriage_date") or "", "marriageLocation": item.get("marriage_location") or "",
        })
    return result


def selects_working_parent(assessment: dict) -> bool:
    # The workbench may mark an existing attachment as selected. Its grade
    # belongs on the recorded relationship, not on a new hypothesis edge.
    # Later research may establish a former hypothesis without clearing the
    # legacy selection flag; send it through the reviewed-record path instead.
    return (assessment.get('working_selection') is True
            and assessment.get('status') not in {'proved', 'confident', 'strongly_supported'}
            and assessment.get('allow_new_relationship') is not False and (
        assessment.get('attachment_status') != 'attached'
        or bool(assessment.get('working_parent_replacement'))))


def apply_working_hypotheses(people: list[dict], assessments: list[dict], parent_aliases: dict | None = None,
                             *, captured_fathers: dict | None = None) -> int:
    """Overlay explicitly selected tentative father links onto the local model."""
    by_id = {person["id"]: person for person in people}
    approved = {a.get('assertion_id'): a for a in assessments if a.get('publication_status') == 'approved'}
    parent_aliases = parent_aliases or {}
    selected = []
    selected_children = set()
    for assessment in assessments:
        roles = {p.get('relationship') for p in assessment.get('perspectives', {}).values()}
        if 'mother' in roles and 'father' not in roles:
            continue  # Maternal selections are validated separately below.
        if not (selects_working_parent(assessment)
                and assessment.get("publication_status") == "approved"
                and assessment.get("status") in {"uncertain", "possible", "probable"}
                and assessment.get("allow_new_relationship") is True):
            continue
        perspectives = assessment.get("perspectives") or {}
        child = next((pid for pid, view in perspectives.items() if view.get("relationship") == "father"), None)
        father = next((pid for pid, view in perspectives.items() if view.get("relationship") != "father"), None)
        if not child or not father or child == father:
            raise ValueError(f"Working hypothesis {assessment.get('assertion_id', '<unknown>')} must define father and child perspectives")
        if child not in by_id or father not in by_id:
            survivor = parent_aliases.get(child)
            if child not in by_id and survivor in by_id and father in by_id:
                # The official merge removed a duplicate child. Leave the
                # survivor's own assessment and topology untouched.
                by_id[survivor].setdefault('retiredWorkingFatherClaims', []).append(dict(
                    child=child, father=father, status=assessment['status'],
                    assertion_id=assessment['assertion_id']))
                continue
            raise ValueError(f"Working hypothesis {assessment.get('assertion_id', '<unknown>')} has an endpoint outside the public model")
        existing = [row for row in by_id[child]["parents"] if row.get("role") == "father"]
        resolution = assessment.get('parent_alias_resolution') or {}
        prior_alias = resolution.get('original_id')
        aliases = [row for row in existing if row.get('id') not in by_id
                   and (parent_aliases.get(row.get('id')) == father or
                        (not row.get('id') and not row.get('withheld')
                         and row.get('name') == 'Parent outside current One-Tree export'
                         and resolution.get('canonical_id') == father
                         and parent_aliases.get(prior_alias) == father))]
        replacement = assessment.get('working_parent_replacement') or {}
        prior = replacement.get('previous_parent')
        alternative = approved.get(replacement.get('alternative_assertion_id'), {})
        replaces = bool(replacement)
        # A prior local selection may be absent from the saved WikiTree field.
        # Require its retained approved decision before changing that selection.
        local_prior = replacement.get('previous_parent_source') == 'local_working_hypothesis'
        previous_selection = alternative.get('previous_working_selection') or {}
        reviewed_local = (local_prior and prior in by_id
                and previous_selection.get('working_selection') is True
                and previous_selection.get('publication_status') == 'approved'
                and previous_selection.get('assertion_id') == alternative.get('assertion_id')
                and previous_selection.get('child') == child and previous_selection.get('father') == prior
                and previous_selection.get('status') in {'uncertain', 'possible', 'probable'}
                and alternative.get('status') == previous_selection['status']
                and previous_selection.get('basis') and previous_selection.get('source_ids')
                and set(previous_selection['source_ids']) <= set(alternative.get('source_ids') or []))
        captured_prior = (len(existing) == 1 and existing[0].get('id') == prior
                and existing[0].get('status') in {'uncertain', 'unmarked', 'unknown'}
                and not existing[0].get('withheld'))
        compatible_local = (not existing or (len(existing) == 1 and not existing[0].get('withheld')
                and existing[0].get('id') == father
                and existing[0].get('status') in {assessment['status'], 'unmarked', 'unknown'}))
        if replaces and (not (captured_prior or (reviewed_local and compatible_local))
                or (local_prior and not reviewed_local) or prior == father or not prior
                or not assessment.get('source_ids') or not replacement.get('reason')
                or set(alternative.get('people', [])) != {child, prior}
                or alternative.get('lifecycle') != 'alternative'
                or alternative.get('status') not in ({'uncertain', 'possible', 'probable'} if local_prior else {'uncertain'})
                or not alternative.get('source_ids')
                or alternative.get('perspectives', {}).get(child, {}).get('relationship') != 'father'):
            raise ValueError('Working parent replacement requires the captured father or a reviewed local selection, and a retained alternative with its prior grade')
        if existing and not replaces and any(row.get('id') != father and row not in aliases for row in existing):
            capture = (captured_fathers or {}).get(child, {})
            # A later, independently captured tree field is an observation,
            # not proof. Hold the old proposed edge without deleting its claim.
            if (len(existing) == 1 and not existing[0].get('withheld')
                    and capture.get('id') == existing[0].get('id')
                    and capture.get('date', '') > assessment.get('assessment_date', '')
                    and assessment.get('source_ids') and assessment.get('basis')):
                by_id[child]['workingFatherHeld'] = dict(
                    id=father, name=by_id[father]['name'], status=assessment['status'],
                    assertion_id=assessment['assertion_id'], capturedFather=capture['id'],
                    recordedUpdate=capture['date'],
                    reason='The newer WikiTree attachment conflicts with this earlier hypothesis; neither is established by the attachment.')
                continue
            raise ValueError(f"Working hypothesis {assessment.get('assertion_id', '<unknown>')} conflicts with existing father of {child}")
        if not existing or aliases or replaces:
            if child in selected_children:
                raise ValueError(f"Working hypotheses conflict: multiple selected fathers for {child}")
            selected_children.add(child)
            selected.append((child, father, assessment, aliases))
    edges = {person["id"]: next((row["id"] for row in person["parents"] if row.get("role") == "father"), None)
             for person in people}
    for child, father, assessment, aliases in selected:
        edges[child] = father
        seen, node = set(), child
        while node:
            if node in seen:
                raise ValueError(f"Working hypothesis {assessment.get('assertion_id', '<unknown>')} introduces a paternal cycle")
            seen.add(node)
            node = edges.get(node)
    for child, father, assessment, aliases in selected:
        replacement = assessment.get('working_parent_replacement') or {}
        if replacement:
            prior = replacement['previous_parent']
            history = [r.copy() for r in by_id[child]['parents']
                       if r.get('role') == 'father' and r.get('id') == prior]
            if replacement.get('previous_parent_source') == 'local_working_hypothesis':
                previous = approved[replacement['alternative_assertion_id']]['previous_working_selection']
                if not history:
                    history = [dict(id=prior, name=by_id[prior]['name'], role='father',
                                    status=previous['status'], hypothesis=True,
                                    assertion_id=previous['assertion_id'], reason=previous['basis'],
                                    source='local_working_hypothesis')]
                if previous.get('probability'):
                    for row in history:
                        row['probability'] = deepcopy(previous['probability'])
                saved = by_id[child].setdefault('priorWorkingParents', [])
                saved.extend(r for r in history if not any(
                    old.get('id') == r['id'] and old.get('role') == 'father' for old in saved))
            else:
                by_id[child]['priorWorkingParents'] = history
            by_id[child]['parents'] = [r for r in by_id[child]['parents'] if r.get('role') != 'father']
            if prior in by_id:
                previous_children = by_id[prior].get('childrenRecorded', [])
                by_id[prior]['priorWorkingChildren'] = [r.copy() for r in previous_children if r.get('id') == child]
                by_id[prior]['childrenRecorded'] = [r for r in previous_children if r.get('id') != child]
        if assessment.get('model_note'):
            if assessment['model_note'] not in by_id[child].get('note', ''):
                by_id[child]['note'] = (by_id[child].get('note', '') + ' ' + assessment['model_note']).strip()
        if aliases:
            by_id[child]['parentAliasResolutions'] = [dict(original=row.copy(), canonical_id=father,
                original_profile_id=row.get('id') or assessment['parent_alias_resolution']['original_id'],
                source='saved_wikitree_redirect') for row in aliases]
            by_id[child]['parents'] = [row for row in by_id[child]['parents'] if row not in aliases
                                      and not (row.get('role') == 'father' and row.get('id') == father)]
        by_id[child]["parents"].append({
            "id": father, "name": by_id[father]["name"], "role": "father", "status": assessment['status'],
            "inModel": True, "reason": assessment.get("basis") or "", "source": "local_working_hypothesis",
            "assertion_id": assessment.get("assertion_id"), "analysis_links": assessment.get("analysis_links") or [],
            "hypothesis": True,
        })
        children = by_id[father].setdefault('childrenRecorded', [])
        previous = next((row for row in children if row.get('id') == child), {})
        children[:] = [row for row in children if row.get('id') != child]
        children.append({**previous, 'id': child, 'name': by_id[child]['name'], 'role': 'child',
                         'inModel': True, 'status': assessment['status'], 'hypothesis': True,
                         'source': 'local_working_hypothesis', 'assertion_id': assessment.get('assertion_id'),
                         'reason': assessment.get('basis') or ''})
    return len(selected)


def apply_working_mothers(people: list[dict], assessments: list[dict], site_root: Path | None = None,
                          *, captured_mothers: dict | None = None) -> int:
    """Carry independently selected maternal claims beside a working father."""
    by_id = {p['id']: p for p in people}
    approved = {a.get('assertion_id'): a for a in assessments if a.get('publication_status') == 'approved'}
    selected = []
    children = set()

    def published_mothers(child):
        path = site_root / 'people' / f'{child.lower()}.json' if site_root else None
        if not path or not path.is_file():
            return []
        dossier = json.loads(path.read_text(encoding='utf-8'))
        return [r for r in (dossier.get('relationships') or {}).get('parents', [])
                if r.get('relationship') == 'mother' and not r.get('withheld')] if dossier.get('id') == child else []

    for a in assessments:
        pairs = [(child, mother) for child, view in a.get('perspectives', {}).items()
                 if view.get('relationship') == 'mother'
                 for mother in a.get('people', []) if mother != child]
        if not pairs or not selects_working_parent(a) or a.get('publication_status') != 'approved':
            continue
        if (len(pairs) != 1 or a.get('status') not in {'uncertain', 'possible', 'probable'} or not a.get('allow_new_relationship')
                or not a.get('assertion_id') or not a.get('source_ids') or not a.get('basis')):
            raise ValueError('Working mother needs one approved tentative sourced claim')
        child, mother = pairs[0]
        parents = by_id.get(child, {}).get('parents', [])
        existing = [r for r in parents if r.get('role') == 'mother']
        projected = (len(existing) == 1 and existing[0].get('id') == mother
                     and existing[0].get('assertion_id') == a['assertion_id']
                     and existing[0].get('tree_relationship') is False)
        if child not in by_id or child in children:
            raise ValueError(f'Working mother needs unique public family members: {child}, {mother}')
        if mother not in by_id:
            if projected and not existing[0].get('inModel'):
                children.add(child)
                continue
            if any(r.get('id') == mother and r.get('assertion_id') == a['assertion_id']
                   for r in published_mothers(child)):
                # Keep the claim in the dossier without inventing an Atlas node.
                children.add(child)
                continue
            raise ValueError(f'Working mother needs unique public family members: {child}, {mother}')
        replacement = a.get('working_parent_replacement') or {}
        if replacement:
            prior = replacement.get('previous_parent')
            alternative = approved.get(replacement.get('alternative_assertion_id'), {})
            review = replacement.get('previous_parent_review') or {}
            # An inherited certainty flag can be reassessed from its cited
            # records. Require an explicit downgrade and retained provenance;
            # a new hypothesis alone cannot override a confident parent.
            reviewed_tree_flag = (len(existing) == 1
                and existing[0].get('status') == 'confident'
                and not existing[0].get('assertion_id')
                and review.get('previous_status') == 'confident'
                and review.get('reviewed_status') == 'uncertain'
                and str(review.get('saved_flag')) == '20'
                and review.get('reason') and review.get('source_ids')
                and set(review['source_ids']) <= set(alternative.get('source_ids', []))
                and any(h.get('tree_status') == 'confident' and str(h.get('saved_flag')) == '20'
                        for h in alternative.get('assessment_history', [])))
            # A reviewed source-conflict correction excludes an inherited
            # parent whose role the cited source assigns elsewhere. In that
            # case the prior incoming claim is not a retained alternate
            # hypothesis, so no alternative_assertion_id is expected.
            source_conflict = (
                replacement.get('previous_parent_disposition') == 'rejected_source_conflicting_role'
                and replacement.get('previous_parent_working_selection') is False
                and not replacement.get('alternative_assertion_id'))
            if not source_conflict and (
                    len(existing) != 1 or existing[0].get('id') != prior or prior == mother
                    or (existing[0].get('status') not in {'uncertain', 'unmarked', 'unknown'} and not reviewed_tree_flag)
                    or not prior or existing[0].get('withheld') or not replacement.get('reason')
                    or set(alternative.get('people', [])) != {child, prior}
                    or alternative.get('lifecycle') != 'alternative'
                    or alternative.get('status') != 'uncertain' or not alternative.get('source_ids')
                    or alternative.get('perspectives', {}).get(child, {}).get('relationship') != 'mother'):
                raise ValueError(f'Working mother replacement requires the captured mother and a retained uncertain alternative ({a.get("assertion_id")}, child={child}, prior={prior})')
            if source_conflict and (
                    len(existing) != 1 or existing[0].get('id') != prior or prior == mother
                    or not prior or existing[0].get('withheld') or not replacement.get('reason')):
                raise ValueError(f'Working mother source-conflict replacement requires the captured mother ({a.get("assertion_id")}, child={child}, prior={prior})')
        if existing and not replacement and not projected:
            recorded = {r.get('id') for r in existing if not r.get('withheld') and r.get('id')}
            public = published_mothers(child)
            capture = (captured_mothers or {}).get(child, {})
            same_later_attachment = (len(existing) == 1 and recorded == {mother}
                                     and capture.get('id') == mother
                                     and capture.get('date', '') > a.get('assessment_date', ''))
            if (recorded and (same_later_attachment
                              or recorded <= {r.get('id') for r in public if r.get('tree_relationship') is True})
                    and any(r.get('id') == mother and r.get('assertion_id') == a['assertion_id'] for r in public)):
                # A dossier that presents both claims does not authorize
                # replacing the recorded mother in the Atlas.
                children.add(child)
                continue
            raise ValueError(f'Working mother needs an empty maternal field or a reviewed replacement: {child}, {mother}')
        children.add(child)
        selected.append((child, mother, a))
    proposed = {child: mother for child, mother, _ in selected}
    for child, mother, _ in selected:
        pending, seen = [mother], set()
        while pending:
            node = pending.pop()
            if node == child:
                raise ValueError('Working mother introduces an ancestry cycle')
            if node in seen:
                continue
            seen.add(node)
            pending.extend(r.get('id') for r in by_id.get(node, {}).get('parents', [])
                           if r.get('id') and not (node in proposed and r.get('role') == 'mother'))
            if node in proposed:
                pending.append(proposed[node])
    # Validate all choices before changing either side of the family.
    for child, mother, a in selected:
        replacement = a.get('working_parent_replacement') or {}
        if replacement:
            prior = replacement['previous_parent']
            by_id[child].setdefault('priorWorkingParents', []).extend(
                deepcopy(r) for r in by_id[child]['parents'] if r.get('role') == 'mother')
            by_id[child]['parents'] = [r for r in by_id[child]['parents'] if r.get('role') != 'mother']
            if prior in by_id:
                previous = by_id[prior].get('childrenRecorded', [])
                history = by_id[prior].setdefault('priorWorkingChildren', [])
                history.extend(deepcopy(r) for r in previous if r.get('id') == child
                               and not any(h.get('id') == child for h in history))
                by_id[prior]['childrenRecorded'] = [r for r in previous if r.get('id') != child]
        rows = by_id[child]['parents']
        projected = next((r for r in rows if r.get('role') == 'mother' and r.get('id') == mother
                          and r.get('assertion_id') == a['assertion_id']
                          and r.get('tree_relationship') is False), {})
        if projected:
            rows.remove(projected)
        rows.append(dict(projected, id=mother, name=by_id[mother]['name'], role='mother', status=a['status'],
            inModel=True, reason=a['basis'], source='local_working_hypothesis', assertion_id=a['assertion_id'],
            analysis_links=a.get('analysis_links') or [], hypothesis=True))
        rows = by_id[mother].setdefault('childrenRecorded', [])
        previous = next((r for r in rows if r.get('id') == child), {})
        rows[:] = [r for r in rows if r.get('id') != child]
        rows.append(dict(previous, id=child, name=by_id[child]['name'], role='child', inModel=True,
            status=a['status'], hypothesis=True, source='local_working_hypothesis',
            assertion_id=a['assertion_id'], reason=a['basis']))
    return len(selected)


def apply_recorded_family_restorations(people: list[dict], assessments: list[dict]) -> list[str]:
    """Restore explicitly reviewed, already-confident captured family links."""
    by_id = {p['id']: p for p in people}
    changed = set()
    for assessment in assessments:
        restoration = assessment.get('tree_family_restoration')
        if not restoration:
            continue
        child, father = restoration.get('child'), restoration.get('father')
        if (assessment.get('publication_status') != 'approved'
                or assessment.get('status') not in {'proved', 'confident', 'strongly_supported'}
                or restoration.get('previously_confident') is not True
                or not assessment.get('source_ids') or not assessment.get('assertion_id')
                or child not in by_id or father not in by_id
                or assessment.get('perspectives', {}).get(child, {}).get('relationship') != 'father'):
            raise ValueError('Family restoration requires an approved, already-confident father assessment')
        parents = [r for r in by_id[child]['parents'] if r.get('role') == 'father']
        if len(parents) != 1 or parents[0].get('id') != father:
            raise ValueError('Family restoration must match the captured father')
        names = restoration.get('name_corrections') or {}
        if any(ident not in (child, father) or not isinstance(name, str) or not name.strip()
               for ident, name in names.items()):
            raise ValueError('Recorded family name corrections must identify the reviewed child or father')
        for ident, name in names.items():
            by_id[ident].update(name=name, first=name.split()[0])
        parents[0].update(status=assessment['status'], inModel=True,
            source='reviewed_recorded_family', assertion_id=assessment['assertion_id'],
            reason=assessment['basis'])
        children = by_id[father].setdefault('childrenRecorded', [])
        previous = next((r for r in children if r.get('id') == child), {})
        children[:] = [r for r in children if r.get('id') != child]
        children.append({**previous, 'id': child, 'name': by_id[child]['name'], 'role': 'child',
                         'inModel': True, 'status': assessment['status'],
                         'assertion_id': assessment['assertion_id'], 'reason': assessment['basis']})
        changed.update([child, father])
    return sorted(changed)


def reviewed_family_aliases(assessments: list[dict], aliases: dict, public_ids: set[str]) -> dict:
    """Publish only explicitly reviewed, previously saved family redirects."""
    result = {}
    for assessment in assessments:
        restoration = assessment.get('tree_family_restoration') or {}
        for old, current in (restoration.get('profile_aliases') or {}).items():
            if (assessment.get('publication_status') != 'approved'
                    or assessment.get('status') not in {'proved', 'confident', 'strongly_supported'}
                    or restoration.get('previously_confident') is not True
                    or not assessment.get('source_ids') or not assessment.get('assertion_id')
                    or old == current or aliases.get(old) != current or current not in public_ids):
                raise ValueError('Reviewed family alias must match an approved recorded family and saved public redirect')
            if old in result and result[old] != current:
                raise ValueError('Conflicting reviewed family aliases')
            result[old] = current
    if set(result) & set(result.values()):
        raise ValueError('Reviewed family aliases must resolve directly to canonical profiles')
    return result


def apply_reviewed_parent_replacements(people: list[dict], assessments: list[dict]) -> list[str]:
    """Apply sourced role corrections, retaining the previous parent display."""
    by_id = {p['id']: p for p in people}
    approved = {a.get('assertion_id'): a for a in assessments if a.get('publication_status') == 'approved'}
    proposals = []
    for assessment in approved.values():
        replacement = assessment.get('tree_parent_replacement')
        if not replacement:
            continue
        # Pending working replacements also carry tree-update metadata for the
        # catalogue. They belong to the tentative-parent validators below,
        # not this path for proved corrections of a previously mistaken role.
        if (assessment.get('status') in {'uncertain', 'possible', 'probable'}
                and selects_working_parent(assessment)
                and assessment.get('working_parent_replacement')):
            continue
        role = replacement.get('role', 'father')
        parent_key = 'mother' if role == 'mother' else 'father'
        child, parent, previous = (replacement.get(k) for k in ('child', parent_key, 'previous_parent'))
        correction = approved.get(replacement.get('role_correction_assertion'), {})
        correction_view = correction.get('role_correction', {}).get(child, {})
        if (role not in {'father', 'mother'} or child not in by_id or parent not in by_id or previous == parent
                or assessment.get('status') not in {'proved', 'strongly_supported', 'confident'}
                or not assessment.get('source_ids')
                or assessment.get('perspectives', {}).get(child, {}).get('relationship') != role
                or correction_view.get('from') != [role]
                or correction_view.get('to') != ('sibling' if role == 'father' else 'stepmother')
                or set(correction.get('people', [])) != {child, previous} or not correction.get('source_ids')):
            raise ValueError('Parent replacement requires an approved father and sourced sibling-role correction'
                             if role == 'father' else 'Parent replacement requires an approved mother and sourced stepmother-role correction')
        old = [r for r in by_id[child]['parents'] if r.get('role') == role]
        already_applied = len(old) == 1 and old[0].get('id') == parent
        if (not already_applied and (len(old) != 1 or old[0].get('id') != previous)):
            raise ValueError(f'Parent replacement conflicts with another attached {role}: {child}')
        if not assessment.get('source_ids') or not correction.get('source_ids'):
            raise ValueError('Parent replacement requires precise shared source IDs')
        proposals.append((child, parent, role, assessment, old, already_applied))
    keys = [(c, r) for c, _, r, _, _, _ in proposals]
    if len(keys) != len(set(keys)):
        raise ValueError('Multiple parent replacements for the same child and role')
    edges = {(p['id'], r): next((x['id'] for x in p['parents'] if x.get('role') == r), None)
             for p in people for r in ('father', 'mother')}
    edges.update({(child, role): parent for child, parent, role, _, _, _ in proposals})
    for child, _, _, _, _, _ in proposals:
        visiting, done = set(), set()
        def visit(node):
            if not node or node in done:
                return
            if node in visiting:
                raise ValueError('Parent replacement introduces a cycle: ' + child)
            visiting.add(node)
            for edge_role in ('father', 'mother'):
                visit(edges.get((node, edge_role)))
            visiting.remove(node); done.add(node)
        visit(child)
    changed = set()
    for child, parent, role, assessment, old, already_applied in proposals:
        person = by_id[child]
        if not already_applied:
            person.setdefault('priorParentRoles', []).extend(deepcopy(old))
        person['parents'] = [r for r in person['parents'] if r.get('role') != role] + [dict(
            id=parent, name=by_id[parent]['name'], role=role, status=assessment['status'], inModel=True,
            source='approved_research_parent_replacement', assertion_id=assessment['assertion_id'],
            reason=assessment['basis'], analysis_links=assessment.get('analysis_links', []))]
        reason = assessment['tree_parent_replacement']['reason']
        if reason not in person.get('note', ''):
            person['note'] = (person.get('note', '') + ' ' + reason).strip()
        previous = assessment['tree_parent_replacement']['previous_parent']
        if previous in by_id and not already_applied:
            old_children = by_id[previous].get('childrenRecorded', [])
            by_id[previous]['priorChildRoles'] = [r for r in old_children if r.get('id') == child]
            by_id[previous]['childrenRecorded'] = [r for r in old_children if r.get('id') != child]
            changed.add(previous)
        current_children = [r for r in by_id[parent].get('childrenRecorded', []) if r.get('id') != child]
        current_children.append(dict(id=child, name=person['name'], role='child', inModel=True,
            status=assessment['status'], reason=assessment['basis'], assertion_id=assessment['assertion_id']))
        by_id[parent]['childrenRecorded'] = current_children
        changed.update([child, parent])
    return sorted(changed)


def approved_record_parent_nodes(nodes, cohort, site_root, assessments):
    """Extend display scope both ways along assessed public historical parent links.

    The surname coverage graph remains unchanged; a named mother or grandparent
    or child need not acquire a Glasgow surname to appear in the selected family.
    """
    index_path = site_root / 'data/people-index.json'
    if not index_path.is_file():
        return set()
    index = {r.get('id'): r for r in json.loads(index_path.read_text())}
    scope, added = set(cohort), set()
    pending = True
    while pending:
        pending = False
        for assessment in assessments or []:
            if (assessment.get('publication_status') != 'approved'
                    or not assessment.get('source_ids')
                    or not (assessment.get('probability') or {}).get('value')
                    or assessment.get('status') not in {'proved', 'confident', 'strongly_supported', 'probable', 'possible', 'uncertain'}
                    or assessment.get('display') in {'alternative', 'historical', 'superseded'}
                    or assessment.get('lifecycle') not in (None, 'current')):
                continue
            for child, view in assessment.get('perspectives', {}).items():
                if view.get('relationship') not in {'father', 'mother'}:
                    continue
                others = [p for p in assessment.get('people', []) if p != child]
                if len(others) != 1:
                    continue
                parent = others[0]
                if child in scope:
                    target = parent
                elif parent in scope:
                    target = child
                else:
                    continue
                if target in scope or not re.fullmatch(r'record-[a-z0-9]+(?:-[a-z0-9]+)*', target):
                    continue
                row = index.get(target, {})
                relative = '/people/' + target + '.json'
                if row.get('json_url') != relative or row.get('html_url') != '/people/' + target + '.html':
                    continue
                path = site_root / relative.lstrip('/')
                if not path.is_file() or path.is_symlink():
                    continue
                dossier = json.loads(path.read_text())
                historical = dossier.get('historical_basis') or {}
                year = historical.get('latest_birth_year')
                if (dossier.get('id') != target or not dossier.get('pending_profile_creation')
                        or type(year) is not int or year >= date.today().year - 120
                        or not re.match(r'https?://[^/]+', historical.get('source_url') or '')
                        or any(item.get(flag) for item in (row, dossier)
                               for flag in ('private', 'withheld', 'living', 'likely_living'))):
                    continue
                # A shared assessment is insufficient if the published child
                # account has since withdrawn or replaced this selection.
                child_path = site_root / 'people' / (child.lower() + '.json')
                if not child_path.is_file():
                    continue
                child_dossier = json.loads(child_path.read_text())
                selected = [r for r in (child_dossier.get('relationships') or {}).get('parents', [])
                            if r.get('id') == parent and r.get('assertion_id') == assessment.get('assertion_id')
                            and r.get('relationship') == view['relationship'] and not r.get('withheld')
                            and r.get('publication_status') == 'approved'
                            and r.get('lifecycle') in (None, 'current')
                            and r.get('display') not in {'alternative', 'historical', 'superseded'}]
                if len(selected) != 1:
                    continue
                birth = (dossier.get('vitals') or {}).get('birth') or {}
                death = (dossier.get('vitals') or {}).get('death') or {}
                nodes.setdefault(target, dict(id=target, name=dossier.get('name') or target,
                    url=row['html_url'], gender=(dossier.get('identity') or {}).get('gender') or '',
                    birth_year=None, death_year=None, birth_status=birth.get('status'),
                    year=year, year_basis='historical upper bound', year_status='bounded',
                    first_record_year=None, birth_surnames=row.get('birth_surnames') or []))
                scope.add(target); added.add(target); pending = True
    return added


def reviewed_catalogue_fathers(by_id, nodes, site_root, assessments, cutoff):
    """Include assessed fathers of existing historical relatives outside the surname graph."""
    candidates = {}
    for assessment in assessments or []:
        if (assessment.get('publication_status') != 'approved'
                or assessment.get('status') not in {'proved', 'confident', 'strongly_supported'}
                or not assessment.get('source_ids') or not assessment.get('assertion_id')
                or not (assessment.get('probability') or {}).get('value')
                or assessment.get('display') != 'current' or assessment.get('lifecycle') != 'current'):
            continue
        for child, view in assessment.get('perspectives', {}).items():
            if (child in nodes or child not in by_id or view.get('relationship') != 'father'
                    or not re.fullmatch(r'[A-Za-z0-9_]+-\d+', child)):
                continue
            candidates.setdefault(child, {})[assessment['assertion_id']] = assessment
    if not candidates:
        return {}
    path = site_root / 'data/people-index.json'
    if not path.is_file():
        return {}
    result = {}
    for row in json.loads(path.read_text()):
        child = row.get('id')
        if child not in candidates:
            continue
        person = by_id[child]
        year = person.get('born') or year_of(person.get('birthDisplay'))
        route = '/people/' + child.lower()
        file = site_root / (route[1:] + '.json')
        if (not year or year > cutoff or year >= date.today().year - 120
                or row.get('json_url') != route + '.json' or row.get('html_url') != route + '.html'
                or not file.is_file() or file.is_symlink()):
            continue
        dossier = json.loads(file.read_text())
        if (dossier.get('id') != child or any(item.get(flag) for item in (row, dossier, person)
                for flag in ('withheld', 'private', 'living', 'likely_living'))):
            continue
        fathers = [r for r in (dossier.get('relationships') or {}).get('parents', [])
                   if r.get('relationship') == 'father' and r.get('current') is not False
                   and r.get('display') not in {'alternative', 'historical', 'superseded'}
                   and r.get('lifecycle') in (None, 'current')]
        if len(fathers) != 1 or fathers[0].get('withheld'):
            continue
        father = fathers[0]
        claim = candidates[child].get(father.get('assertion_id'))
        if (not claim or father.get('publication_status') != 'approved'
                or father.get('status') != claim['status'] or not father.get('id')
                or set(claim.get('people', [])) != {child, father['id']} or father['id'] == child):
            continue
        # A grade can refine an existing attachment. Only an explicit selection
        # may fill an empty field, and this path must never replace a father.
        prior = [r for r in person.get('parents', []) if r.get('role') == 'father']
        if prior:
            if len(prior) != 1 or prior[0].get('id') != father['id'] or prior[0].get('withheld'):
                continue
        elif (claim.get('working_selection') is not True or claim.get('allow_new_relationship') is not True
              or father['id'] not in by_id):
            continue
        result[child] = {'url': row['html_url']}
    return result


def apply_public_families(people: list[dict], site_root: Path, cutoff: int = 1850,
                          assessments: list[dict] | None = None, *, add_only: bool = False) -> dict:
    """Reconcile historical fathers and explicitly reviewed maternal claims.

    The aggregate catalogue can predate targeted dossier publications. Neither a
    raw export nor an old atlas attachment supersedes those published decisions.
    """
    from tools.branch_connectivity import EXCLUDED, load_public_nodes, summarize
    from urllib.parse import urlsplit

    strategy = json.loads((ROOT / 'research/ancestry-connections/strategy.json').read_text())
    nodes, edges, quality = load_public_nodes(site_root, set(strategy['variants']))
    cohort = summarize(nodes, edges, cutoff)['cohort_ids']
    # The cutoff bounds routine imports, not explicitly reviewed relationships.
    # Later children can identify an earlier family; keep those sourced public
    # accounts and their assessed parents visible without inventing early births.
    reviewed = set()
    for assessment in assessments or []:
        if (assessment.get('publication_status') != 'approved'
                or selects_working_parent(assessment) or not assessment.get('source_ids')
                or assessment.get('status') not in {'proved', 'confident', 'strongly_supported', 'probable', 'possible', 'uncertain'}
                or not (assessment.get('probability') or {}).get('value')
                or assessment.get('display') in {'alternative', 'historical', 'superseded'}
                or assessment.get('lifecycle') in {'alternative', 'historical', 'superseded'}):
            continue
        reviewed.update(ident for ident, view in assessment.get('perspectives', {}).items()
                        if view.get('relationship') == 'father' and ident in nodes)
    cohort = set(cohort) | reviewed
    cohort |= approved_record_parent_nodes(nodes, cohort, site_root, assessments)
    by_id = {p['id']: p for p in people}
    if not add_only:
        relatives = reviewed_catalogue_fathers(by_id, nodes, site_root, assessments, cutoff)
        nodes.update(relatives)
        cohort.update(relatives)
    cohort = sorted(cohort)
    changed, related, added, held = set(), set(), set(), set()
    ambiguous = set(quality['multiple_fathers'])
    record_scopes = {a['assertion_id']: a['record_scope'] for a in assessments or []
                     if a.get('publication_status') == 'approved'
                     and not selects_working_parent(a) and a.get('record_scope')}

    def parent_row(row):
        if row.get('withheld'):
            return dict(id='', name='Private ' + row['relationship'], role=row['relationship'],
                        status='unmarked', withheld=True, inModel=False)
        # A tree link's general assessment may be unknown while its saved
        # WikiTree certainty flag is explicit. Preserve both independently.
        status = row.get('status') or 'unknown'
        if status == 'unknown':
            status = row.get('tree_status') or status
        result = {**row, 'role': row['relationship'], 'status': status,
                  'dossierStatus': row.get('status') or 'unknown',
                  'inModel': row.get('id') in by_id}
        scope = record_scopes.get(row.get('assertion_id'))
        if scope:
            result.update(recordScope=scope, statusLabel=row.get('status_label') or scope)
        return result

    def reciprocal_scope(row):
        if not row.get('recordScope'):
            return {}
        return dict(recordScope=row['recordScope'],
                    statusLabel=re.sub(r'\b(?:father|mother)\b', 'child', row['statusLabel']))

    dossiers = {}
    for ident in cohort:
        relative = urlsplit(nodes[ident]['url']).path
        if not re.fullmatch(r'/people/[A-Za-z0-9_-]+\.html', relative):
            continue  # Named documentary connectors have their own source.
        dossier = json.loads((site_root / relative.lstrip('/')).with_suffix('.json').read_text())
        if dossier.get('id') != ident:
            raise ValueError('Public family dossier identity mismatch: ' + ident)
        dossiers[ident] = dossier
        if ident in by_id:
            if dossier.get('pending_profile_creation'):
                by_id[ident].update(recordUrl=nodes[ident]['url'], catalogueUrl=nodes[ident]['url'], wikitreeUrl='')
            continue
        vitals = dossier.get('vitals') or {}
        birth, death = vitals.get('birth') or {}, vitals.get('death') or {}
        birthplace, deathplace = birth.get('place') or '', death.get('place') or ''
        region = location_for(birthplace) if location_for(birthplace) != 'other' else location_for(deathplace)
        loc = LOCATION_BY_ID[region]
        person = dict(id=ident, name=nodes[ident]['name'], kind='person',
                      born=nodes[ident]['birth_year'], died=nodes[ident]['death_year'],
                      birthDisplay=birth.get('date') or '', deathDisplay=death.get('date') or '',
                      birthplace=birthplace, deathplace=deathplace, sex=nodes[ident]['gender'],
                      parents=[], partners=[], childrenRecorded=[], note='',
                      first=nodes[ident]['name'].split()[0], surname=(nodes[ident].get('birth_surnames') or [ident.rsplit('-', 1)[0]])[0],
                      currentSurname='', bornApprox=birth.get('status') not in ('certain', 'confident'),
                      year=nodes[ident]['year'] or cutoff, catalogueId=Path(relative).stem,
                      locationRegion=region, locationLabel=loc['label'], locationColor=loc['color'],
                      birthLocationRegion=location_for(birthplace), deathLocationRegion=location_for(deathplace),
                      cluster='', researchUrl=nodes[ident]['url'])
        if dossier.get('pending_profile_creation'):
            person.update(recordUrl=nodes[ident]['url'], catalogueUrl=nodes[ident]['url'], wikitreeUrl='')
        people.append(person); by_id[ident] = person; added.add(ident)

    for ident in added:
        relationships = dossiers[ident].get('relationships') or {}
        if add_only:
            # A later pass no longer sees these people as newly added. Carry
            # their published mothers now, while leaving existing nodes alone.
            by_id[ident]['parents'] = [parent_row(r) for r in relationships.get('parents', [])
                                      if r.get('relationship') == 'mother' and not r.get('withheld')]
        for key, role in [('partners', 'spouse'), ('childrenRecorded', 'child')]:
            rows = relationships.get('spouses' if role == 'spouse' else 'children') or []
            by_id[ident][key] = [{**r, 'role': role, 'inModel': r.get('id') in by_id}
                                for r in rows if not r.get('withheld')]

    if add_only:
        # Make historical dossier endpoints available before validating selected
        # links. Existing parents must remain intact for conflict checks.
        return dict(publicFamilyNewIds=sorted(added))

    for ident, dossier in dossiers.items():
        person = by_id[ident]
        current = [r for r in (dossier.get('relationships') or {}).get('parents', [])
                   if r.get('relationship') == 'father' and r.get('current') is not False
                   and r.get('lifecycle') in (None, 'current')
                   and r.get('display') not in ('historical', 'superseded')
                   and r.get('publication_status') not in ('withheld', 'blocked', 'rejected')
                   and r.get('status') not in EXCLUDED]
        if ident in ambiguous:
            if any(r.get('hypothesis') for r in person.get('parents', [])):
                raise ValueError('Selected working father is held in public research: ' + ident)
            person['publicFatherAlternatives'] = current
            current = []
            held.add(ident)
        before = [r for r in person.get('parents', []) if r.get('role') == 'father']
        after = [parent_row(r) for r in current]
        # Retain selected-hypothesis provenance and prior-parent history when
        # the current dossier still selects the same parent and uncertainty.
        if len(before) == len(after) == 1 and before[0].get('hypothesis'):
            if (before[0].get('id') != after[0].get('id')
                    or after[0]['status'] not in {'uncertain', 'possible', 'probable'}
                    or before[0].get('status') != after[0]['status']):
                raise ValueError('Working father disagrees with public dossier: ' + ident)
            continue
        signature = lambda rows: [(r.get('id') or '', r.get('status'),
                                  r.get('recordScope'), r.get('statusLabel')) for r in rows]
        if signature(before) == signature(after) and ident not in added:
            continue
        changed.add(ident)
        person['priorPublishedFathers'] = before
        person['parents'] = [r for r in person.get('parents', []) if r.get('role') != 'father'] + after
        if ident in added:
            person['parents'] += [parent_row(r) for r in (dossier.get('relationships') or {}).get('parents', [])
                                  if r.get('relationship') == 'mother' and not r.get('withheld')]
        for row in before + after:
            parent = by_id.get(row.get('id'))
            if parent is not None:
                related.add(parent['id'])
                parent['childrenRecorded'] = [r for r in parent.get('childrenRecorded', []) if r.get('id') != ident]
        for row in after:
            parent = by_id.get(row.get('id'))
            if parent is not None:
                parent['childrenRecorded'].append(dict(id=ident, name=person['name'], role='child',
                    status=row['status'], inModel=True, source='current_public_dossier',
                    **reciprocal_scope(row)))
        person['publicFamilySource'] = nodes[ident]['url']
    approved = {a['assertion_id']: a for a in assessments or []
                if a.get('publication_status') == 'approved' and not selects_working_parent(a)}
    maternal_scope, maternal_changed = {}, []
    for ident, dossier in dossiers.items():
        person = by_id[ident]
        current = [r for r in (dossier.get('relationships') or {}).get('parents', [])
                   if r.get('relationship') == 'mother' and not r.get('withheld')
                   and r.get('current') is not False and r.get('lifecycle') in (None, 'current')
                   and r.get('display') not in ('historical', 'superseded')
                   and r.get('publication_status') not in ('withheld', 'blocked', 'rejected')
                   and r.get('status') not in EXCLUDED | {'unknown', 'unassessed', 'unmarked', None}]
        before = [r for r in person.get('parents', []) if r.get('role') == 'mother']
        if len(current) != 1 or len(before) > 1 or (before and before[0].get('hypothesis')):
            continue
        row = current[0]
        assessment = approved.get(row.get('assertion_id'))
        missing_identity = (len(before) == 1 and not before[0].get('id')
                            and repairable_parent(before[0], row.get('id'), []))
        new_attachment = not before or missing_identity
        if (not assessment or (before and not missing_identity and row.get('id') != before[0].get('id'))
                or ident not in assessment.get('people', [])
                or row.get('id') not in assessment.get('people', [])
                or assessment.get('perspectives', {}).get(ident, {}).get('relationship') != 'mother'):
            continue  # A reviewed addition cannot replace a different mother.
        if new_attachment and not (assessment.get('allow_new_relationship') is True
                                   and assessment.get('source_ids') and assessment.get('basis')):
            continue
        if new_attachment:
            pending, seen = [row['id']], set()
            while pending:
                ancestor = pending.pop()
                if ancestor == ident:
                    raise ValueError('Reviewed mother introduces an ancestry cycle: ' + ident)
                if ancestor in seen:
                    continue
                seen.add(ancestor)
                pending.extend(r['id'] for r in by_id.get(ancestor, {}).get('parents', [])
                               if r.get('id') and not r.get('withheld'))
        maternal_scope[ident] = [row['id']]
        after = parent_row(row)
        if new_attachment or before[0].get('status') != after['status']:
            maternal_changed.append(ident)
        if not before:
            person.setdefault('parents', []).append(after)
        else:
            person['parents'] = [after if r is before[0] else r for r in person['parents']]
        parent = by_id.get(row['id'])
        if parent is not None:
            related.add(parent['id'])
            children = parent.setdefault('childrenRecorded', [])
            children[:] = [r for r in children if r.get('id') != ident]
            children.append(dict(id=ident, name=person['name'], role='child', status=after['status'],
                                 inModel=True, source='current_public_dossier', **reciprocal_scope(after)))
    for person in people:
        for row in person.get('parents', []):
            row['inModel'] = bool(row.get('id') in by_id and not row.get('withheld'))
        if person['id'] not in dossiers:
            continue
        for row in person.get('parents', []):
            parent = by_id.get(row.get('id'))
            if row.get('role') != 'father' or parent is None:
                continue
            related.add(parent['id'])
            children = parent.setdefault('childrenRecorded', [])
            matches = [r for r in children if r.get('id') == person['id']]
            if not matches:
                children.append(dict(id=person['id'], name=person['name'], role='child',
                    status=row['status'], inModel=True, source='current_public_dossier',
                    **reciprocal_scope(row)))
    return dict(publicFamilySyncIds=sorted(changed), publicFamilyRelatedIds=sorted(related),
                publicMotherGradeScope=maternal_scope, publicMotherGradeSyncIds=sorted(maternal_changed),
                publicFamilyNewIds=sorted(added), publicFatherHoldIds=sorted(held),
                publicFamilyScopeIds=sorted(dossiers), publicFamilyCutoff=cutoff,
                publicFamilyChecked=len(dossiers))


def apply_public_siblings(people: list[dict], assessments: list[dict]) -> dict:
    """Carry reviewed collateral links without fabricating a shared parent.

    Raw sibling snapshots may inherit an unreviewed father. Only an approved,
    sourced, reciprocal sibling assessment supplies this independent display.
    Paternal connectivity continues to count parent rows alone.
    """
    from tools.relationship_probability import probability_for_relationship
    by_id = {p['id']: p for p in people}
    scope = set()
    for person in people:
        person.pop('siblings', None)
    for assessment in assessments:
        pair = assessment.get('people', [])
        if (assessment.get('publication_status') != 'approved' or len(pair) != 2
                or not assessment.get('source_ids') or not assessment.get('assertion_id')
                or not assessment.get('basis')
                or assessment.get('display') in {'alternative', 'historical', 'superseded'}
                or assessment.get('lifecycle') in {'alternative', 'historical', 'superseded'}
                or (assessment.get('status') not in {'proved', 'confident', 'strongly_supported', 'probable'}
                    and not assessment.get('working_selection'))
                or not all(ident in by_id for ident in pair)
                or not all(assessment.get('perspectives', {}).get(ident, {}).get('relationship') == 'sibling'
                           for ident in pair)):
            continue
        for subject, relative in (pair, pair[::-1]):
            row = dict(id=relative, name=by_id[relative]['name'], role='sibling', inModel=True,
                       status=assessment['status'], assertion_id=assessment['assertion_id'],
                       reason=assessment['basis'], source_ids=assessment['source_ids'],
                       probability=probability_for_relationship(assessment, subject, relative, 'sibling'),
                       analysis_links=assessment.get('analysis_links', []))
            row['statusLabel'] = row['probability']['label']
            by_id[subject].setdefault('siblings', []).append(row)
            scope.add(subject)
    return {'publicSiblingScopeIds': sorted(scope)}


def apply_public_spouses(people: list[dict], assessments: list[dict]) -> dict:
    """Publish explicit couple proposals without deriving parents or a wedding date."""
    from tools.relationship_probability import probability_for_relationship
    by_id = {p['id']: p for p in people}
    scope = set()
    for assessment in assessments:
        pair = assessment.get('people', [])
        if (assessment.get('publication_status') != 'approved'
                or not assessment.get('allow_new_relationship') or len(pair) != 2
                or not assessment.get('source_ids') or not assessment.get('assertion_id')
                or not assessment.get('basis')
                or assessment.get('display') in {'alternative', 'historical', 'superseded'}
                or assessment.get('lifecycle') in {'alternative', 'historical', 'superseded'}
                or assessment.get('status') not in {'proved', 'confident', 'strongly_supported', 'probable', 'possible', 'uncertain'}
                or not all(ident in by_id for ident in pair)
                or not all(assessment.get('perspectives', {}).get(ident, {}).get('relationship') == 'spouse'
                           for ident in pair)):
            continue
        for subject, relative in (pair, pair[::-1]):
            partners = by_id[subject].setdefault('partners', [])
            previous = next((r for r in partners if r.get('id') == relative), {})
            partners[:] = [r for r in partners if r.get('id') != relative]
            partners.append(dict(previous, id=relative, name=by_id[relative]['name'], role='spouse',
                inModel=True, source='reviewed_public_spouse', status=assessment['status'], assertion_id=assessment['assertion_id'],
                reason=assessment['basis'], source_ids=assessment['source_ids'],
                recordScope=assessment.get('record_scope', ''),
                probability=probability_for_relationship(assessment, subject, relative, 'spouse'),
                statusLabel=assessment.get('perspectives', {}).get(subject, {}).get('status_label', ''),
                analysis_links=assessment.get('analysis_links', [])))
            scope.add(subject)
    return {'publicSpouseScopeIds': sorted(scope)}


def apply_captured_parent_aliases(people: list[dict], site_root: Path, redirects: dict) -> dict:
    """Recover existing raw parent fields only when saved redirects prove identity.

    This has no historical cutoff: merging a profile changes its identity, not
    the assessment of its relationship. No role or research hypothesis is added.
    """
    aliases = {}
    for old in redirects:
        target, seen = old, set()
        while target in redirects and target not in seen:
            seen.add(target)
            target = redirects[target]
        if target not in seen and target != old:
            aliases.setdefault(target, []).append(old)
    by_id = {p['id']: p for p in people}
    dossiers = {}

    def dossier(ident):
        if ident not in dossiers:
            path = site_root / 'people' / (ident.lower() + '.json')
            data = json.loads(path.read_text()) if path.is_file() else {}
            dossiers[ident] = data if data.get('id') == ident else {}
        return dossiers[ident]

    repairs = []
    for person in people:
        for role in ('father', 'mother'):
            before = [r for r in person.get('parents', []) if r.get('role') == role]
            if len(before) != 1 or not any(repairable_parent(before[0], target, old)
                                          for target, old in aliases.items()):
                continue
            current = [r for r in (dossier(person['id']).get('relationships') or {}).get('parents', [])
                       if r.get('relationship') == role and current_parent(r)]
            if len(current) != 1:
                continue
            row = current[0]
            target = row.get('id')
            old = aliases.get(target, [])
            if (not old or target not in by_id or not dossier(target)
                    or row.get('relationship_source') != 'wikitree_parent_field'
                    or row.get('tree_relationship') is not True
                    or not repairable_parent(row, target, old)
                    or not repairable_parent(before[0], target, old)):
                continue
            repairs.append(dict(child=person['id'], parent=target, role=role,
                                name=row.get('name') or by_id[target]['name'], aliases=sorted(old),
                                relationship_source='wikitree_parent_field', tree_relationship=True))
    apply_parent_identity_repairs(by_id, repairs)
    return {'capturedParentIdentityRepairs': repairs}


def generate_model(catalogue_path: Path, prior: dict) -> dict:
    payload = json.loads(catalogue_path.read_text(encoding="utf-8"))
    rows = payload["people"]
    profiles, exports = merged_map_profiles()

    # Prefer each profile's own dossier over a combined comparison entry.
    catalogue_by_id: dict[str, dict] = {}
    for row in sorted(rows, key=lambda item: (len(item.get("profile_ids", [])) != 1, item.get("catalogue_id", ""))):
        for profile_id in row.get("profile_ids", []):
            catalogue_by_id.setdefault(profile_id, row)
    public_ids = set(catalogue_by_id)

    people = []
    for profile_id in sorted(public_ids, key=str.casefold):
        row = catalogue_by_id[profile_id]
        # The public catalogue includes historical profiles added since the
        # map exports. Use its already filtered fields for those profiles.
        raw = profiles.get(profile_id)
        if raw is None:
            raw = {
                "Name": profile_id, "LongName": row.get("name"),
                "BirthDate": str(row.get("birth_year") or ""),
                "DeathDate": str(row.get("death_year") or ""),
                "FirstName": (row.get("first_names") or [""])[0],
                "LastNameAtBirth": (row.get("last_names_at_birth") or [""])[0],
                "LastNameCurrent": (row.get("last_names_current") or [""])[0],
            }
        fathers = relation(row, "father", raw, catalogue_by_id, public_ids)
        mothers = relation(row, "mother", raw, catalogue_by_id, public_ids)
        birth_date, death_date = raw.get("BirthDate") or "", raw.get("DeathDate") or ""
        birth_status = str((raw.get("DataStatus") or {}).get("BirthDate") or "")
        birthplace = raw.get("CorrectedBirthLocation") or raw.get("BirthLocation") or row.get("birth_location") or ""
        deathplace = raw.get("CorrectedDeathLocation") or raw.get("DeathLocation") or row.get("death_location") or ""
        birth_location_id, death_location_id = location_for(birthplace), location_for(deathplace)
        location_id = birth_location_id if birth_location_id != "other" else death_location_id
        if location_id == "other":
            location_id = location_for(row.get("cluster") or "")
        location = LOCATION_BY_ID[location_id]
        people.append({
            "id": profile_id, "publicCatalogueProfile": True,
            "name": profile_name(raw), "born": year_of(birth_date), "died": year_of(death_date),
            "birthDisplay": row.get("birth") or "", "deathDisplay": row.get("death") or "",
            "birthplace": birthplace, "deathplace": deathplace,
            "sex": raw.get("Gender") or row.get("gender") or "", "parents": fathers + mothers,
            "partners": external_relations(row.get("spouses", []), "spouse", catalogue_by_id, public_ids),
            "childrenRecorded": external_relations(row.get("children", []), "child", catalogue_by_id, public_ids),
            "note": "; ".join(row.get("relationship_warnings", [])), "kind": "person",
            "first": raw.get("FirstName") or raw.get("RealName") or "", "surname": raw.get("LastNameAtBirth") or "",
            "currentSurname": raw.get("LastNameCurrent") or "",
            "bornApprox": birth_status not in ("", "certain") or bool(birth_date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", birth_date)),
            "year": year_of(birth_date) or year_of(death_date) or 1850,
            "catalogueId": row["catalogue_id"], "locationRegion": location_id,
            "locationLabel": location["label"], "locationColor": location["color"],
            "birthLocationRegion": birth_location_id, "deathLocationRegion": death_location_id,
            "cluster": row.get("cluster") or "",
        })

    documentary = load_people(DOCUMENTARY_PEOPLE)
    chronology = load_chronology(DOCUMENTARY_PEOPLE)
    for revision in chronology:
        for person in people:
            if person['id'] == revision['id']:
                display = revision.get('tree_display') or {}
                person.update({k: display[k] for k in CHRONOLOGY_DISPLAY_FIELDS if k in display})
                person['note'] = (person.get('note', '') + ' ' + revision['reason']).strip()
    for person in documentary:
        if person['id'] in public_ids:
            raise ValueError(f'Duplicate documentary ancestor: {person["id"]}')
        place = LOCATION_BY_ID[person.get('location_region', 'scotland')]
        people.append(dict(id=person['id'], name=person['name'], kind='person',
                           born=None, died=None, birthDisplay='', deathDisplay='',
                           birthplace='', deathplace='', sex=person.get('gender', ''),
                           parents=[], partners=[], childrenRecorded=[],
                           note=person['summary'], first=person['name'].split()[0],
                           birthSurname=person.get('birth_surname', 'Glasgow'),
                           currentSurname=person.get('current_surname', 'Glasgow'), bornApprox=False,
                           year=person['first_record_year'], catalogueId=person['id'],
                           locationRegion=place['id'], locationLabel=place['label'], locationColor=place['color'],
                           birthLocationRegion='other', deathLocationRegion='other',
                           cluster=person.get('record_place', ''), documentary=True,
                           recordUrl=person['url'], catalogueUrl=person['url'], wikitreeUrl=person.get('wikitree_url', ''),
                           recordPeriod=person['record_period'], recordPlace=person.get('record_place', ''), sourceIds=person['source_ids'],
                           identitySelection=person.get('identity_selection'), recordGroups=person.get('record_groups', [])))
    try:
        assessments = json.loads(WORKING_ASSESSMENTS.read_text(encoding="utf-8"))
    except FileNotFoundError:
        assessments = []
    aliases_path = ROOT / 'data/wikitree/live-profile-overrides.json'
    captures = json.loads(aliases_path.read_text()) if aliases_path.exists() else {}
    parent_aliases = captures.get('redirects', {})
    captured_parents = {'father': {}, 'mother': {}}
    for role, observed in captured_parents.items():
        for child, row in captures.get('profiles', {}).items():
            parent = next((r.get('id') for r in catalogue_by_id.get(child, {}).get(role, [])
                           if r.get('id') in public_ids and not r.get('withheld')), None)
            stamp = str(row.get('Touched') or '')[:8]
            raw_id = profiles.get(parent, {}).get('Id')
            field = row.get(role.title())
            if (row.get('Name') == child and field and raw_id
                    and str(field) == str(raw_id) and re.fullmatch(r'\d{8}', stamp)):
                observed[child] = dict(id=parent, date=f'{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}')
    seeded_public = apply_public_families(people, ROOT / 'www', assessments=assessments, add_only=True)
    restored_family_ids = apply_recorded_family_restorations(people, assessments)
    family_aliases = reviewed_family_aliases(assessments, parent_aliases, {p['id'] for p in people})
    from tools.queue_catalogue_creations import native_creation_merges
    native_aliases, _ = native_creation_merges(ROOT)
    model_ids = {p['id'].casefold(): p['id'] for p in people}
    # Official profile merges can retire a previously overlaid working subject.
    # Resolve only chains that end at a canonical public person.
    for old, route_id in parent_aliases.items():
        seen = {old}
        while route_id in parent_aliases and route_id not in seen:
            seen.add(route_id)
            route_id = parent_aliases[route_id]
        canonical = model_ids.get(route_id.casefold())
        if route_id not in seen and canonical and old.casefold() not in model_ids:
            if family_aliases.get(old, canonical) != canonical:
                raise ValueError('Conflicting captured family alias: ' + old)
            family_aliases[old] = canonical
    for old, route_id in native_aliases.items():
        current = model_ids.get(route_id.casefold())
        if current is None:
            continue
        if old.casefold() in model_ids or family_aliases.get(old, current) != current:
            raise ValueError('Conflicting native family alias: ' + old)
        family_aliases[old] = current
    reviewed_parent_ids = apply_reviewed_parent_replacements(people, assessments)
    hypotheses = apply_working_hypotheses(people, assessments, parent_aliases, captured_fathers=captured_parents['father'])
    maternal_hypotheses = apply_working_mothers(people, assessments, ROOT / 'www', captured_mothers=captured_parents['mother'])
    public_family_sync = apply_public_families(people, ROOT / 'www', assessments=assessments)
    public_family_sync['publicFamilyNewIds'] = sorted(set(
        seeded_public['publicFamilyNewIds'] + public_family_sync['publicFamilyNewIds']))
    public_family_sync.update(apply_captured_parent_aliases(people, ROOT / 'www', parent_aliases))
    public_family_sync.update(apply_public_siblings(people, assessments))
    public_family_sync.update(apply_public_spouses(people, assessments))

    # One real parent drives the drawing. Both remain in the relationship list.
    chosen: dict[str, dict] = {}
    for person in people:
        options = [r for r in person["parents"] if r.get("inModel") and r.get("status") != "non-biological"]
        options.sort(key=parent_order)
        if options:
            chosen[person["id"]] = options[0]

    # Break malformed source cycles without inventing a replacement link.
    while True:
        cycle = None
        for start in chosen:
            order, seen, node = [], {}, start
            while node in chosen:
                if node in seen:
                    cycle = order[seen[node]:]
                    break
                seen[node] = len(order)
                order.append(node)
                node = chosen[node]["id"]
            if cycle:
                break
        if not cycle:
            break
        chosen.pop(max(cycle), None)

    people_by_id = {person["id"]: person for person in people}
    chosen_children: dict[str, list[str]] = {person["id"]: [] for person in people}
    for child_id, picked in chosen.items():
        chosen_children[picked["id"]].append(child_id)

    subtree: dict[str, int] = {}
    def count_subtree(profile_id: str) -> int:
        subtree[profile_id] = 1 + sum(count_subtree(child) for child in chosen_children[profile_id])
        return subtree[profile_id]

    component_roots = [person["id"] for person in people if person["id"] not in chosen]
    for root_id in component_roots:
        count_subtree(root_id)

    # Family sections are real pedigree roots. Very large pedigrees are split only
    # at meaningful recorded child branches so the sidebar stays navigable.
    major_roots = {profile_id for profile_id in component_roots if subtree[profile_id] >= 8}
    anchors = set(major_roots)
    def add_branch_anchors(profile_id: str) -> None:
        cursor = profile_id
        while subtree[cursor] > 220:
            substantial = [child for child in chosen_children[cursor] if subtree[child] >= 20]
            if len(substantial) >= 2:
                anchors.update(substantial)
                for child in substantial:
                    if subtree[child] > 220:
                        add_branch_anchors(child)
                return
            large = [child for child in chosen_children[cursor] if subtree[child] > 220]
            if len(large) != 1:
                return
            cursor = large[0]

    for root_id in sorted(major_roots):
        add_branch_anchors(root_id)

    def branch_label(profile_id: str) -> str:
        name = re.sub(r"\s+", " ", people_by_id[profile_id]["name"]).strip()
        return f"{name} line"

    sections = []
    for profile_id in sorted(anchors, key=lambda item: (-subtree[item], people_by_id[item]["year"], item)):
        person = people_by_id[profile_id]
        life = ('Recorded ' + person['recordPeriod']) if person.get('documentary') else (person.get('lifeLabel') or "–".join(str(value) if value else "?" for value in (person["born"], person["died"])))
        place = person["birthplace"] or person["deathplace"] or person.get('recordPlace') or "place not recorded"
        tier = "principal" if subtree[profile_id] >= 220 else "branches"
        sections.append({
            "id": profile_id, "label": branch_label(profile_id),
            "sub": f"{life} · {place} · {subtree[profile_id]:,} profiles",
            "region": tier, "color": next(region["color"] for region in REGIONS if region["id"] == tier),
        })
    sections.append({
        "id": "@smaller-families", "label": "Smaller documented families",
        "sub": "Separate recorded fragments; no shared ancestor is asserted",
        "region": "small", "color": LOCATION_BY_ID["other"]["color"],
    })

    for person in people:
        picked = chosen.get(person["id"])
        if picked:
            person["edge"] = {
                "parent": picked["id"], "type": "hypothesis" if picked.get("hypothesis") else "recorded", "semantic": "parent", "role": picked["role"],
                "status": picked["status"],
            }
        else:
            parent = "@root" if person["id"] in major_roots else "@smaller-families"
            person["edge"] = {
                "parent": parent, "type": "group", "semantic": "collection",
            }

    group_nodes = [{
        "id": "@root", "name": "Glasgow research collection", "kind": "group", "born": None, "died": None,
        "birthplace": "", "deathplace": "", "parents": [], "partners": [], "childrenRecorded": [],
        "note": "A visual collection root, not a person or shared ancestor.", "year": 1200,
    }]
    small_section = sections[-1]
    group_nodes.append({
        "id": small_section["id"], "name": small_section["label"], "kind": "group", "born": None, "died": None,
        "birthplace": "", "deathplace": "", "parents": [], "partners": [], "childrenRecorded": [],
        "note": small_section["sub"], "year": 1250, "locationRegion": "other",
        "locationLabel": LOCATION_BY_ID["other"]["label"], "locationColor": LOCATION_BY_ID["other"]["color"],
        "edge": {"parent": "@root", "type": "group", "semantic": "collection"},
    })

    # Tester-level annotations require separate publication approval.  Keep the
    # public atlas model deliberately empty even when a prior local model had
    # those annotations, so a normal source build cannot restore them.
    dna: list[dict[str, object]] = []
    parent_relationships = sum(len(person["parents"]) for person in people)
    spouse_relationships = sum(len(person["partners"]) for person in people) // 2
    recorded_edges = sum(not person.get("edge", {}).get("type") == "hypothesis" for person in people)
    return {
        "meta": {
            "title": "Glasgow profiles · recorded families and selected working hypotheses", "date": date.today().isoformat(), "people": len(people),
            "groups": len(sections), "recorded": recorded_edges, "parentRelationships": parent_relationships,
            "partners": spouse_relationships, "hypotheses": hypotheses, "withheld": payload.get("withheld_likely_living_count", 0),
            "coverage": f"Generated from the public catalogue dated {payload.get('generated', '')}; {len(people)-len(documentary):,} public WikiTree profiles and {len(documentary)} named documentary ancestors are included.",
            "documentaryPeople": len(documentary),
            "identityHypotheses": sum((p.get('identity_selection') or {}).get('selected') is True for p in documentary),
            "reviewedParentReplacementIds": reviewed_parent_ids,
            "reviewedFamilyRestorationIds": restored_family_ids,
            "workingParentAlternativeIds": sorted({r['id'] for p in people for r in p.get('priorWorkingParents', [])}),
            "workingMotherIds": sorted({r['id'] for p in people for r in p.get('parents', []) if r.get('role') == 'mother' and r.get('hypothesis')}),
            "reviewedFamilyAliases": family_aliases,
            "reviewedChronologyDisplay": {r['id']: {k: v for k, v in r.get('tree_display', {}).items()
                if k in CHRONOLOGY_DISPLAY_FIELDS} for r in chronology if r['id'] in people_by_id},
            **public_family_sync,
            "maternalHypotheses": maternal_hypotheses,
            "method": "Current family fields come from the public catalogue, alongside named documentary ancestors with complete sourced accounts. Documentary record periods are not birth dates. Selected working hypotheses remain marked uncertain and counted separately. One parent drives the drawing; collection nodes do not assert common ancestry.",
            "sources": [{"title": "Glasgow research catalogue", "url": "https://glasgow.phenotype.dev/"}, {"title": "Public catalogue people data", "url": "https://glasgow.phenotype.dev/data/people.json"}, {"title": "Public Y-DNA explorer", "url": "https://glasgow.phenotype.dev/ydna/"}],
            "sourceExports": [path.name for path in exports], "catalogueGenerated": payload.get("generated", ""),
            "version": "4.2", "uiUpdated": date.today().isoformat(),
            "visualMethod": "Recorded family branches determine the layout. Family-local location blooms use petal area for country counts and order petals along the leading recorded migration route; zoom replaces blooms with real pedigree generations. Profile colour uses birthplace country when resolved, then death place or catalogue cluster as a fallback. No geography layer changes or invents a relationship.",
            "dnaCoverage": "Individual Y-DNA annotations are withheld pending publication approval. See the public Y-DNA summary.",
        },
        "root": "@root", "people": group_nodes + people, "sections": sections, "regions": REGIONS,
        "locations": LOCATIONS, "landmarks": ["@root", *[section["id"] for section in sections]], "dna": dna,
    }


def validate(model: dict) -> dict:
    people = {person["id"]: person for person in model["people"]}
    if len(people) != len(model["people"]) or model["root"] not in people:
        raise ValueError("The model must have unique IDs and a root.")
    for person in people.values():
        seen, node = set(), person["id"]
        while node != model["root"]:
            if node in seen:
                raise ValueError(f"Cycle detected at {node}")
            seen.add(node)
            parent = people[node].get("edge", {}).get("parent")
            if parent not in people:
                raise ValueError(f"Missing attachment for {node}: {parent}")
            edge = people[node]["edge"]
            if edge["type"] in {"recorded", "hypothesis"} and not any(
                relation.get("id") == parent and relation.get("role") == edge.get("role")
                for relation in people[node].get("parents", [])
            ):
                raise ValueError(f"Recorded display edge is not a structured parent link: {node} -> {parent}")
            node = parent
    real = [person for person in people.values() if person.get("kind") == "person"]
    for person in real:
        if not re.fullmatch(r"[a-z0-9_-]+", person.get("catalogueId", "")):
            raise ValueError(f"Bad catalogue ID for {person['id']}")
        if not person.get("locationColor") or not person.get("locationLabel"):
            raise ValueError(f"Missing location encoding for {person['id']}")
    return {
        "people": len(real), "group_nodes": len(people) - len(real),
        "recorded_display_parent_links": sum(p.get("edge", {}).get("type") == "recorded" for p in real),
        "structured_parent_relationships": sum(len(p.get("parents", [])) for p in real),
        "structured_spouse_mentions": sum(len(p.get("partners", [])) for p in real),
        "hypothesis_edges": sum(p.get("edge", {}).get("type") == "hypothesis" for p in real),
        "missing_attachments": 0, "cycles": 0, "bad_links": 0,
    }


def embedded_model(model: dict) -> dict:
    """The standalone HTML has no approval for individual DNA annotations."""
    return {key: value for key, value in model.items() if key != 'dna'}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalogue-data", type=Path, default=ROOT / "www" / "data" / "people.json")
    parser.add_argument("--model", type=Path, default=PUBLIC_DIR / "model.json")
    parser.add_argument("--template", type=Path, default=HERE / "template.html")
    parser.add_argument("--output", type=Path, default=PUBLIC_DIR / "index.html")
    parser.add_argument("--qa", type=Path, default=PUBLIC_DIR / "qa-summary.json")
    parser.add_argument("--ids", type=Path, default=PUBLIC_DIR / "wikitree-ids.csv")
    args = parser.parse_args()
    try:
        prior = json.loads(args.model.read_text(encoding="utf-8")) if args.model.exists() else {}
        model = generate_model(args.catalogue_data, prior)
        if args.model.resolve() == (PUBLIC_DIR / 'model.json').resolve():
            # Retain only the owner's explicitly approved, hash-pinned publication.
            from tools.approved_restorations import entries, restored_model, source
            approved = entries().get('onetree/glasgow-one-tree-polished-3/model.json')
            if approved and approved['kind'] == 'atlas-model':
                model = restored_model(model, json.loads(source(approved)))
        from tools.reviewed_vital_display import apply as apply_reviewed_vital_display
        apply_reviewed_vital_display(model, args.catalogue_data.parent.parent, location_for, LOCATION_BY_ID)
        from tools.relationship_probability import annotate_model
        annotate_model(model)
        checks = validate(model)
        template = args.template.read_text(encoding="utf-8")
        if template.count("__MODEL__") != 1:
            raise ValueError("Template needs exactly one __MODEL__ placeholder.")
        args.model.write_text(json.dumps(model, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        data = json.dumps(embedded_model(model), ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
        args.output.write_text(template.replace("__MODEL__", data), encoding="utf-8")
        args.qa.write_text(json.dumps({"generated": date.today().isoformat(), **checks}, indent=2) + "\n", encoding="utf-8")
        with args.ids.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["Person ID", "Name", "WikiTree URL", "Catalogue URL"])
            for person in sorted((p for p in model["people"] if p.get("kind") == "person" and not p.get('documentary')), key=lambda p: p["id"].casefold()):
                writer.writerow([person["id"], person["name"], person.get("wikitreeUrl", "") if person.get("recordUrl") else WIKITREE + person["id"], person.get("catalogueUrl") or CATALOGUE + person["catalogueId"] + "/"])
        if args.model.resolve() == (PUBLIC_DIR / 'model.json').resolve():
            from tools.sync_ancestry_atlas import sync
            sync(ROOT / 'www', model)
            from tools.reviewed_vital_display import refresh_family_summaries
            refresh_family_summaries(model, ROOT / 'www')
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.exit(1, f"Build failed: {exc}\n")
    print(f"Built {args.output} with {checks['people']:,} profiles and {model['meta']['hypotheses']:,} selected working hypothesis parent edges.")


if __name__ == "__main__":
    main()
