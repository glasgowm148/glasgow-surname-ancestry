#!/usr/bin/env python3
"""Publish explicit approved assessments into machine dossiers; retain import provenance.

Run after dossier generation. No conclusions are extracted from narrative prose.
"""
import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path

try:
    import evidence_labels
    from relationship_probability import probability_for_relationship
    from catalogue_machine_data import compact_resolver_row, imported_changes, imported_row
    from documentary_ancestry import valid_account_url
    from project_paths import WIKITREE_LIVE_OVERRIDES, atomic_write_text, normalized_profile_redirects
except ModuleNotFoundError:  # imported as tools.publish_resolved_dossiers
    from tools import evidence_labels
    from tools.relationship_probability import probability_for_relationship
    from tools.catalogue_machine_data import compact_resolver_row, imported_changes, imported_row
    from tools.documentary_ancestry import valid_account_url
    from tools.project_paths import WIKITREE_LIVE_OVERRIDES, atomic_write_text, normalized_profile_redirects

ROOT = Path(__file__).resolve().parents[1]
HISTORY_SEED = ROOT / 'research/relationship_history_seed.json'
SECTIONS = ('vitals', 'relationships', 'claims', 'events')
FAMILY_GROUPS = {
    'father': 'parents', 'mother': 'parents', 'parent': 'parents',
    'stepfather': 'parents', 'stepmother': 'parents',
    'son': 'children', 'daughter': 'children', 'child': 'children', 'stepchild': 'children',
    'sibling': 'siblings', 'brother': 'siblings', 'sister': 'siblings',
    'spouse': 'spouses',
}
GENERIC_ROLES = {
    'parent': {'father', 'mother'},
    'child': {'son', 'daughter'},
    'sibling': {'brother', 'sister'},
}
REVIEW_SCHEMA = {'data_view': {'enum': ['reviewed'], 'description': 'Default fields incorporate explicit approved structured assessments.'}, 'imported': {'type': 'object', 'required': ['sections', 'provenance'], 'description': 'Original pre-review sections and their import provenance; retained for comparison.'}, 'research_assessments': {'type': 'array', 'description': 'Approved source assessments applied to default fields, including remaining questions and superseded interpretations.'}, 'events': {'type': 'array', 'description': 'Explicit reviewed events with evidence references, roles and provenance.'}}
REVIEW_SCHEMA.update({
    'vitals': {'type': 'object', 'description': 'Resolved vital assertions. A null date/place is unresolved, not missing display data. Identity-dependent alternatives retain their own provenance and qualifiers; display_date is conditional display text, not a resolved date.'},
    'shared_relationship_assertions': {'type': 'array', 'items': {'type': 'string'}, 'description': 'Current claim IDs resolved from /assets/research/relationship-assessments.json; shared by reciprocal dossier and network views.'},
    'relationship_history': {'type': 'array', 'description': 'Earlier relationship assertions with their original claim IDs and superseded_by links. Not current relationship recommendations.'},
})


def _resolve_approved(dossier, assessments):
    approved = [a for a in assessments if a.get('subject', '').casefold() == dossier['id'].casefold()
                and a.get('status') == 'approved']
    approved.sort(key=lambda a: (a.get('reviewed', ''), a.get('id', '')))
    result = deepcopy(dossier)
    prior_identity = result.pop('identity_review', None)
    if prior_identity:
        result['name'] = prior_identity['original_name']
    if not approved and 'imported' not in dossier:
        return result
    snapshot = result.get('imported')
    if snapshot is None:
        snapshot = {'provenance': deepcopy(dossier.get('provenance', {})),
                    'sections': {k: deepcopy(dossier[k]) for k in SECTIONS if k in dossier}}
    for key in SECTIONS:
        result.pop(key, None)
        if key in snapshot['sections']:
            result[key] = deepcopy(snapshot['sections'][key])
    result.pop('research_assessments', None)
    result.pop('data_view', None)
    result.pop('imported', None)
    if not approved:
        return result
    result['imported'] = deepcopy(snapshot)
    result['data_view'] = 'reviewed'
    result['research_assessments'] = deepcopy(approved)
    for assessment in approved:
        provenance = {'assessment_id': assessment['id'],
                      'source': '/assets/research/assessments.json',
                      'reviewed': assessment.get('reviewed'),
                      'basis': assessment.get('basis')}
        if 'identity' in assessment:
            identity = assessment['identity']
            if set(identity) != {'name'} or not isinstance(identity['name'], str) or not identity['name'].strip():
                raise ValueError('Reviewed identity requires one nonempty display name')
            review = result.setdefault('identity_review', {'original_name': result.get('name'), 'provenance': []})
            review['provenance'].append(deepcopy(provenance))
            result['name'] = identity['name'].strip()
        for kind, value in assessment.get('vitals', {}).items():
            # A reviewed vital is a complete assertion, not a blend with stale import fields.
            result.setdefault('vitals', {})[kind] = deepcopy(value)
            result['vitals'][kind]['provenance'] = deepcopy(provenance)
        for kind, qualifier in assessment.get('vital_qualifications', {}).items():
            # A scoped qualification does not replace the underlying observation.
            result.setdefault('vitals', {}).setdefault(kind, {}).update(
                qualifier=qualifier, qualification_provenance=deepcopy(provenance))
        for review in assessment.get('relationships', []):
            group = review['group']
            rows = result.setdefault('relationships', {}).setdefault(group, [])
            matches = [r for r in rows if r.get('id', '').casefold() == review['target'].casefold()]
            if not matches:
                matches = [{'id': review['target'], 'relationship': group,
                            'tree_relationship': False, 'evidence_ids': []}]
                rows.extend(matches)
            for row in matches:
                for key in ('status', 'display'):
                    if key in review:
                        row[key] = review[key]
                if 'label' in review:
                    row['status_label'] = review['label']
                row['basis'] = 'research_assessment'
                row['assessment_provenance'] = deepcopy(provenance)
                for claim in result.get('claims', []):
                    if row.get('claim_id') and claim.get('id') == row['claim_id']:
                        claim['status'] = row['status']
                        claim['status_label'] = row.get('status_label', row['status'])
                        claim['assessment_provenance'] = deepcopy(provenance)
                        if 'display' in row:
                            claim['display'] = row['display']
        if 'events' in assessment:
            events = result.setdefault('events', [])
            for event in assessment['events']:
                events[:] = [e for e in events if not (event.get('evidence_id') and
                             e.get('evidence_id') == event['evidence_id'])]
                events.append({**deepcopy(event), 'provenance': deepcopy(provenance)})
    return result


def shared_relationship(profile_id, relation, assessments):
    """Resolve one explicitly assessed pair; never infer adjoining relatives."""
    pair = {profile_id.casefold(), str(relation.get('id') or '').casefold()}
    for assessment in assessments:
        if assessment.get('publication_status') != 'approved':
            continue
        if not assessment.get('assertion_id'):
            raise ValueError('Approved shared relationship lacks a stable assertion_id')
        if pair != {person.casefold() for person in assessment.get('people', [])}:
            continue
        result = {k: deepcopy(v) for k, v in assessment.items()
                  if k not in ('people', 'perspectives', 'historical_assertions')}
        result.update(next((deepcopy(v) for k, v in assessment.get('perspectives', {}).items()
                            if k.casefold() == profile_id.casefold()), {}))
        if assessment.get('assertion_id'):
            result.update(claim_id=assessment['assertion_id'], lifecycle=assessment.get('lifecycle') or 'current',
                          display=assessment.get('display') or ('hypothesis' if assessment.get('hypothesis_status') else 'current'), tree_relationship=False,
                          relationship_source='shared_research_assertion')
            # An unselected added-father hypothesis remains inspectable, but
            # must not masquerade as a current parent through stale metadata.
            # Retained attachments, genuine imported links and mothers differ.
            provenance = result.get('provenance') or assessment.get('provenance') or {}
            attachment = str(result.get('attachment_status') or '').casefold()
            roles = {str(view.get('relationship', '')).casefold()
                     for view in (assessment.get('perspectives') or {}).values()
                     if isinstance(view, dict)}
            if (result.get('working_selection') is False
                    and result.get('allow_new_relationship') is True
                    and isinstance(provenance, dict)
                    and provenance.get('new_father_attachment') is True
                    and attachment not in {'attached', 'retained'}
                    and relation.get('tree_relationship') is not True
                    and 'father' in roles):
                result.update(lifecycle='alternative', display='alternative',
                              hypothesis_status='unselected')
            role = result.get('relationship', 'relationship')
            # Shared vocabulary: tools/evidence_labels.py.
            if role.casefold() in evidence_labels.ROLE_NOUNS:
                default_label = evidence_labels.relationship_label(result['status'], role)
            else:
                default_label = evidence_labels.label(result['status']) + ' ' + role
            result.setdefault('status_label', default_label)
            result['assessment_source'] = '/assets/research/relationship-assessments.json'
            result['record_source'] = '/assets/research/canonical-records.json'
            result['historical_claim_ids'] = [h['claim_id'] for h in assessment.get('historical_assertions', [])
                                               if h['profile_id'].casefold() == profile_id.casefold()]
        return result
    return None


def _sync_presentation(result):
    # These are derived mirrors of research facts, never decision inputs.
    for rows in result.get('relationships', {}).values():
        for row in rows:
            if str(row.get('id', '')).startswith('record-'):
                row['wikitree_url'] = None
    for group in ('parents', 'spouses'):
        for row in result.get('relationships', {}).get(group, []):
            row['probability'] = probability_for_relationship(row, result.get('id'))
    if 'presentation' in result:
        result['presentation']['vitals'] = deepcopy(result.get('vitals', {}))
        result['presentation']['relationships'] = deepcopy(result.get('relationships', {}))
    return result


def _restore_historical_import(dossier):
    """Retain earlier claim provenance after a live tree link is changed."""
    if not HISTORY_SEED.exists():
        return dossier
    seed = json.loads(HISTORY_SEED.read_text()).get('profiles', {}).get(dossier['id'])
    if not seed:
        return dossier
    dossier = deepcopy(dossier)
    sections = dossier.get('imported', {}).get('sections', dossier)
    claims = sections.setdefault('claims', [])
    known = {claim.get('id') for claim in claims}
    claims.extend(deepcopy(claim) for claim in seed.get('claims', []) if claim.get('id') not in known)
    evidence = dossier.setdefault('evidence', [])  # not a snapshot section
    known = {item.get('id') for item in evidence}
    evidence.extend(deepcopy(item) for item in seed.get('evidence', []) if item.get('id') not in known)
    for group, rows in seed.get('relationships', {}).items():
        current = sections.setdefault('relationships', {}).setdefault(group, [])
        ids = {row.get('claim_id') for row in current}
        current.extend(deepcopy(row) for row in rows if row.get('claim_id') not in ids)
    return dossier


def resolve(dossier, assessments, shared_assessments=()):
    # A later source refresh can add evidence and its original occurrence claim
    # after an import snapshot was saved. Retain the pair before either person
    # or shared assessments restore that snapshot.
    if dossier.get('imported'):
        referenced = {cid for item in dossier.get('evidence', []) for cid in item.get('claim_ids', [])}
        retained = {claim['id'] for claim in dossier['imported']['sections'].get('claims', [])}
        additions = [deepcopy(claim) for claim in dossier.get('claims', [])
                     if claim['id'] in referenced and claim['id'] not in retained]
        if additions:
            dossier = deepcopy(dossier)
            dossier['imported']['sections'].setdefault('claims', []).extend(additions)
    dossier = _restore_historical_import(dossier)
    for assessment in shared_assessments:
        if assessment.get('publication_status') == 'approved' and not assessment.get('assertion_id'):
            raise ValueError('Approved shared relationship lacks a stable assertion_id')
    result = _resolve_approved(dossier, assessments)
    result.pop('relationship_history', None)
    result.pop('shared_relationship_assertions', None)
    active = [a for a in shared_assessments if a.get('assertion_id')
              and a.get('publication_status') == 'approved'
              and dossier['id'].casefold() in {p.casefold() for p in a['people']}]
    if not active:
        return _sync_presentation(result)
    result.setdefault('imported', deepcopy(dossier.get('imported') or {
        'provenance': dossier.get('provenance', {}),
        'sections': {k: dossier[k] for k in SECTIONS if k in dossier}}))
    result['data_view'] = 'reviewed'
    result.setdefault('research_assessments', [])
    result['shared_relationship_assertions'] = [a['assertion_id'] for a in active]
    history = result['relationship_history'] = []
    for assessment in active:
        aid = assessment['assertion_id']
        claims = result.setdefault('claims', [])
        previous_ids = []
        # A superseded approved assessment can refer to a claim that was
        # introduced during an earlier publication pass and is absent from a
        # refreshed imported snapshot. Retain a compact historical claim so
        # every approved assertion remains auditable in the full dossier.
        if (assessment.get('lifecycle') == 'superseded'
                and assessment.get('display') == 'historical'
                and not any(c.get('id') == aid for c in claims)):
            perspective = next((row for profile, row in (assessment.get('perspectives') or {}).items()
                                if profile.casefold() == dossier['id'].casefold()), {})
            claims.append({
                'id': aid,
                'type': 'relationship_hypothesis' if assessment.get('hypothesis_status') else 'assessed_relationship',
                'subject_ids': assessment.get('people', []),
                'relationship': perspective.get('relationship') or assessment.get('relation_type'),
                'status': assessment.get('status'),
                'status_label': assessment.get('status_label', assessment.get('status')),
                'reason': perspective.get('reason') or assessment.get('reason') or assessment.get('basis', ''),
                'basis': assessment.get('basis', ''),
                'source_ids': assessment.get('source_ids', []),
                'claim': assessment.get('claim') or assessment.get('reason') or assessment.get('basis', ''),
                'notes': perspective.get('reason') or assessment.get('reason') or assessment.get('basis', ''),
                'assessment_date': assessment.get('assessment_date'),
                'assessment_history': assessment.get('assessment_history', []),
                'provenance': assessment.get('provenance', {}),
                'perspective_id': dossier['id'],
                'evidence_ids': [],
                'lifecycle': 'historical',
                'display': 'historical',
                'historical_claim_ids': [],
            })
        for previous in assessment.get('historical_assertions', []):
            if previous['profile_id'].casefold() != dossier['id'].casefold():
                continue
            previous_ids.append(previous['claim_id'])
            for claim in claims:
                if claim['id'] == previous['claim_id']:
                    # Keep the exact original wording/evidence in the import snapshot
                    # and this historical assertion. Retire only its stated scope.
                    claim.update(lifecycle='historical', status='superseded',
                                 status_label=previous['label'], superseded_by=aid,
                                 supersession_scope=previous['scope'])
        if assessment.get('lifecycle') == 'superseded' and assessment.get('display') == 'historical':
            # A retired research-only assertion can outlive its draft. Keep
            # its evidence in history without requiring a current edge or URL.
            others = [person for person in assessment['people'] if person.casefold() != dossier['id'].casefold()]
            if len(others) != 1:
                raise ValueError(f"Shared assertion {aid} must identify one relative")
            other = others[0]
            archived = shared_relationship(dossier['id'], {'id': other}, [assessment])
            archived.update(id=other, name=assessment.get('profile_names', {}).get(other, other))
            history.append(archived)
            for rows in result.get('relationships', {}).values():
                rows[:] = [row for row in rows if not (row.get('claim_id') == aid
                                                       and row.get('tree_relationship') is False)]
            for claim in claims:
                if claim.get('id') == aid:
                    claim.update(lifecycle='historical', status='superseded')
            continue
        correction = (assessment.get('role_correction') or {}).get(dossier['id'])
        prior_roles = set(correction.get('from', ())) if correction else set()
        found = False
        for group, rows in result.get('relationships', {}).items():
            for index, row in enumerate(rows):
                resolved = shared_relationship(dossier['id'], row, [assessment])
                if not resolved:
                    continue
                existing_role = row.get('relationship')
                asserted_role = resolved.get('relationship')
                role_matches = (not existing_role or existing_role == asserted_role
                                or existing_role in GENERIC_ROLES.get(asserted_role, ())
                                or asserted_role in GENERIC_ROLES.get(existing_role, ()))
                if existing_role not in prior_roles and (group != FAMILY_GROUPS.get(asserted_role) or not role_matches):
                    continue
                historical = deepcopy(row)
                historical.update(lifecycle='historical', superseded_by=aid)
                if historical.get('claim_id') in previous_ids:
                    historical.update(status='superseded', status_label='Historical attachment; not established')
                history.append(historical)
                old_id = row.get('claim_id')
                if old_id and old_id != aid and old_id not in previous_ids:
                    previous_ids.append(old_id)
                    for old_claim in claims:
                        if old_claim.get('id') == old_id:
                            old_claim.update(lifecycle='historical', superseded_by=aid,
                                             supersession_scope='The previous relationship assessment is replaced by the reviewed record basis; this does not reject the relationship.')
                # Do not carry the earlier assessment's evidence or verdict into
                # the new assertion merely because it references the same person.
                clean = {k: deepcopy(row[k]) for k in ('id', 'name', 'url', 'json_url', 'network_url', 'wikitree_url') if k in row}
                resolved['historical_claim_ids'] = list(previous_ids)
                rows[index] = {**clean, **resolved}
                current = rows[index]
                found = True
        if not found:
            # Explicit reviewed record kinship can be absent from WikiTree's
            # parent-derived family links. Publish it as a research edge,
            # preserving the unmodified imported tree underneath.
            if not assessment.get('allow_new_relationship'):
                # The approved assertion can be absent from the imported tree
                # row: a merged/retired relative ID, or a research-only
                # possibility assessed against a profile that carries no
                # matching imported relation. Keep the assertion listed in
                # shared_relationship_assertions without inventing a
                # relationship row or aborting the whole catalogue build.
                continue
            others = [person for person in assessment['people']
                      if person.casefold() != dossier['id'].casefold()]
            if len(others) != 1:
                raise ValueError(f"Shared assertion {aid} must identify one relative")
            other = others[0]
            current = shared_relationship(dossier['id'], {'id': other}, [assessment])
            group = FAMILY_GROUPS.get(current.get('relationship'))
            if not group or not assessment.get('source_ids'):
                raise ValueError(f"Shared assertion {aid} needs a supported family role and sources")
            current.update(id=other, name=assessment.get('profile_names', {}).get(other, other),
                           url=f'/people/{other.lower()}.html',
                           wikitree_url=None if other.startswith('record-') else f'https://www.wikitree.com/wiki/{other}')
            relative_urls = (assessment.get('profile_urls') or {}).get(other)
            if relative_urls is not None:
                if not valid_account_url(relative_urls.get('url', '')):
                    raise ValueError(f'Shared assertion {aid} has an invalid documentary account URL')
                current.update(url=relative_urls['url'], wikitree_url=None)
            result.setdefault('relationships', {}).setdefault(group, []).append(current)
        if correction:
            role = current.get('relationship')
            if correction.get('to') != role or role not in FAMILY_GROUPS or not assessment.get('source_ids'):
                raise ValueError(f'Role correction {aid} needs a supported destination role')
            # One reviewed pair may replace both a mistaken parent row and an
            # ungraded sibling row. Preserve both in history, publish one row
            # in the group matching the explicitly corrected relationship.
            for rows in result['relationships'].values():
                rows[:] = [row for row in rows if not (
                    row.get('claim_id') in previous_ids or row.get('claim_id') == aid
                    or (row.get('relationship') in prior_roles
                        and row.get('id') == current.get('id')))]
            result['relationships'].setdefault(FAMILY_GROUPS[role], []).append(current)
        # Status, role, interpretation and citations come from the same reviewed
        # pair and its explicit viewing-person perspective, not a UI override.
        claim = {k: deepcopy(current[k]) for k in (
            'status', 'status_label', 'relationship', 'reason', 'basis', 'source_ids',
            'hypothesis_status', 'limitations', 'identity_scope', 'analysis_links',
            'provenance', 'research_basis', 'assessment_date', 'assessment_source', 'record_source') if k in current}
        claim.update(id=aid, type='relationship_hypothesis' if assessment.get('hypothesis_status') else 'assessed_relationship',
                     subject_ids=assessment['people'], perspective_id=dossier['id'],
                     claim=assessment.get('claim') or current['reason'],
                     notes=current['reason'], lifecycle=current.get('lifecycle') or 'current', historical_claim_ids=previous_ids)
        claim['evidence_ids'] = []  # source_ids identify canonical records, not imported evidence items.
        claims[:] = [c for c in claims if c.get('id') != aid]
        claims.append(claim)
    return _sync_presentation(result)


def observed_attachment_history(assertions, observations):
    """Keep old parent assessments in history when a newer public tree changes.

    An external attachment change is not evidence for changing the assessment
    itself or for claiming a newly attached person as the documented parent.
    """
    current = observations.get('profiles') or {}
    redirects = normalized_profile_redirects(observations.get('redirects') or {})
    projected = []
    for assertion in assertions:
        people = assertion.get('people') or []
        roles = assertion.get('perspectives') or {}
        children = [(p, (roles.get(p) or {}).get('relationship')) for p in people]
        children = [(p, role) for p, role in children if role in ('father', 'mother')]
        if (assertion.get('publication_status') != 'approved' or len(people) != 2
                or len(children) != 1 or assertion.get('allow_new_relationship')
                or assertion.get('lifecycle') == 'superseded'):
            projected.append(assertion)
            continue
        child, role = children[0]
        parent = next(p for p in people if p != child)
        observed_child = current.get(redirects.get(child, child)) or {}
        observed_parent = current.get(redirects.get(parent, parent)) or {}
        revision = str(observed_child.get('Touched') or '')[:8]
        assessed = str(assertion.get('assessment_date') or '').replace('-', '')[:8]
        field = role.title()
        if (not assessed.isdigit() or not revision.isdigit() or revision <= assessed
                or min(int(observed_child.get('Privacy') or 0), int(observed_parent.get('Privacy') or 0)) < 50
                or field not in observed_child or not observed_parent.get('Id')
                or (child not in redirects and parent not in redirects
                    and str(observed_child[field]) == str(observed_parent['Id']))):
            projected.append(assertion)
            continue
        provenance = assertion.get('provenance') or {}
        if not isinstance(provenance, dict):
            provenance = {'original': provenance}
        projected.append(dict(assertion, lifecycle='superseded', display='historical',
                              working_selection=False, provenance={
                                  **provenance,
                                  'wikitree_attachment_supersession': {
                                      'revision': revision,
                                      'reason': 'A later public WikiTree snapshot no longer uses this exact attachment.',
                                      'previous_assessment_retained': True,
                                  },
                              }))
    return projected


def resolve_index_row(row, reviewed):
    row = deepcopy(imported_row(row))
    dossier = reviewed.get(row.get('id', '').casefold())
    if not dossier:
        return row
    original = deepcopy(row)
    row['data_view'] = 'reviewed'
    row['assessment_provenance'] = [a['id'] for a in dossier['research_assessments']]
    if dossier.get('identity_review'):
        row['name'] = dossier['name']
    for assessment in dossier['research_assessments']:
        for kind, vital in assessment.get('vitals', {}).items():
            row[kind + '_place'] = vital.get('place')
            row[kind + '_status'] = vital.get('status')
            date = str(vital.get('date', ''))
            row[kind + '_year'] = int(date[:4]) if len(date) >= 4 and date[:4].isdigit() else None
    row['reviewed_relationships'] = deepcopy(dossier['relationships'])
    row['reviewed_vitals'] = deepcopy(dossier.get('vitals', {}))
    if any(r.get('group') == 'parents' for a in dossier['research_assessments']
           for r in a.get('relationships', [])):
        parents = [r for r in dossier['relationships'].get('parents', [])
                   if r.get('status') in ('proved', 'strongly_supported')
                   and r.get('display') != 'alternative']
        row['parent_ids'] = [r['id'] for r in parents]
        row['parent_names'] = [r.get('name', r['id']) for r in parents]
        for role in ('father', 'mother'):
            row[role + '_id'] = next((r['id'] for r in parents if r.get('relationship') == role), None)
    # Keep only what the review replaced: enough to restore the imported row.
    row['imported'] = imported_changes(original, row)
    return row


def project_catalogue_vitals(rows, assessments):
    """Project explicitly approved date/location fields; retain reversible imports."""
    allowed = {'name','birth','birth_note','birth_year','birth_location','birth_location_note',
               'death','death_year','death_location','date_years','regions','locations',
               'location_aliases','location_groups','estimated_location','missing_vital_location','field_statuses'}
    for row in rows:
        prior = row.pop('vital_review', {})
        for key, original in prior.get('original_fields', {}).items():
            if original['present']: row[key] = deepcopy(original['value'])
            else: row.pop(key, None)
        ids = {str(i).casefold() for i in
               [row.get('id'), row.get('catalogue_id'), *(row.get('profile_ids') or [])] if i}
        reviews = [a for a in assessments if a.get('status') == 'approved'
                   and str(a.get('subject', '')).casefold() in ids and a.get('catalogue_projection')]
        originals = {}
        for review in reviews:
            projection = review['catalogue_projection']
            if set(projection) - allowed:
                raise ValueError('Catalogue vital projection contains non-vital fields')
            for key, value in projection.items():
                originals.setdefault(key, {'present': key in row, 'value': deepcopy(row.get(key))})
                if key in {'birth_location', 'death_location'} and isinstance(value, str) and value.strip().casefold() == 'unknown':
                    value = ''
                row[key] = deepcopy(value)
        if reviews:
            row['vital_review'] = {'assessment_ids': [a['id'] for a in reviews], 'original_fields': originals}
    return rows


def _branch_membership_counts(rows):
    return Counter(root['id'] for row in rows if (root := row.get('family_root')))


def project_catalogue_parents(rows, reviewed, *, select_row=None):
    """Project assessed parents for selected rows; count branches across the whole catalogue."""
    fields = ('father', 'mother', 'missing_father', 'missing_mother', 'family_root', 'family_roots')
    prior_counts = _branch_membership_counts(rows) if select_row is not None else None
    for row in rows:
        if select_row is not None and not select_row(row):
            continue
        prior = row.pop('parent_review', {})
        for key, original in prior.get('original_fields', {}).items():
            if original['present']:
                row[key] = deepcopy(original['value'])
            else:
                row.pop(key, None)
        dossier = reviewed.get(str(row.get('id', '')).casefold())
        if not dossier:
            continue
        originals = {key: {'present': key in row, 'value': deepcopy(row.get(key))}
                     for key in fields}
        for role in ('father', 'mother'):
            parents = []
            for relation in dossier.get('relationships', {}).get('parents', []):
                if (relation.get('relationship') != role
                        or relation.get('lifecycle') not in (None, 'current')
                        or relation.get('display') in ('alternative', 'historical', 'superseded')
                        or relation.get('status') in ('rejected', 'superseded', 'contradicted')
                        or relation.get('publication_status') in ('withheld', 'blocked', 'rejected')):
                    continue
                item = {key: deepcopy(relation[key]) for key in
                        ('id', 'name', 'url', 'wikitree_url', 'withheld', 'outside_export')
                        if key in relation}
                status = relation.get('status')
                assessed = status not in (None, '', 'unknown', 'unmarked')
                item['certainty'] = status if assessed else relation.get('tree_status') or 'unmarked'
                item['certainty_label'] = (relation.get('status_label') if assessed
                    else relation.get('tree_status_label')) or item['certainty'].replace('_', ' ')
                item['probability'] = probability_for_relationship(relation, row.get('id'))
                parents.append(item)
            row[role] = parents
            row['missing_' + role] = not parents
        row['parent_review'] = {'original_fields': originals}
        # The exported roots remain historical leads, but a removed father
        # cannot continue assigning the subject to a current paternal branch.
        if ('family_root' in row and not any(
                parent.get('id') and not parent.get('outside_export')
                for parent in row.get('father', []))):
            row['family_root'] = None
    counts = _branch_membership_counts(rows)
    for row in rows:
        primary = row.get('family_root')
        if (select_row is not None and not select_row(row)
                and (not primary or counts[primary['id']] == prior_counts[primary['id']])):
            continue
        for root in row.get('family_roots', []):
            root['catalogued_members'] = counts.get(root['id'], 0) if primary and primary['id'] == root['id'] else 0
        if primary and 'catalogued_members' in primary:
            primary['catalogued_members'] = counts[primary['id']]
    return rows


def project_catalogue_spouses(rows, reviewed):
    """Keep proposed couples visible in catalogue cells, retaining captured partners."""
    for row in rows:
        identifiers = row.get('profile_ids') or [row.get('id') or row.get('catalogue_id', '')]
        dossier = next((reviewed[i.casefold()] for i in identifiers if i.casefold() in reviewed), {})
        proposals = [r for r in dossier.get('relationships', {}).get('spouses', [])
                     if r.get('relationship_source') == 'shared_research_assertion'
                     and r.get('allow_new_relationship') and not r.get('withheld')
                     and r.get('display') not in {'alternative', 'historical', 'superseded'}
                     and r.get('lifecycle') not in {'alternative', 'historical', 'superseded'}
                     and r.get('status') not in {'excluded', 'rejected', 'non-biological'}]
        prior = row.get('spouse_review')
        if not proposals and not prior:
            continue
        originals = deepcopy(prior['original_fields'] if prior else row.get('spouses', []))
        if not proposals:
            row['spouses'] = originals
            row.pop('spouse_review', None)
            continue
        partners = {r['id']: r for r in originals if r.get('id')}
        for proposal in proposals:
            ident = proposal['id']
            partners[ident] = {**partners.get(ident, {}), **{
                key: deepcopy(proposal[key]) for key in (
                    'id', 'name', 'url', 'wikitree_url', 'status', 'probability',
                    'record_scope', 'claim_id', 'relationship_source', 'source_ids')
                if key in proposal}}
            partners[ident]['certainty'] = proposal.get('status') or 'unmarked'
            partners[ident]['certainty_label'] = (proposal.get('status_label')
                or partners[ident]['certainty'].replace('_', ' '))
        row['spouses'] = list(partners.values())
        row['spouse_review'] = {'original_fields': originals}
    return rows


def _export_projection(dossier):
    """Keep only dossier fields consumed by downstream export projections."""
    projection = {
        key: dossier[key] for key in (
            'id', 'name', 'identity_review', 'relationships', 'vitals',
            'shared_relationship_assertions', 'relationship_history',
        ) if key in dossier
    }
    # Index and atlas projections need only these assessment fields; the full
    # basis, evidence and imported snapshots remain in the on-disk dossier.
    if 'research_assessments' in dossier:
        projection['research_assessments'] = [
            {key: assessment[key] for key in ('id', 'status', 'vitals', 'relationships') if key in assessment}
            for assessment in dossier['research_assessments']
        ]
    # Network export keeps only claims it actually emits: assertions named by
    # the shared relationship list/history, plus claims explicitly superseded
    # by one of those assertions.
    assertion_ids = set(dossier.get('shared_relationship_assertions', []))
    history = dossier.get('relationship_history', [])
    assertion_ids.update(row.get('claim_id') for row in history if row.get('claim_id'))
    if assertion_ids:
        projection['claims'] = [
            claim for claim in dossier.get('claims', [])
            if claim.get('id') in assertion_ids or claim.get('superseded_by') in assertion_ids
        ]
    return projection


def project_network(network, dossier):
    """Apply reviewed public relationships while retaining the imported network."""
    result = deepcopy(network.get('imported', network))
    if dossier is None:
        return result
    result['imported'] = deepcopy(result)
    result['data_view'] = 'reviewed'
    if dossier.get('identity_review'):
        result['person']['name'] = dossier['name']
    result['relationships'] = [deepcopy(row) for rows in dossier['relationships'].values() for row in rows]
    result['vitals'] = deepcopy(dossier.get('vitals', {}))
    result['assessment_provenance'] = [a['id'] for a in dossier['research_assessments']]
    if dossier.get('shared_relationship_assertions'):
        result['shared_relationship_assertions'] = deepcopy(dossier['shared_relationship_assertions'])
        result['relationship_history'] = deepcopy(dossier['relationship_history'])
        ids = set(result['shared_relationship_assertions']) | {row.get('claim_id') for row in result['relationship_history']}
        result['claims'] = [deepcopy(claim) for claim in dossier.get('claims', [])
                            if claim.get('id') in ids or claim.get('superseded_by') in ids]
    return result


def merge_maintained_assessments(registry, maintained):
    """Replace the durable register's own rows; retain unrelated publications."""
    source = {row['id']: deepcopy(row) for row in maintained}
    if len(source) != len(maintained) or any(not key or not row.get('subject') for key, row in source.items()):
        raise ValueError('Maintained assessments need unique IDs and subjects')
    result = deepcopy(registry)
    previous = set(registry.get('maintained_assessment_ids', []))
    rows = []
    for row in registry.get('assessments', []):
        if row['id'] in source:
            rows.append(source.pop(row['id']))
        elif row['id'] not in previous:
            rows.append(deepcopy(row))
    rows.extend(source.values())
    result['assessments'] = rows
    result['maintained_assessment_ids'] = [row['id'] for row in maintained]
    return result


def repair_external_family_links(dossier, root, *, merged_names=None):
    """Resolve missing names for verified merges and link relatives without a local page."""
    for rows in dossier.get('relationships', {}).values():
        for relative in rows:
            pid = relative.get('id')
            if not isinstance(pid, str) or not pid:
                continue
            local = f'/people/{pid.lower()}.html'
            external = f'https://www.wikitree.com/wiki/{pid}'
            # Keep the original capture intact. Only replace the old
            # placeholder in displayed family rows with the same surname.
            if (merged_names and pid in merged_names and not relative.get('withheld')
                    and relative.get('name') == 'Unknown ' + merged_names[pid][1]
                    and (root / local.lstrip('/')).is_file()):
                relative['name'] = ' '.join(merged_names[pid])
            if (pid and not pid.startswith('record-')
                    and relative.get('url') == local
                    and relative.get('wikitree_url') == external
                    and not (root / local.lstrip('/')).is_file()):
                relative['url'] = external
    if 'presentation' in dossier:
        dossier['presentation']['relationships'] = deepcopy(dossier.get('relationships', {}))


def publish(root=ROOT / 'www', profile_ids=None):
    """Resolve dossiers; with ``profile_ids``, restrict derived writes to them."""
    def aliases(row, *extra):
        values = [row.get(key) for key in ('id', 'catalogue_id', 'slug')]
        values.extend(row.get('profile_ids') or [])
        return {str(value).casefold() for value in [*values, *extra] if value}

    requested = None if profile_ids is None else {str(value).casefold() for value in profile_ids}
    if requested is not None and (not requested or '' in requested):
        raise ValueError('Requested profile IDs must be non-empty')
    # Exact canonical IDs need only their own files. Preserve the broader
    # lookup for aliases and redirect IDs whose canonical filename differs.
    direct = ([root / 'people' / (ident + '.json') for ident in sorted(requested)]
              if requested is not None and all(ident.isascii() and ident.replace('-', '').isalnum()
                                                for ident in requested) else [])
    direct_rows = [json.loads(path.read_text()) for path in direct if path.is_file()]
    direct_keys = {key for path, row in zip(direct, direct_rows)
                   if not row.get('redirect_to') for key in aliases(row, path.stem)} if len(direct_rows) == len(direct) else set()
    dossier_paths = (direct if requested is not None and requested <= direct_keys
                     else sorted((root / 'people').glob('*.json')))
    selected_keys = set()
    selected_paths = set(dossier_paths) if requested is None else set()
    if requested is not None:
        for candidate in dossier_paths:
            if candidate.name.endswith('.network.json'):
                continue
            item = json.loads(candidate.read_text())
            identities = aliases(item, candidate.stem)
            if not item.get('redirect_to') and requested.intersection(identities):
                selected_paths.add(candidate)
                selected_keys.update(identities)
        if requested - selected_keys:
            raise ValueError('Requested profile IDs not found: ' + ', '.join(sorted(requested - selected_keys)))

    def selected_rows(row):
        return bool(aliases(row) & selected_keys)

    path = root / 'assets/research/assessments.json'
    maintained_path = ROOT / 'research/vital_assessments.json'
    has_maintained_source = root.resolve() == (ROOT / 'www').resolve() and maintained_path.exists()
    registry = (json.loads(path.read_text()) if path.exists() or not has_maintained_source
                else {'schema_version': 1, 'assessments': []})
    if has_maintained_source:
        merged = merge_maintained_assessments(registry, json.loads(maintained_path.read_text())['assessments'])
        if merged != registry:
            registry = merged
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + '\n')
    try:
        from documentary_ancestry import vital_assessments
    except ModuleNotFoundError:
        from tools.documentary_ancestry import vital_assessments
    chronology_path = root / 'data/ancestry-documentary-people.json'
    if root.resolve() == (ROOT / 'www').resolve():
        chronology_path.write_text((ROOT / 'research/ancestry-connections/documentary-people.json').read_text())
    assessments = [a for a in registry.get('assessments', []) if a.get('derived_from') != 'documentary_chronology']
    assessments += vital_assessments(chronology_path)
    if assessments != registry.get('assessments', []):
        registry['assessments'] = assessments
        path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + '\n')
    search_path = root / 'data/catalogue-search-index.json'
    if search_path.exists():
        search = json.loads(search_path.read_text())
        prior_search = deepcopy(search)
        vital_rows = search if requested is None else [row for row in search
                                                       if selected_rows(row)]
        project_catalogue_vitals(vital_rows, assessments)
    shared_path = root / 'assets/research/relationship-assessments.json'
    merged_names = {}
    if root.resolve() == (ROOT / 'www').resolve():
        shared_source = (ROOT / 'research/relationship_assessments.json').read_text()
        if WIKITREE_LIVE_OVERRIDES.is_file():
            observations = json.loads(WIKITREE_LIVE_OVERRIDES.read_text())
            for pid in set(observations.get('redirects', {}).values()):
                profile = observations.get('profiles', {}).get(pid, {})
                first = profile.get('FirstName')
                last = profile.get('LastNameAtBirth')
                if (profile.get('Name') == pid and str(profile.get('Privacy')) == '60'
                        and not profile.get('IsLiving') and first and last and first.casefold() != 'unknown'):
                    merged_names[pid] = (first, last)
            shared = observed_attachment_history(json.loads(shared_source), observations)
            shared_source = json.dumps(shared, ensure_ascii=False, indent=2) + '\n'
        atomic_write_text(shared_path, shared_source)
        (root / 'assets/research/canonical-records.json').write_text((ROOT / 'research/canonical_records.json').read_text())
        (root / 'assets/research/relationship-probabilities.json').write_text((ROOT / 'research/relationship_probability_estimates.json').read_text())
    shared = json.loads(shared_path.read_text()) if shared_path.exists() else []
    changed = 0
    reviewed = {}
    resolved_dossiers = {}
    for path in dossier_paths:
        if path not in selected_paths:
            continue
        if path.name.endswith('.network.json') or path.name == 'catalogue-atlas.json':
            continue
        original = json.loads(path.read_text())
        # Retired record subjects carry the canonical person's ID but only a
        # redirect, not that person's complete family. Resolve the real dossier.
        if original.get('redirect_to'):
            continue
        resolved = resolve(original, assessments, shared)
        repair_external_family_links(resolved, root, merged_names=merged_names)
        keys = aliases(original, path.stem) if requested is not None else {resolved['id'].casefold()}
        projected = _export_projection(resolved)
        resolved_dossiers.update({key: projected for key in keys})
        # A superseded record subject's redirect stub carries the id of the
        # person it now points to; only that person's own dossier feeds the
        # network and index projections.
        if resolved.get('data_view') == 'reviewed' and not resolved.get('redirect_to'):
            reviewed.update({key: projected for key in keys})
        if resolved != original:
            path.write_text(json.dumps(resolved, ensure_ascii=False, separators=(',', ':')) + '\n')
            changed += 1
    # The atlas person panel reads this derived model, rather than the dossier.
    # Project reviewed vitals and the resolved family; retain other model fields.
    for path in sorted((root / 'assets/research/people').glob('*.json')):
        model = json.loads(path.read_text())
        dossier = resolved_dossiers.get(str(model.get('id', path.stem)).casefold())
        if not dossier:
            continue
        kinds = {kind for assessment in dossier.get('research_assessments', [])
                 if assessment.get('status') == 'approved'
                 for kind in assessment.get('vitals', {})}
        kinds.update(kind for kind, vital in model.get('vitals', {}).items()
                     if isinstance(vital.get('provenance'), dict)
                     and vital['provenance'].get('assessment_id'))
        before = deepcopy(model)
        if 'relationships' in dossier:
            # A moved or withdrawn assertion must not survive in this cache
            # after it has disappeared from the canonical person's account.
            model['relationships'] = deepcopy(dossier['relationships'])
        for kind in kinds:
            if kind in dossier.get('vitals', {}):
                model.setdefault('vitals', {})[kind] = deepcopy(dossier['vitals'][kind])
            else:
                model.get('vitals', {}).pop(kind, None)
        if model != before:
            path.write_text(json.dumps(model, ensure_ascii=False, separators=(',', ':')) + '\n')
    for path in [root / 'data/people-index.json', root / 'data/people-index.js',
                 *sorted((root / 'data/resolve').glob('*.json'))]:
        if not path.exists():
            continue
        raw = path.read_text()
        prefix = raw.split('=', 1)[0] + '=' if path.suffix == '.js' else ''
        payload = json.loads(raw[len(prefix):].strip().rstrip(';'))
        before = deepcopy(payload)
        if isinstance(payload, list):
            payload = [resolve_index_row(row, reviewed) if requested is None or selected_rows(row) else row
                       for row in payload]
            if requested is None:
                project_catalogue_spouses(payload, reviewed)
            else:
                project_catalogue_spouses([row for row in payload if selected_rows(row)], reviewed)
            if path.name == 'people-index.json':
                payload = ([compact_resolver_row(row) for row in payload] if requested is None else
                           [compact_resolver_row(row) if selected_rows(row) else row for row in payload])
        elif 'candidates' in payload:
            payload['candidates'] = [resolve_index_row(row, reviewed) if requested is None or selected_rows(row) else row
                                     for row in payload['candidates']]
        if payload != before:
            atomic_write_text(path, prefix + json.dumps(payload, ensure_ascii=False, separators=(',', ':')) + (';\n' if prefix else '\n'))
    # Retained exports may use alias or unrelated filenames. A single bounded
    # scan preserves identity-based selection for every network representation.
    for path in sorted((root / 'people').glob('*.network.json')):
        before = json.loads(path.read_text())
        if requested is not None:
            if not selected_rows(before.get('person', {})):
                continue
        imported = before.get('imported', before)
        dossier = reviewed.get(imported.get('person', {}).get('id', '').casefold())
        network = project_network(before, dossier)
        if network != before:
            path.write_text(json.dumps(network, ensure_ascii=False, separators=(',', ':')) + '\n')
    schema_path = root / 'data/schema/person.schema.json'
    if schema_path.exists():
        schema = json.loads(schema_path.read_text())
        before = deepcopy(schema)
        schema.setdefault('properties', {}).update(REVIEW_SCHEMA)
        if schema != before:
            schema_path.write_text(json.dumps(schema, indent=2) + '\n')
    if search_path.exists():
        if requested is None:
            project_catalogue_parents(search, reviewed)
            project_catalogue_spouses(search, reviewed)
        else:
            targeted = [row for row in search if selected_rows(row)]
            project_catalogue_parents(search, reviewed, select_row=selected_rows)
            project_catalogue_spouses(targeted, reviewed)
        for row in search:
            if requested is not None and not selected_rows(row):
                continue
            for role in ('father', 'mother'):
                for parent in row.get(role, []):
                    if not row.get('parent_review'):
                        parent['probability'] = probability_for_relationship(
                            {'tree_status': parent.get('certainty'), 'data_status': parent.get('data_status'),
                             'withheld': parent.get('withheld')}, row.get('id'), parent.get('id'), role)
        if search != prior_search:
            packed = json.dumps(search, ensure_ascii=False, separators=(',', ':'))
            search_path.write_text(packed + '\n')
            (root / 'data/people-index.js').write_text('window.glasgowPeopleIndex=' + packed + ';\n')
            if root.resolve() == (ROOT / 'www').resolve():
                try:
                    from catalogue_search_index import refresh as refresh_browser_index
                except ModuleNotFoundError:
                    from tools.catalogue_search_index import refresh as refresh_browser_index
                refresh_browser_index(root)
    people_path = root / 'data/people.json'
    if people_path.exists():
        people = json.loads(people_path.read_text())
        before = deepcopy(people)
        vital_rows = people['people'] if requested is None else [row for row in people['people']
                                                                 if selected_rows(row)]
        project_catalogue_vitals(vital_rows, assessments)
        if requested is None:
            project_catalogue_spouses(people['people'], reviewed)
        else:
            project_catalogue_spouses([row for row in people['people'] if selected_rows(row)], reviewed)
        if people != before:
            people_path.write_text(json.dumps(people, ensure_ascii=False, separators=(',', ':')) + '\n')
    return changed


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--www', type=Path, default=ROOT / 'www')
    parser.add_argument('--id', dest='profile_ids', action='append',
                        help='Resolve only this profile/dossier ID; repeat for several')
    args = parser.parse_args()
    print(f'Resolved dossiers updated: {publish(args.www, args.profile_ids)}')
