"""Carry selected public working families into the primary Whole tree viewer."""
from __future__ import annotations

from copy import deepcopy
import json
import re
from pathlib import Path

from tools.captured_parent_aliases import apply_parent_identity_repairs, repairable_parent


WORKING_PERSON_FIELDS = (
    'name', 'first', 'surname', 'currentSurname', 'sex', 'born', 'died', 'year',
    'birthDisplay', 'deathDisplay', 'birthplace', 'deathplace', 'bornApprox',
    'birthLocationRegion', 'deathLocationRegion', 'locationRegion', 'locationLabel',
    'locationColor', 'cluster', 'researchUrl',
)

CHRONOLOGY_DISPLAY_FIELDS = (
    'born', 'died', 'year', 'birthDisplay', 'deathDisplay', 'lifeLabel',
    'birthplace', 'deathplace', 'deathLocationRegion', 'bornApprox',
)

def parent_order(row: dict) -> tuple:
    """One layout attachment; the other independently graded parent stays listed.

    A selected working father is drawn ahead of a recorded mother so the line it
    joins stays connected. A working mother is ranked by her grade like any
    recorded parent: a possible mother must not replace a proved father.
    """
    status = str(row.get('status', '')).replace('-', '_').casefold()
    ranks = {'dna_confirmed': 0, 'confident': 1, 'certain': 1, 'proved': 1,
             'confirmed': 1, 'documented': 1, 'strongly_supported': 1,
             'uncertain': 3, 'possible': 3, 'probable': 3, 'guess': 3}
    working_father = bool(row.get('hypothesis', False)) and row.get('role') == 'father'
    return (not working_father, ranks.get(status, 2),
            row.get('role') != 'father', row.get('id', ''))


def _restore_recorded_mother_placeholders(existing: dict, incoming: dict,
                                         site_root: Path) -> None:
    """Restore an exported identity only when the public dossier records it."""
    for ident, person in list(existing.items()):
        recorded = [r for r in person.get('parents', []) if r.get('role') == 'mother']
        rows = [r for r in incoming.get(ident, {}).get('parents', [])
                if r.get('role') == 'mother']
        if (len(recorded) != 1 or recorded[0].get('id') or len(rows) != 1
                or not rows[0].get('id')):
            continue
        row, fresh_row = recorded[0], rows[0]
        target = fresh_row['id']
        if (target == ident or target not in incoming
                or any(r.get('private') or r.get('withheld')
                       for r in (row, fresh_row, person, incoming[target],
                                 existing.get(target, {})))
                or not repairable_parent(row, target, [])
                or not repairable_parent(fresh_row, target, [])):
            continue
        path = site_root / 'people' / (ident.lower() + '.json')
        if not path.is_file():
            continue
        dossier = json.loads(path.read_text())
        parents = [r for r in (dossier.get('relationships') or {}).get('parents', [])
                   if r.get('relationship') == 'mother']
        if (dossier.get('id') != ident or dossier.get('private') or dossier.get('withheld')
                or len(parents) != 1
                or parents[0].get('id') != target
                or parents[0].get('tree_relationship') is not True
                or parents[0].get('relationship_source') != 'wikitree_parent_field'
                or parents[0].get('private')
                or not repairable_parent(parents[0], target, [])):
            continue
        existing.setdefault(target, deepcopy(incoming[target]))
        # This repairs identity, not an assessment or the mother's approved account.
        row.update(id=target, name=parents[0].get('name') or incoming[target]['name'],
                   inModel=True)
        children = existing[target].setdefault('childrenRecorded', [])
        if not any(r.get('id') == ident for r in children):
            children.append(dict(id=ident, name=person.get('name', ident), role='child',
                                 status=row.get('status', 'unmarked'), inModel=True))
        edge = person.get('edge', {})
        if (edge.get('role') == 'mother' and not edge.get('parent')) or (
                edge.get('type') == 'group' and not any(
                    r is not row and r.get('id') in existing and not r.get('withheld')
                    for r in person.get('parents', []))):
            person['edge'] = dict(parent=target, type='recorded', semantic='parent',
                                  role='mother', status=row.get('status', 'unmarked'))



def _references_subject(value, ident: str) -> bool:
    """Match structured IDs without treating ordinary display text as an edge."""
    if isinstance(value, str):
        return value == ident
    if isinstance(value, dict):
        return ident in value or any(_references_subject(v, ident) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_references_subject(v, ident) for v in value)
    return False


def _obsolete_auto_members(retained: dict, fresh: dict, incoming: dict,
                           site_root: Path | None) -> set[str]:
    """Retire only unconnected auto additions that lost their routine anchor.

    A post-cutoff latest-birth bound does not prove a post-cutoff birth: it only
    establishes that this dossier no longer supplies a routine pre-cutoff anchor.
    Unknown chronology and missing dossiers fail closed. Reviewed accounts and
    semantic family/DNA references remain protected by the normal missing guard.
    """
    if site_root is None or 'publicFamilyScopeIds' not in fresh['meta']:
        return set()
    cutoff = fresh['meta'].get('publicFamilyCutoff')
    if isinstance(cutoff, bool) or not isinstance(cutoff, int):
        return set()
    bookkeeping = {'publicFamilyNewIds', 'publicFamilyScopeIds', 'publicFamilySyncIds'}
    old = {p['id']: p for p in retained['people']}
    candidates = (set(retained['meta'].get('publicFamilyNewIds', []))
                  - set(incoming) - set(fresh['meta']['publicFamilyScopeIds']))
    routine_fields = set(WORKING_PERSON_FIELDS) | set(CHRONOLOGY_DISPLAY_FIELDS) | {
        'id', 'kind', 'catalogueId', 'recordUrl', 'catalogueUrl', 'wikitreeUrl',
        'publicCatalogueProfile', 'edge',
    }
    retired = set()
    for ident in candidates:
        person = old.get(ident)
        if not person or person.get('kind') != 'person':
            continue
        # Any additional retained account/family annotation is outside the
        # automatic routine import and cannot be silently discarded.
        if any(value and key not in routine_fields for key, value in person.items()):
            continue
        edge = person.get('edge', {})
        if edge and (edge.get('type') != 'group'
                     or edge.get('semantic', 'collection') != 'collection'):
            continue
        attachment = incoming.get(edge.get('parent'), old.get(edge.get('parent'), {}))
        if edge.get('parent') and attachment.get('kind') != 'group':
            continue
        if any(_references_subject(value, ident)
               for model in (retained, fresh)
               for key, value in model['meta'].items() if key not in bookkeeping):
            continue
        if any(ident in fresh['meta'].get(key, [])
               for key in ('publicFamilyNewIds', 'publicFamilySyncIds')):
            continue
        if ident in fresh.get('landmarks', []) or any(
                row.get('id') == ident for row in fresh.get('sections', [])):
            continue
        if any(_references_subject(row, ident)
               for model in (retained, fresh) for row in model['people']
               if row.get('id') != ident):
            continue
        if any(_references_subject(value, ident)
               for model in (retained, fresh) for key, value in model.items()
               if key not in {'meta', 'people', 'landmarks', 'sections'}):
            continue
        # A section rooted at this routine member is navigation, but a reference
        # from another section may describe a retained family and is protected.
        if any(_references_subject(row, ident)
               for model in (retained, fresh) for row in model.get('sections', [])
               if row.get('id') != ident):
            continue
        path = site_root / 'people' / (ident.lower() + '.json')
        if not path.is_file():
            continue
        dossier = json.loads(path.read_text())
        if (dossier.get('id') != ident or dossier.get('private') or dossier.get('withheld')):
            continue
        relationships = dossier.get('relationships') or {}
        if any(relationships.get(key) for key in (
                'parents', 'partners', 'spouses', 'children', 'childrenRecorded', 'siblings')):
            continue
        latest = (dossier.get('historical_basis') or {}).get('latest_birth_year')
        if isinstance(latest, bool) or not isinstance(latest, int) or latest <= cutoff:
            continue
        # Do not retire a qualifying public person merely because an upstream
        # projection failed to use an already recorded date or age-derived bound.
        vitals = dossier.get('vitals') or {}
        dated = [re.search(r'\b(?:1[0-9]|20)\d{2}\b',
                           str((vitals.get(kind) or {}).get('date') or ''))
                 for kind in ('birth', 'death')]
        if any(match and int(match.group()) <= cutoff for match in dated):
            continue
        retired.add(ident)
    return retired

def overlay_model(retained: dict, fresh: dict, *, site_root: Path | None = None) -> dict:
    """Add current public people and refresh reviewed fields on retained subjects."""
    result = deepcopy(retained)
    incoming = {p['id']: p for p in fresh['people']}
    working_mothers = set(fresh['meta'].get('workingMotherIds', []))
    # The layout can follow a recorded father while a reviewed maternal
    # hypothesis still needs to be synchronized and tracked for withdrawal.
    selected = {p['id'] for p in fresh['people']
                if p.get('edge', {}).get('type') == 'hypothesis'
                or any(r.get('role') == 'mother' and r.get('hypothesis') and r.get('id') in working_mothers
                       for r in p.get('parents', []))}
    prior_people = {p['id']: p for p in retained['people']}
    prior_selected = set(result['meta'].get('workingOverlayIds', []))
    documentary = {p['id'] for p in fresh['people'] if p.get('documentary')}
    reviewed = set(fresh['meta'].get('reviewedParentReplacementIds', []))
    restored = set(fresh['meta'].get('reviewedFamilyRestorationIds', []))
    public_families = set(fresh['meta'].get('publicFamilyScopeIds', fresh['meta'].get('publicFamilySyncIds', [])))
    previous_public = set(result['meta'].get('publicFamilyScopeIds', result['meta'].get('publicFamilySyncIds', [])))
    maternal_scope = fresh['meta'].get('publicMotherGradeScope', {})
    previous_maternal_scope = result['meta'].get('publicMotherGradeScope', {})
    refresh = selected | set(result['meta'].get('workingOverlayIds', [])) | documentary | reviewed | set(result['meta'].get('reviewedParentReplacementIds', []))
    refresh |= restored | set(result['meta'].get('reviewedFamilyRestorationIds', []))
    existing = {p['id']: p for p in result['people']}
    sibling_scope = (set(fresh['meta'].get('publicSiblingScopeIds', []))
                     | set(result['meta'].get('publicSiblingScopeIds', [])))
    aliases = fresh['meta'].get('reviewedFamilyAliases', {})
    if any(old == current or current not in incoming or current in aliases for old, current in aliases.items()):
        raise ValueError('Reviewed family aliases need canonical public model targets')
    # Retained scope metadata can still name an account retired by a reviewed
    # identity decision. Project the scopes as well as the family rows below.
    def canonical_scope(ids):
        return {aliases.get(ident, ident) for ident in ids}
    selected = canonical_scope(selected)
    prior_selected = canonical_scope(prior_selected)
    documentary = canonical_scope(documentary)
    reviewed = canonical_scope(reviewed)
    restored = canonical_scope(restored)
    public_families = canonical_scope(public_families)
    previous_public = canonical_scope(previous_public)
    refresh = canonical_scope(refresh)
    sibling_scope = canonical_scope(sibling_scope)
    for old, current in aliases.items():
        existing.setdefault(current, deepcopy(incoming[current]))
        existing.pop(old, None)
    for ident, person in incoming.items():
        if person.get('publicCatalogueProfile') and ident not in existing and ident not in aliases:
            existing[ident] = deepcopy(person)
    for person in existing.values():
        for group in ('parents', 'partners', 'childrenRecorded'):
            rows = person.get(group, [])
            present = {(r.get('id'), r.get('role')) for r in rows if r.get('id') not in aliases}
            projected = []
            for row in rows:
                if row.get('id') in aliases:
                    current = aliases[row['id']]
                    if (current, row.get('role')) in present:
                        continue
                    row = dict(row, id=current, name=incoming[current]['name'], inModel=True,
                               previous_profile_id=row['id'])
                    present.add((current, row.get('role')))
                projected.append(row)
            if group in person:
                person[group] = projected
        edge = person.get('edge', {})
        if edge.get('parent') in aliases:
            edge['parent'] = aliases[edge['parent']]
    mother_ids = working_mothers.copy()
    for child, mothers in maternal_scope.items():
        recorded = [r for r in existing.get(child, {}).get('parents', []) if r.get('role') == 'mother']
        mother_ids |= {mother for mother in mothers if not recorded
                       or any(r.get('id') == mother for r in recorded)
                       or (len(recorded) == 1 and not recorded[0].get('id')
                           and repairable_parent(recorded[0], mother, []))}
    for mother in mother_ids:
        if mother in incoming and mother not in existing:
            existing[mother] = deepcopy(incoming[mother])
    for ident in refresh:
        if ident not in incoming:
            raise ValueError('Working subject absent from current public model: ' + ident)
        previous = existing.get(ident, {})
        existing[ident] = deepcopy(incoming[ident])
        if ident in selected | prior_selected and ident not in documentary | reviewed | restored:
            # A working parent selection is not a review of the subject's
            # approved identity, dates, geography or evidence navigation.
            for key in WORKING_PERSON_FIELDS:
                if key in previous:
                    existing[ident][key] = deepcopy(previous[key])
    obsolete_auto = _obsolete_auto_members(retained, fresh, incoming, site_root)
    for ident in obsolete_auto:
        existing.pop(ident, None)
    previous_public -= obsolete_auto
    if obsolete_auto:
        for key in ('publicFamilyNewIds', 'publicFamilyScopeIds', 'publicFamilySyncIds'):
            if key in result['meta']:
                result['meta'][key] = [i for i in result['meta'][key] if i not in obsolete_auto]
        result['landmarks'] = [i for i in result['landmarks'] if i not in obsolete_auto]
        result['sections'] = [s for s in result['sections'] if s['id'] not in obsolete_auto]
    for ident in public_families | previous_public:
        if ident not in incoming:
            raise ValueError('Published family subject absent from current public model: ' + ident)
        if ident not in existing:
            existing[ident] = deepcopy(incoming[ident])
    for ident in public_families | previous_public:
        if incoming[ident].get('recordUrl') and not incoming[ident].get('wikitreeUrl'):
            for key in ('recordUrl', 'catalogueUrl', 'wikitreeUrl'):
                existing[ident][key] = incoming[ident].get(key, '')
        if ident not in refresh:
            # A family correction must preserve the approved person's account,
            # geographic annotations and public DNA material.
            existing[ident]['parents'] = ([r for r in existing[ident].get('parents', []) if r.get('role') != 'father']
                                         + deepcopy([r for r in incoming[ident].get('parents', []) if r.get('role') == 'father']))
            for mother in set(maternal_scope.get(ident, [])) | set(previous_maternal_scope.get(ident, [])):
                rows = [r for r in incoming[ident].get('parents', [])
                        if r.get('role') == 'mother' and r.get('id') == mother]
                if len(rows) == 1:
                    if not any(r.get('role') == 'mother' for r in existing[ident]['parents']):
                        # Fresh scope requires an approved assessment, including
                        # explicit sourced approval for a new maternal link.
                        existing[ident]['parents'].insert(0, deepcopy(rows[0]))
                    else:
                        recorded = [r for r in existing[ident]['parents'] if r.get('role') == 'mother']
                        missing_identity = (len(recorded) == 1 and not recorded[0].get('id')
                                            and repairable_parent(recorded[0], mother, []))
                        existing[ident]['parents'] = [deepcopy(rows[0])
                            if r.get('role') == 'mother' and (r.get('id') == mother or missing_identity) else r
                            for r in existing[ident]['parents']]
            for key in ('priorPublishedFathers', 'publicFamilySource', 'publicFatherAlternatives'):
                if key in incoming[ident]:
                    existing[ident][key] = deepcopy(incoming[ident][key])
                else:
                    existing[ident].pop(key, None)
            options = [r for r in existing[ident]['parents'] if r.get('id') in existing
                       and r.get('status') not in ('non-biological', 'non_biological')]
            options.sort(key=parent_order)
            existing[ident]['edge'] = (dict(parent=options[0]['id'], semantic='parent', role=options[0]['role'],
                type='hypothesis' if options[0].get('hypothesis') else 'recorded', status=options[0].get('status', 'unmarked'))
                if options else dict(parent='@smaller-families', type='group', semantic='collection'))
    managed_children = selected | prior_selected | public_families | previous_public
    for ident in sibling_scope:
        if ident not in incoming:
            raise ValueError('Reviewed sibling absent from current public model: ' + ident)
        existing.setdefault(ident, deepcopy(incoming[ident]))
        if incoming[ident].get('siblings'):
            existing[ident]['siblings'] = deepcopy(incoming[ident]['siblings'])
        else:
            existing[ident].pop('siblings', None)
    spouse_scope = (set(fresh['meta'].get('publicSpouseScopeIds', []))
                    | set(result['meta'].get('publicSpouseScopeIds', [])))
    for ident in spouse_scope:
        if ident not in incoming:
            raise ValueError('Reviewed spouse absent from current public model: ' + ident)
        existing.setdefault(ident, deepcopy(incoming[ident]))
        existing[ident]['partners'] = deepcopy(incoming[ident].get('partners', []))
    family_parents = {incoming[i].get('edge', {}).get('parent') for i in selected}
    family_parents |= {prior_people[i].get('edge', {}).get('parent') for i in prior_selected if i in prior_people}
    alternative_parents = set(fresh['meta'].get('workingParentAlternativeIds', []))
    prior_alternatives = set(result['meta'].get('workingParentAlternativeIds', []))
    family_parents |= alternative_parents | prior_alternatives
    family_parents |= working_mothers | set(result['meta'].get('workingMotherIds', []))
    family_parents |= set(fresh['meta'].get('publicFamilyRelatedIds', []))
    family_parents |= set(result['meta'].get('publicFamilyRelatedIds', []))
    for ident in public_families | previous_public:
        for model in (incoming, prior_people):
            family_parents |= {r.get('id') for r in model.get(ident, {}).get('parents', []) if r.get('role') == 'father'}
    for father in family_parents:
        if father not in existing:
            continue
        if father not in incoming:
            if father in alternative_parents | prior_alternatives:
                # A retained placeholder may be absent from the generated model.
                # Keep its captured children as history, not active second fathers.
                moved = {i for i in selected if any(r.get('id') == father
                    for r in incoming[i].get('priorWorkingParents', []))}
                history = {r['id']: deepcopy(r) for r in existing[father].get('priorWorkingChildren', [])}
                children = []
                for row in existing[father].get('childrenRecorded', []):
                    if row.get('id') in moved:
                        history.setdefault(row['id'], deepcopy(row))
                    else:
                        children.append(row)
                for child, row in list(history.items()):
                    if child in managed_children and any(r.get('role') == 'father' and r.get('id') == father
                            for r in incoming.get(child, {}).get('parents', [])):
                        if not any(r.get('id') == child for r in children):
                            children.append(row)
                        del history[child]
                existing[father]['childrenRecorded'] = children
                if history:
                    existing[father]['priorWorkingChildren'] = list(history.values())
                else:
                    existing[father].pop('priorWorkingChildren', None)
            continue
        # Refresh reciprocal working children while retaining the parent's
        # approved biography, dates and every unrelated family record.
        children = [r for r in existing[father].get('childrenRecorded', []) if r.get('id') not in managed_children]
        children += deepcopy([r for r in incoming[father].get('childrenRecorded', []) if r.get('id') in managed_children])
        existing[father]['childrenRecorded'] = children
        if father in alternative_parents:
            existing[father]['priorWorkingChildren'] = deepcopy(incoming[father].get('priorWorkingChildren', []))
        elif father in prior_alternatives:
            existing[father].pop('priorWorkingChildren', None)
    # Explicitly reviewed chronology may correct a parent's retained display.
    # A new working relationship alone still preserves the approved dates.
    chronology = fresh['meta'].get('reviewedChronologyDisplay', {})
    for ident, fields in chronology.items():
        if ident not in existing:
            raise ValueError('Reviewed chronology subject absent from atlas: ' + ident)
        existing[ident].update({key: deepcopy(value) for key, value in fields.items()
                               if key in CHRONOLOGY_DISPLAY_FIELDS})
    from tools.reviewed_vital_display import FIELDS as VITAL_DISPLAY_FIELDS
    vital_display = fresh['meta'].get('reviewedVitalDisplay', {})
    for ident, fields in vital_display.items():
        if ident not in existing:
            raise ValueError('Reviewed vital subject absent from atlas: ' + ident)
        existing[ident].update({key: deepcopy(value) for key, value in fields.items()
                               if key in VITAL_DISPLAY_FIELDS})
    captured_repairs = fresh['meta'].get('capturedParentIdentityRepairs', [])
    apply_parent_identity_repairs(existing, captured_repairs, incoming)
    if site_root is not None:
        _restore_recorded_mother_placeholders(existing, incoming, site_root)
    result['people'] = list(existing.values())
    for p in result['people']:
        parent = p.get('edge', {}).get('parent')
        if parent and parent not in existing:
            raise ValueError('Working tree attachment missing: ' + parent)
    sections = {s['id']: s for s in result['sections']}
    for section in fresh['sections']:
        if section['id'] not in sections or section['id'] in documentary | public_families:
            sections[section['id']] = deepcopy(section)
    result['sections'] = list(sections.values())
    result['landmarks'] = list(dict.fromkeys(result['landmarks'] + sorted(documentary)))
    people = [p for p in result['people'] if p.get('kind') == 'person']
    result['meta'].update(people=len(people), groups=len(sections),
                          reviewedFamilyAliases=deepcopy(aliases),
                          capturedParentIdentityRepairs=deepcopy(captured_repairs),
                          hypotheses=len(selected), documentaryPeople=len(documentary),
                          identityHypotheses=fresh['meta'].get('identityHypotheses', 0),
                          reviewedParentReplacementIds=sorted(reviewed),
                          reviewedFamilyRestorationIds=sorted(restored),
                          workingParentAlternativeIds=sorted(alternative_parents),
                          workingMotherIds=sorted(working_mothers),
                          reviewedChronologyDisplay=deepcopy(chronology),
                          reviewedVitalDisplay=deepcopy(vital_display),
                          maternalHypotheses=fresh['meta'].get('maternalHypotheses', 0),
                          parentRelationships=sum(len(p.get('parents', [])) for p in people),
                          workingOverlayIds=sorted(selected),
                          **{key: deepcopy(fresh['meta'][key]) for key in ('date', 'catalogueGenerated', 'coverage')
                             if key in fresh['meta']},
                          **{k: deepcopy(v) for k, v in fresh['meta'].items() if k.startswith(('publicFamily', 'publicMotherGrade')) or k in {'publicFatherHoldIds', 'publicSiblingScopeIds', 'publicSpouseScopeIds'}},
                          workingUpdated=fresh['meta']['date'],
                          workingMethod='Selected uncertain connections, historical father fields and approved existing maternal grades are synchronized from current public dossiers. Approved atlas accounts are retained; publication reconciliation is not a new genealogical inference.')
    return result


def sync(site_root: Path, fresh: dict) -> bool:
    from tools.approved_restorations import documentary_renderer
    from tools.site_payloads import build
    from tools.stamp_asset_versions import VERSIONED_ASSET, asset_path, content_hash
    target = site_root / 'assets/research/atlas-model.json'
    if not target.exists():
        return False
    model = overlay_model(json.loads(target.read_text()), fresh, site_root=site_root)
    from tools.relationship_probability import annotate_model
    annotate_model(model)
    target.write_text(json.dumps(model, ensure_ascii=False, separators=(',', ':')) + '\n')
    renderer = site_root / 'assets/research/atlas.js'
    renderer.write_text(documentary_renderer(renderer.read_text()))
    build(site_root)
    # Dependencies first: the HTML cache stamp must cover the finished loader.
    for path in [site_root / 'assets/research/atlas-boot.js', site_root / 'onetree/index.html']:
        if not path.exists():
            continue
        def version(match):
            asset = asset_path(site_root, path, match['url'])
            return match[0] if asset is None or not asset.is_file() else (
                match['quote'] + match['url'] + '?v=' + content_hash(asset) + match['quote'])
        path.write_text(VERSIONED_ASSET.sub(version, path.read_text()))
    return True
