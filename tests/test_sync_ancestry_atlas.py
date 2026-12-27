import unittest
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.approved_restorations import documentary_renderer
from tools.sync_ancestry_atlas import overlay_model


class AtlasWorkingTests(unittest.TestCase):
    def _routine_scope_models(self):
        old = {
            'meta': {'publicFamilyScopeIds': ['Routine-1'],
                     'publicFamilySyncIds': ['Routine-1'],
                     'publicFamilyNewIds': ['Routine-1']},
            'people': [
                {'id': '@group', 'kind': 'group'},
                {'id': 'Keep-1', 'kind': 'person', 'name': 'Approved account'},
                {'id': 'Routine-1', 'kind': 'person', 'name': 'Routine person',
                 'year': 1740, 'parents': [], 'partners': [], 'childrenRecorded': [],
                 'edge': {'parent': '@group', 'type': 'group', 'semantic': 'collection'}}],
            'landmarks': ['Routine-1', 'Keep-1'],
            'sections': [{'id': 'Routine-1'}, {'id': 'Keep-1'}],
            'dna': [{'id': 'Keep-1', 'approved': True}],
        }
        fresh = deepcopy(old)
        fresh['people'] = [p for p in fresh['people'] if p['id'] != 'Routine-1']
        fresh['landmarks'] = ['Keep-1']
        fresh['sections'] = [{'id': 'Keep-1'}]
        fresh['meta'].update(date='2026-11-15', publicFamilyScopeIds=[],
                             publicFamilySyncIds=[], publicFamilyNewIds=[],
                             publicFamilyCutoff=1850)
        return old, fresh

    def _write_routine_dossier(self, directory, latest=1862, birth=None):
        root = Path(directory)
        (root / 'people').mkdir(exist_ok=True)
        (root / 'people/routine-1.json').write_text(json.dumps({
            'id': 'Routine-1', 'historical_basis': {'latest_birth_year': latest},
            'vitals': {'birth': {'date': birth}}}))
        return root

    def test_obsolete_auto_cohort_retires_only_node_and_navigation(self):
        old, fresh = self._routine_scope_models()
        before = deepcopy(old)
        with TemporaryDirectory() as directory:
            root = self._write_routine_dossier(directory)
            result = overlay_model(old, fresh, site_root=root)
            self.assertEqual({p['id'] for p in result['people']}, {'@group', 'Keep-1'})
            for key in ('publicFamilyScopeIds', 'publicFamilySyncIds', 'publicFamilyNewIds'):
                self.assertEqual(result['meta'][key], [])
            self.assertEqual(result['landmarks'], ['Keep-1'])
            self.assertEqual(result['sections'], [{'id': 'Keep-1'}])
            self.assertEqual(result['dna'], before['dna'])
            self.assertEqual(result['people'][1], before['people'][1])
            self.assertEqual(old, before)
            self.assertEqual(overlay_model(result, fresh, site_root=root), result)

    def test_missing_auto_member_with_qualifying_or_unknown_chronology_fails(self):
        old, fresh = self._routine_scope_models()
        # Death-age-derived 1841 is still a valid routine cutoff anchor.
        for latest, birth in [(1841, None), (None, None), (True, None),
                              (1862, 'before 1840')]:
            with self.subTest(latest=latest, birth=birth), TemporaryDirectory() as directory:
                root = self._write_routine_dossier(directory, latest, birth)
                with self.assertRaisesRegex(ValueError, 'Published family subject absent'):
                    overlay_model(old, fresh, site_root=root)
        with self.assertRaisesRegex(ValueError, 'Published family subject absent'):
            overlay_model(old, fresh)
        with TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, 'Published family subject absent'):
                overlay_model(old, fresh, site_root=Path(directory))

    def test_missing_selected_reviewed_or_approved_member_is_never_retired(self):
        old, fresh = self._routine_scope_models()
        protections = [
            ('workingOverlayIds', ['Routine-1']),
            ('reviewedParentReplacementIds', ['Routine-1']),
            ('reviewedFamilyRestorationIds', ['Routine-1']),
            ('reviewedVitalDisplay', {'Routine-1': {'born': 1740}}),
            ('approvedRetainedIds', ['Routine-1']),
            ('publicFamilyRelatedIds', ['Routine-1']),
        ]
        with TemporaryDirectory() as directory:
            root = self._write_routine_dossier(directory)
            for key, value in protections:
                with self.subTest(key=key):
                    retained = deepcopy(old)
                    retained['meta'][key] = value
                    with self.assertRaises(ValueError):
                        overlay_model(retained, fresh, site_root=root)
            for field, value in [('note', 'Retained historical annotation'),
                                  ('approved', True), ('documentary', True)]:
                with self.subTest(field=field):
                    retained = deepcopy(old)
                    retained['people'][-1][field] = value
                    with self.assertRaisesRegex(ValueError, 'Published family subject absent'):
                        overlay_model(retained, fresh, site_root=root)
            retained = deepcopy(old)
            retained['dna'].append({'id': 'Routine-1', 'approved': True})
            with self.assertRaisesRegex(ValueError, 'Published family subject absent'):
                overlay_model(retained, fresh, site_root=root)

    def test_connected_missing_auto_member_remains_a_hard_error(self):
        old, fresh = self._routine_scope_models()
        with TemporaryDirectory() as directory:
            root = self._write_routine_dossier(directory)
            for source in ('retained', 'fresh'):
                for field in ('parents', 'partners', 'childrenRecorded', 'siblings',
                              'priorWorkingChildren'):
                    with self.subTest(source=source, field=field):
                        retained, current = deepcopy(old), deepcopy(fresh)
                        model = retained if source == 'retained' else current
                        model['people'][1][field] = [{'id': 'Routine-1'}]
                        with self.assertRaisesRegex(ValueError, 'Published family subject absent'):
                            overlay_model(retained, current, site_root=root)
            retained = deepcopy(old)
            retained['people'][-1]['parents'] = [{'id': 'Keep-1', 'role': 'father'}]
            with self.assertRaisesRegex(ValueError, 'Published family subject absent'):
                overlay_model(retained, fresh, site_root=root)
            retained = deepcopy(old)
            retained['people'][1]['edge'] = {
                'parent': 'Routine-1', 'type': 'recorded', 'semantic': 'parent'}
            with self.assertRaisesRegex(ValueError, 'Published family subject absent'):
                overlay_model(retained, fresh, site_root=root)

    def test_missing_auto_with_current_dossier_family_is_protected(self):
        old, fresh = self._routine_scope_models()
        with TemporaryDirectory() as directory:
            root = self._write_routine_dossier(directory)
            path = root / 'people/routine-1.json'
            dossier = json.loads(path.read_text())
            dossier['relationships'] = {'parents': [{'id': 'Keep-1'}]}
            path.write_text(json.dumps(dossier))
            with self.assertRaisesRegex(ValueError, 'Published family subject absent'):
                overlay_model(old, fresh, site_root=root)

    def test_missing_non_auto_or_still_scoped_member_cannot_retire(self):
        old, fresh = self._routine_scope_models()
        with TemporaryDirectory() as directory:
            root = self._write_routine_dossier(directory)
            retained = deepcopy(old)
            retained['meta']['publicFamilyNewIds'] = []
            with self.assertRaisesRegex(ValueError, 'Published family subject absent'):
                overlay_model(retained, fresh, site_root=root)
            for key, value in [('landmarks', ['Routine-1']),
                               ('sections', [{'id': 'Routine-1'}])]:
                with self.subTest(navigation=key):
                    current = deepcopy(fresh)
                    current[key] = value
                    with self.assertRaisesRegex(ValueError, 'Published family subject absent'):
                        overlay_model(old, current, site_root=root)
            for key in ('publicFamilyScopeIds', 'publicFamilySyncIds', 'publicFamilyNewIds'):
                with self.subTest(key=key):
                    current = deepcopy(fresh)
                    current['meta'][key] = ['Routine-1']
                    with self.assertRaisesRegex(ValueError, 'Published family subject absent'):
                        overlay_model(old, current, site_root=root)

    def test_new_public_people_and_catalogue_date_keep_approved_dna(self):
        old = {'meta': {'date': '2026-09-07', 'dnaCoverage': 'Approved September snapshot'},
               'landmarks': ['Old-1'], 'sections': [], 'dna': [{'id': 'Old-1'}],
               'people': [{'id': 'Old-1', 'kind': 'person', 'name': 'Reviewed display'}]}
        fresh = {'meta': {'date': '2026-11-05', 'catalogueGenerated': '2026-11-04',
                          'coverage': 'Current catalogue', 'dnaCoverage': 'No DNA'},
                 'landmarks': [], 'sections': [{'id': 'New-1'}], 'dna': [],
                 'people': [{'id': 'Old-1', 'kind': 'person', 'name': 'Raw display'},
                            {'id': 'New-1', 'kind': 'person', 'publicCatalogueProfile': True}]}
        atlas = overlay_model(old, fresh)
        self.assertEqual([p['id'] for p in atlas['people']], ['Old-1', 'New-1'])
        self.assertEqual(atlas['people'][0]['name'], 'Reviewed display')
        self.assertEqual(atlas['meta']['catalogueGenerated'], '2026-11-04')
        self.assertEqual(atlas['meta']['coverage'], 'Current catalogue')
        self.assertEqual(atlas['meta']['dnaCoverage'], old['meta']['dnaCoverage'])
        self.assertEqual(atlas['dna'], old['dna'])
        self.assertEqual(atlas['landmarks'], old['landmarks'])
        self.assertEqual(overlay_model(atlas, fresh), atlas)

    def test_ungraded_mother_placeholder_needs_matching_recorded_public_dossier(self):
        placeholder = dict(id='', name='Parent outside current One-Tree export',
                           role='mother', status='unmarked', inModel=False)
        old = {'meta': {}, 'landmarks': [], 'sections': [], 'people': [
            {'id': '@smaller-families', 'kind': 'group'},
            {'id': 'Child-1', 'kind': 'person', 'name': 'Approved child',
             'note': 'Retained annotation', 'born': 1746, 'parents': [placeholder],
             'edge': {'parent': '@smaller-families', 'type': 'group'}}]}
        fresh = deepcopy(old)
        fresh['meta']['date'] = '2026-10-30'
        fresh['people'][1].update(name='Fresh export name', born=1766,
                                 parents=[dict(id='Mother-1', name='Recorded mother',
                                               role='mother', status='unmarked')])
        fresh['people'].append(dict(id='Mother-1', name='Recorded mother', kind='person',
                                    parents=[], childrenRecorded=[]))
        recorded = dict(id='Mother-1', name='Recorded mother', relationship='mother',
                        tree_relationship=True, relationship_source='wikitree_parent_field')
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'people').mkdir()
            path = root / 'people/child-1.json'
            path.write_text(json.dumps(dict(id='Child-1', relationships={'parents': [recorded]})))
            out = overlay_model(old, fresh, site_root=root)
            people = {p['id']: p for p in out['people']}
            self.assertEqual(people['Child-1']['parents'], [dict(
                placeholder, id='Mother-1', name='Recorded mother', inModel=True)])
            self.assertEqual(people['Child-1']['born'], 1746)
            self.assertEqual(people['Child-1']['note'], 'Retained annotation')
            self.assertEqual(people['Child-1']['edge']['parent'], 'Mother-1')
            self.assertEqual(people['Mother-1']['childrenRecorded'][0]['id'], 'Child-1')
            self.assertEqual(people['Mother-1']['childrenRecorded'][0]['status'], 'unmarked')
            self.assertEqual(out, overlay_model(out, fresh, site_root=root))
            retained = deepcopy(old)
            retained['people'].append(dict(id='Mother-1', name='Approved mother account',
                                            born=1710, note='Keep this account',
                                            childrenRecorded=[{'id': 'Other-1'}]))
            result = overlay_model(retained, fresh, site_root=root)
            mother = next(p for p in result['people'] if p['id'] == 'Mother-1')
            self.assertEqual((mother['name'], mother['born'], mother['note']),
                             ('Approved mother account', 1710, 'Keep this account'))
            self.assertEqual([r['id'] for r in mother['childrenRecorded']],
                             ['Other-1', 'Child-1'])
            # A named or private retained mother is not an export placeholder.
            for protected in [dict(placeholder, id='Other-1'),
                              dict(placeholder, name='Different named mother'),
                              dict(placeholder, withheld=True), dict(placeholder, private=True),
                              dict(placeholder, status='non-biological')]:
                with self.subTest(protected=protected):
                    retained = deepcopy(old)
                    retained['people'][1]['parents'] = [protected]
                    result = overlay_model(retained, fresh, site_root=root)
                    self.assertEqual(result['people'][1]['parents'], [protected])
                    self.assertNotIn('Mother-1', {p['id'] for p in result['people']})
            # A different/assessed-only dossier parent cannot authorize the repair.
            for unsupported in [dict(recorded, id='Other-1'),
                                dict(recorded, tree_relationship=False),
                                dict(recorded, relationship_source='shared_research_assertion'),
                                dict(recorded, withheld=True), dict(recorded, private=True)]:
                with self.subTest(unsupported=unsupported):
                    path.write_text(json.dumps(dict(id='Child-1', relationships={
                        'parents': [unsupported]})))
                    result = overlay_model(old, fresh, site_root=root)
                    self.assertEqual(result['people'][1]['parents'], [placeholder])
                    self.assertNotIn('Mother-1', {p['id'] for p in result['people']})

    def test_explicit_vital_review_updates_retained_display_only(self):
        old = {'meta': {}, 'landmarks': [], 'sections': [], 'people': [
            {'id': '@smaller-families', 'kind': 'group'},
            {'id': 'Person-1', 'kind': 'person', 'born': 1784,
             'birthplace': 'Scotland', 'note': 'Retained account', 'parents': []}]}
        fresh = deepcopy(old)
        fields = dict(born=1774, birthDisplay='About 1774', birthplace='Ireland',
                      bornApprox=True, birthLocationRegion='ireland')
        fresh['people'][1].update(fields)
        fresh['meta'].update(date='2026-10-23', reviewedVitalDisplay={'Person-1': fields})
        result = overlay_model(old, fresh)
        person = next(p for p in result['people'] if p['id'] == 'Person-1')
        self.assertEqual(person['born'], 1774)
        self.assertEqual(person['birthplace'], 'Ireland')
        self.assertEqual(person['note'], 'Retained account')
        self.assertEqual(person['parents'], [])
        self.assertEqual(overlay_model(result, fresh), result)

    def test_existing_record_account_gets_real_urls_without_changing_dates(self):
        old = {'meta': {}, 'landmarks': [], 'sections': [], 'people': [
            {'id': '@smaller-families', 'kind': 'group'},
            {'id': 'Father-1', 'kind': 'person', 'parents': [], 'childrenRecorded': []},
            {'id': 'record-daughter', 'kind': 'person', 'born': 1742, 'parents': []}]}
        fresh = deepcopy(old)
        fresh['meta'].update(date='2026-10-17', publicFamilyScopeIds=['record-daughter'],
                             publicFamilyRelatedIds=['Father-1'])
        fresh['people'][2].update(born=1743, recordUrl='/people/record-daughter.html',
                                 catalogueUrl='/people/record-daughter.html', wikitreeUrl='',
                                 parents=[{'id': 'Father-1', 'role': 'father', 'status': 'proved'}])
        result = overlay_model(old, fresh)
        child = next(p for p in result['people'] if p['id'] == 'record-daughter')
        self.assertEqual(child['recordUrl'], '/people/record-daughter.html')
        self.assertEqual(child['wikitreeUrl'], '')
        self.assertEqual(child['born'], 1742)
        self.assertEqual(child['edge']['parent'], 'Father-1')
        self.assertEqual(overlay_model(result, fresh), result)

    def test_reviewed_family_alias_uses_canonical_account_without_merging_facts(self):
        old = {'meta': {'publicFamilyScopeIds': ['Alias-1'],
                        'workingOverlayIds': ['Alias-1']}, 'landmarks': [], 'sections': [], 'people': [
            {'id': '@smaller-families', 'kind': 'group'},
            {'id': 'Father-1', 'kind': 'person', 'partners': [
                {'id': 'Alias-1', 'role': 'spouse', 'name': 'Superseded name'}]},
            {'id': 'Child-1', 'kind': 'person', 'parents': [
                {'id': 'Alias-1', 'role': 'mother', 'status': 'uncertain'}], 'edge': {'parent': 'Alias-1'}},
            {'id': 'Alias-1', 'kind': 'person', 'name': 'Superseded name', 'born': 1540}]}
        fresh = deepcopy(old)
        fresh['people'] = [p for p in fresh['people'] if p['id'] != 'Alias-1']
        fresh['meta'].pop('workingOverlayIds')
        fresh['meta'].pop('publicFamilyScopeIds')
        fresh['people'].append(dict(id='Mother-1', kind='person', name='Canonical mother', born=1560,
                                   parents=[], partners=[{'id': 'Father-1'}],
                                   edge={'parent': '@smaller-families', 'type': 'group', 'semantic': 'collection'}))
        fresh['meta'].update(date='2026-10-17', reviewedFamilyAliases={'Alias-1': 'Mother-1'})
        result = overlay_model(old, fresh)
        people = {p['id']: p for p in result['people']}
        self.assertNotIn('Alias-1', people)
        self.assertEqual(people['Mother-1']['born'], 1560)
        self.assertEqual(people['Child-1']['parents'][0]['id'], 'Mother-1')
        self.assertEqual(people['Child-1']['parents'][0]['status'], 'uncertain')
        self.assertEqual(people['Child-1']['edge']['parent'], 'Mother-1')
        self.assertEqual(people['Father-1']['partners'][0]['previous_profile_id'], 'Alias-1')
        self.assertEqual(result, overlay_model(result, fresh))
        invalid = deepcopy(fresh); invalid['meta']['reviewedFamilyAliases'] = {'Alias-1': 'Absent-1'}
        with self.assertRaisesRegex(ValueError, 'canonical public model targets'):
            overlay_model(old, invalid)

    def test_scoped_recorded_mother_missing_from_main_is_restored(self):
        old = {'meta': {}, 'landmarks': [], 'sections': [], 'people': [
            {'id': '@smaller-families', 'kind': 'group'},
            {'id': 'Child-1', 'kind': 'person', 'parents': [
                {'id': 'Father-1', 'role': 'father', 'status': 'confident'}]},
            {'id': 'Father-1', 'kind': 'person', 'childrenRecorded': [{'id': 'Child-1'}]}]}
        fresh = deepcopy(old)
        fresh['meta'].update(date='2026-10-17', publicFamilyScopeIds=['Child-1'],
                             publicFamilyRelatedIds=['Father-1', 'Mother-1'],
                             publicMotherGradeScope={'Child-1': ['Mother-1']})
        fresh['people'][1]['parents'].append(dict(id='Mother-1', role='mother', status='proved'))
        fresh['people'].append(dict(id='Mother-1', kind='person', parents=[], name='Recorded mother',
                                   childrenRecorded=[{'id': 'Child-1'}], edge={'parent': '@smaller-families'}))
        out = overlay_model(old, fresh)
        people = {p['id']: p for p in out['people']}
        self.assertCountEqual(people['Child-1']['parents'], fresh['people'][1]['parents'])
        self.assertEqual(people['Mother-1']['childrenRecorded'], [{'id': 'Child-1'}])
        self.assertEqual(overlay_model(out, fresh), out)
        # A reviewed grade for another captured mother cannot replace a
        # different mother retained in the main model.
        old['people'][1]['parents'].append(dict(id='OtherMother-1', role='mother', status='confident'))
        protected = overlay_model(old, fresh)
        self.assertEqual(protected['people'][1]['parents'][0]['id'], 'OtherMother-1')
        self.assertNotIn('Mother-1', {p['id'] for p in protected['people']})

    def test_scoped_mother_fills_only_an_unidentified_export_placeholder(self):
        placeholder = dict(id='', name='Parent outside current One-Tree export',
                           role='mother', status='unmarked')
        old = {'meta': {}, 'landmarks': [], 'sections': [], 'people': [
            {'id': '@smaller-families', 'kind': 'group'},
            {'id': 'Child-1', 'kind': 'person', 'parents': [deepcopy(placeholder)]}]}
        fresh = deepcopy(old)
        mother = dict(id='Mother-1', role='mother', status='proved')
        fresh['meta'].update(date='2026-10-21', publicFamilyScopeIds=['Child-1'],
                             publicMotherGradeScope={'Child-1': ['Mother-1']})
        fresh['people'][1]['parents'] = [mother]
        fresh['people'].append(dict(id='Mother-1', kind='person', parents=[],
                                   childrenRecorded=[{'id': 'Child-1'}]))
        out = overlay_model(old, fresh)
        self.assertEqual(next(p for p in out['people'] if p['id'] == 'Child-1')['parents'], [mother])
        self.assertIn('Mother-1', {p['id'] for p in out['people']})
        self.assertEqual(overlay_model(out, fresh), out)
        for protected in [dict(placeholder, withheld=True),
                          dict(placeholder, id='Other-1'),
                          dict(placeholder, status='non-biological')]:
            old['people'][1]['parents'] = [protected]
            out = overlay_model(old, fresh)
            self.assertEqual(next(p for p in out['people'] if p['id'] == 'Child-1')['parents'], [protected])

    def test_maternal_replacement_keeps_reciprocal_history_in_main_atlas(self):
        old = {'meta': {}, 'landmarks': [], 'sections': [], 'dna': {'approved': ['retain']}, 'people': [
            {'id': 'Child-1', 'kind': 'person', 'parents': [
                {'id': 'OldFather-1', 'role': 'father', 'status': 'uncertain'},
                {'id': 'OldMother-1', 'role': 'mother', 'status': 'unmarked'}]},
            {'id': 'OldFather-1', 'kind': 'person', 'childrenRecorded': [{'id': 'Child-1'}]},
            {'id': 'OldMother-1', 'kind': 'person', 'note': 'Approved mother account',
             'childrenRecorded': [{'id': 'Child-1'}, {'id': 'Other-1'}]},
            {'id': 'NewFather-1', 'kind': 'person', 'childrenRecorded': []},
            {'id': 'NewMother-1', 'kind': 'person', 'childrenRecorded': []}]}
        fresh = deepcopy(old)
        fresh['meta'].update(date='2026-10-17', workingParentAlternativeIds=['OldFather-1', 'OldMother-1'],
                             workingMotherIds=['NewMother-1'])
        fresh['people'][0].update(parents=[
            dict(id='NewFather-1', role='father', status='uncertain', hypothesis=True),
            dict(id='NewMother-1', role='mother', status='uncertain', hypothesis=True)],
            edge=dict(parent='NewFather-1', type='hypothesis'),
            priorWorkingParents=deepcopy(old['people'][0]['parents']))
        fresh['people'][1].update(childrenRecorded=[], priorWorkingChildren=[{'id': 'Child-1'}])
        fresh['people'][2].update(childrenRecorded=[{'id': 'Other-1'}], priorWorkingChildren=[{'id': 'Child-1'}],
                                  note='Short import')
        fresh['people'][3]['childrenRecorded'] = [{'id': 'Child-1'}]
        fresh['people'][4]['childrenRecorded'] = [{'id': 'Child-1'}]
        out = overlay_model(old, fresh)
        people = {p['id']: p for p in out['people']}
        self.assertEqual(people['Child-1']['parents'], fresh['people'][0]['parents'])
        self.assertEqual(people['Child-1']['priorWorkingParents'], old['people'][0]['parents'])
        self.assertEqual(people['OldMother-1']['childrenRecorded'], [{'id': 'Other-1'}])
        self.assertEqual(people['OldMother-1']['priorWorkingChildren'], [{'id': 'Child-1'}])
        self.assertEqual(people['OldMother-1']['note'], 'Approved mother account')
        self.assertEqual(people['OldFather-1']['priorWorkingChildren'], [{'id': 'Child-1'}])
        self.assertEqual(people['NewMother-1']['childrenRecorded'], [{'id': 'Child-1'}])
        self.assertEqual(out['dna'], old['dna'])
        self.assertEqual(overlay_model(out, fresh), out)

    def test_existing_mother_grade_is_scoped_reciprocal_and_reversible(self):
        old = {'meta': {}, 'landmarks': [], 'sections': [], 'people': [
            {'id': '@smaller-families', 'kind': 'group'},
            {'id': 'Child-1', 'kind': 'person', 'parents': [
                {'id': 'Father-1', 'role': 'father', 'status': 'confident'},
                {'id': 'Mother-1', 'role': 'mother', 'status': 'unmarked'}]},
            {'id': 'Father-1', 'kind': 'person', 'childrenRecorded': [{'id': 'Child-1'}]},
            {'id': 'Mother-1', 'kind': 'person', 'born': 1700, 'note': 'Approved account',
             'childrenRecorded': [{'id': 'Other-1'}]},
            {'id': 'Child-2', 'kind': 'person', 'parents': [
                {'id': 'Mother-2', 'role': 'mother', 'status': 'unmarked'}]},
            {'id': 'Mother-2', 'kind': 'person', 'childrenRecorded': [{'id': 'Child-2'}]}]}
        fresh = deepcopy(old)
        fresh['meta'].update(date='2026-10-17', publicFamilyScopeIds=['Child-1', 'Child-2'],
                             publicFamilyRelatedIds=['Father-1', 'Mother-1'],
                             publicMotherGradeScope={'Child-1': ['Mother-1']})
        fresh['people'][1]['parents'][1]['status'] = 'probable'
        fresh['people'][3].update(born=1710, note='Short import')
        fresh['people'][3]['childrenRecorded'].append({'id': 'Child-1', 'status': 'probable'})
        fresh['people'][4]['parents'][0]['status'] = 'proved'  # Outside the reviewed scope.
        out = overlay_model(old, fresh)
        self.assertEqual(next(r for r in out['people'][1]['parents'] if r['role'] == 'mother')['status'], 'probable')
        self.assertEqual(out['people'][4]['parents'][0]['status'], 'unmarked')
        self.assertEqual((out['people'][3]['born'], out['people'][3]['note']), (1700, 'Approved account'))
        self.assertEqual(out['people'][3]['childrenRecorded'][-1]['status'], 'probable')
        self.assertEqual(overlay_model(out, fresh), out)
        fresh['meta']['publicMotherGradeScope'] = {}
        fresh['people'][1]['parents'][1]['status'] = 'unmarked'
        fresh['people'][3]['childrenRecorded'][-1]['status'] = 'unmarked'
        reverted = overlay_model(out, fresh)
        self.assertEqual(next(r for r in reverted['people'][1]['parents'] if r['role'] == 'mother')['status'], 'unmarked')
        self.assertEqual(reverted['people'][3]['childrenRecorded'][-1]['status'], 'unmarked')

    def test_reviewed_birthplace_can_be_cleared_without_changing_map_context(self):
        old = {'meta': {}, 'landmarks': [], 'sections': [], 'people': [
            {'id': '@root', 'kind': 'group'},
            {'id': 'Parent-1', 'kind': 'person', 'name': 'Approved name',
             'birthplace': 'Unsupported birthplace', 'locationLabel': 'Documented residence',
             'childrenRecorded': []}]}
        fresh = deepcopy(old)
        fresh['meta'].update(date='2026-10-16', reviewedChronologyDisplay={
            'Parent-1': {'birthplace': None, 'locationLabel': 'Unreviewed map label'}})
        out = overlay_model(old, fresh)
        self.assertIsNone(out['people'][1]['birthplace'])
        self.assertEqual(out['people'][1]['locationLabel'], 'Documented residence')
        self.assertEqual(old['people'][1]['birthplace'], 'Unsupported birthplace')
        self.assertEqual(overlay_model(out, fresh), out)

    def test_reviewed_parent_chronology_can_clear_an_unsupported_birth(self):
        old = {'meta': {}, 'landmarks': [], 'sections': [], 'people': [
            {'id': '@root', 'kind': 'group'},
            {'id': 'Child-1', 'kind': 'person', 'parents': [], 'edge': {'parent': '@root'}},
            {'id': 'Mother-1', 'kind': 'person', 'name': 'Approved name', 'born': 1766,
             'birthDisplay': 'c. 1766', 'died': 1784, 'birthplace': 'Approved place',
             'note': 'Approved account', 'childrenRecorded': []}]}
        fresh = deepcopy(old)
        fresh['meta'].update(date='2026-10-16', workingMotherIds=['Mother-1'])
        fresh['people'][1].update(parents=[{'id': 'Mother-1', 'role': 'mother'}],
                                  edge={'parent': 'Mother-1', 'type': 'hypothesis'})
        fresh['people'][2].update(born=None, birthDisplay='Unknown', birthplace='Unreviewed place')
        self.assertEqual(overlay_model(old, fresh)['people'][2]['born'], 1766)
        fresh['meta']['reviewedChronologyDisplay'] = {
            'Mother-1': {'born': None, 'birthDisplay': 'Unknown', 'name': 'Unreviewed name'}}
        out = overlay_model(old, fresh)
        mother = out['people'][2]
        self.assertIsNone(mother['born'])
        self.assertEqual(mother['birthDisplay'], 'Unknown')
        self.assertEqual((mother['name'], mother['birthplace'], mother['note'], mother['died']),
                         ('Approved name', 'Approved place', 'Approved account', 1784))
        self.assertEqual(old['people'][2]['born'], 1766)
        self.assertEqual(overlay_model(out, fresh), out)

    def test_retained_only_parent_archives_both_replaced_children_and_reverts(self):
        old = {'meta': {}, 'landmarks': [], 'sections': [], 'people': [
            {'id': '@root', 'kind': 'group'},
            {'id': 'Old-1', 'kind': 'person', 'note': 'Approved parent account', 'born': 1690,
             'childrenRecorded': [{'id': 'Child-1'}, {'id': 'Child-2'}, {'id': 'Other-1'}]},
            {'id': 'New-1', 'kind': 'person', 'childrenRecorded': []},
            *[{'id': i, 'kind': 'person', 'parents': [{'id': 'Old-1', 'role': 'father'}],
               'edge': {'parent': 'Old-1'}} for i in ['Child-1', 'Child-2']]]}
        fresh = deepcopy(old)
        old['people'][3].update(born=1758, birthplace='Approved region', researchUrl='/evidence/')
        fresh['people'][3].update(born=1760, birthplace='Unreviewed export town')
        fresh['people'] = [p for p in fresh['people'] if p['id'] != 'Old-1']
        fresh['meta'].update(date='2026-10-16', workingParentAlternativeIds=['Old-1'])
        for p in fresh['people']:
            if p['id'].startswith('Child-'):
                p.update(priorWorkingParents=deepcopy(p['parents']),
                    parents=[{'id': 'New-1', 'role': 'father', 'status': 'uncertain'}],
                    edge={'parent': 'New-1', 'type': 'hypothesis'})
        fresh['people'][1]['childrenRecorded'] = [{'id': i} for i in ['Child-1', 'Child-2']]
        result = overlay_model(old, fresh)
        child = next(p for p in result['people'] if p['id'] == 'Child-1')
        self.assertEqual((child['born'], child['birthplace'], child['researchUrl']),
                         (1758, 'Approved region', '/evidence/'))
        prior = next(p for p in result['people'] if p['id'] == 'Old-1')
        self.assertEqual(prior['childrenRecorded'], [{'id': 'Other-1'}])
        self.assertCountEqual(prior['priorWorkingChildren'], [{'id': 'Child-1'}, {'id': 'Child-2'}])
        self.assertEqual((prior['note'], prior['born']), ('Approved parent account', 1690))
        self.assertEqual(result, overlay_model(result, fresh))
        fresh['meta']['workingParentAlternativeIds'] = []
        for p in fresh['people']:
            if p['id'].startswith('Child-'):
                p.pop('priorWorkingParents')
                p.update(parents=[{'id': 'Old-1', 'role': 'father'}], edge={'parent': 'Old-1'})
            elif p['id'] == 'New-1':
                p['childrenRecorded'] = []
        reverted = next(p for p in overlay_model(result, fresh)['people'] if p['id'] == 'Old-1')
        self.assertEqual({k: v for k, v in reverted.items() if k != 'childrenRecorded'},
                         {k: v for k, v in old['people'][1].items() if k != 'childrenRecorded'})
        self.assertCountEqual(reverted['childrenRecorded'], old['people'][1]['childrenRecorded'])

    def test_working_mother_syncs_when_the_layout_uses_a_recorded_father(self):
        father = dict(id='Father-1', role='father', status='strongly_supported')
        edge = dict(parent='Father-1', type='recorded', role='father', semantic='parent', status=father['status'])
        old = {'meta': {}, 'landmarks': [], 'sections': [], 'people': [
            dict(id='Child-1', kind='person', name='Approved name', parents=[father], edge=edge),
            dict(id='Father-1', kind='person', childrenRecorded=[{'id': 'Child-1'}]),
            dict(id='Mother-1', kind='person', childrenRecorded=[{'id': 'Other-1'}])]}
        fresh = deepcopy(old)
        fresh['meta'].update(date='2026-12-26', publicFamilyScopeIds=['Child-1'],
                             workingMotherIds=['Mother-1'], maternalHypotheses=1)
        mother = dict(id='Mother-1', role='mother', status='probable', hypothesis=True)
        fresh['people'][0]['name'] = 'Imported name'
        fresh['people'][0]['parents'].append(mother)
        fresh['people'][2]['childrenRecorded'].append(dict(id='Child-1', hypothesis=True))
        result = overlay_model(old, fresh)
        self.assertEqual(result['people'][0]['edge'], edge)
        self.assertEqual(result['people'][0]['name'], 'Approved name')
        self.assertCountEqual(result['people'][0]['parents'], [father, mother])
        self.assertEqual(result['people'][2]['childrenRecorded'], fresh['people'][2]['childrenRecorded'])
        self.assertEqual(overlay_model(result, fresh)['people'], result['people'])

        withdrawn = deepcopy(old)
        withdrawn['meta'].update(date='2026-12-27', publicFamilyScopeIds=['Child-1'],
                                 workingMotherIds=[], maternalHypotheses=0)
        reverted = overlay_model(result, withdrawn)
        self.assertEqual(reverted['people'][0]['parents'], [father])
        self.assertEqual(reverted['people'][2]['childrenRecorded'], [{'id': 'Other-1'}])

    def test_working_mother_is_reciprocal_and_can_be_withdrawn_independently(self):
        old = {'meta': {}, 'landmarks': [], 'sections': [], 'people': [
            {'id': '@root', 'kind': 'group'},
            {'id': 'Child-1', 'kind': 'person', 'parents': [], 'edge': {'parent': '@root'}},
            {'id': 'Father-1', 'kind': 'person', 'childrenRecorded': []},
            {'id': 'Mother-1', 'kind': 'person', 'note': 'Approved account', 'childrenRecorded': [{'id': 'Other-1'}]}]}
        fresh = deepcopy(old);fresh['meta'].update(date='2026-10-16', workingMotherIds=['Mother-1'], maternalHypotheses=1)
        fresh['people'][1].update(parents=[{'id': 'Father-1', 'role': 'father'}, {'id': 'Mother-1', 'role': 'mother'}],
                                  edge={'parent': 'Father-1', 'type': 'hypothesis'})
        fresh['people'][2]['childrenRecorded'] = [{'id': 'Child-1'}]
        fresh['people'][3]['childrenRecorded'].append({'id': 'Child-1', 'status': 'uncertain'})
        result = overlay_model(old, fresh)
        self.assertEqual(result['people'][3]['note'], 'Approved account')
        self.assertEqual(result['people'][3]['childrenRecorded'], fresh['people'][3]['childrenRecorded'])
        fresh['meta'].update(workingMotherIds=[], maternalHypotheses=0)
        fresh['people'][1]['parents'].pop();fresh['people'][3]['childrenRecorded'].pop()
        reverted = overlay_model(result, fresh)
        self.assertEqual(reverted['people'][3]['childrenRecorded'], [{'id': 'Other-1'}])
        self.assertEqual(reverted['people'][1]['parents'], [{'id': 'Father-1', 'role': 'father'}])

    def test_selected_replacement_preserves_parent_accounts_and_reverts(self):
        old={'meta':{},'landmarks':[],'sections':[],'people':[
            {'id':'@root','kind':'group'},
            {'id':'Child-1','kind':'person','parents':[{'id':'Old-1','role':'father'}],'edge':{'parent':'Old-1'}},
            {'id':'Old-1','kind':'person','note':'Approved old account','childrenRecorded':[{'id':'Child-1'},{'id':'Other-1'}]},
            {'id':'New-1','kind':'person','note':'Approved new account','childrenRecorded':[]}]}
        fresh=deepcopy(old);fresh['meta'].update(date='2026-10-16',workingParentAlternativeIds=['Old-1'])
        fresh['people'][1].update(parents=[{'id':'New-1','role':'father'}],edge={'parent':'New-1','type':'hypothesis'})
        fresh['people'][2].update(note='Short import',childrenRecorded=[{'id':'Other-1'}],priorWorkingChildren=[{'id':'Child-1'}])
        fresh['people'][3]['childrenRecorded']=[{'id':'Child-1'}]
        result=overlay_model(old,fresh)
        self.assertEqual(result['people'][2]['note'],'Approved old account')
        self.assertEqual(result['people'][3]['note'],'Approved new account')
        self.assertEqual(result['people'][2]['childrenRecorded'],[{'id':'Other-1'}])
        self.assertEqual(result,overlay_model(result,fresh))
        fresh=deepcopy(old);fresh['meta']['date']='2026-10-16'
        reverted=overlay_model(result,fresh)
        for actual,expected in zip(reverted['people'],old['people']):
            self.assertEqual({k:v for k,v in actual.items() if k!='childrenRecorded'},
                             {k:v for k,v in expected.items() if k!='childrenRecorded'})
            self.assertCountEqual(actual.get('childrenRecorded',[]),expected.get('childrenRecorded',[]))

    def test_recorded_family_can_add_missing_father_without_replacing_other_profiles(self):
        old = {'meta': {}, 'landmarks': [], 'sections': [], 'people': [
            {'id': '@root', 'kind': 'group'},
            {'id': 'Child-1', 'kind': 'person', 'parents': [], 'edge': {'parent': '@root'}},
            {'id': 'Other-1', 'kind': 'person', 'note': 'Approved account'}]}
        fresh = deepcopy(old)
        fresh['meta'].update(date='2026-10-16', reviewedFamilyRestorationIds=['Child-1', 'Father-1'])
        fresh['people'][1].update(parents=[{'id': 'Father-1', 'role': 'father', 'status': 'proved'}],
                                  edge={'parent': 'Father-1', 'type': 'recorded'})
        fresh['people'].append({'id': 'Father-1', 'kind': 'person', 'edge': {'parent': '@root'}})
        result = overlay_model(old, fresh)
        self.assertEqual(result['people'][1]['edge']['parent'], 'Father-1')
        self.assertEqual(result['people'][2], old['people'][2])
        self.assertEqual(result['meta']['hypotheses'], 0)
        self.assertEqual(result, overlay_model(result, fresh))

    def test_reciprocal_working_children_preserve_parent_facts_and_revoke_cleanly(self):
        old={'meta':{},'landmarks':[],'sections':[],'people':[
            {'id':'Father-1','kind':'person','note':'Approved detailed biography','born':1500,
             'childrenRecorded':[{'id':'Other-1','name':'Other child'}]},
            {'id':'Child-1','kind':'person','parents':[],'edge':{'parent':'@root'}},
            {'id':'@root','kind':'group'}]}
        fresh=deepcopy(old);fresh['meta']['date']='2026-10-16'
        fresh['people'][0].update(note='Shorter import',born=1510,childrenRecorded=[{'id':'Child-1','status':'uncertain'}])
        fresh['people'][1].update(parents=[{'id':'Father-1','status':'uncertain'}],edge={'parent':'Father-1','type':'hypothesis'})
        result=overlay_model(old,fresh);father=result['people'][0]
        self.assertEqual((father['note'],father['born']),('Approved detailed biography',1500))
        self.assertEqual([r['id'] for r in father['childrenRecorded']],['Other-1','Child-1'])
        fresh['people'][1]=deepcopy(old['people'][1]);fresh['people'][0]['childrenRecorded']=[]
        restored=overlay_model(result,fresh)['people'][0]
        self.assertEqual(restored,old['people'][0])

    def test_confident_role_correction_reaches_primary_view_and_can_be_withdrawn(self):
        old = {'meta': {}, 'dna': [], 'landmarks': [], 'sections': [],
               'people': [{'id':'Child-1','kind':'person','parents':[], 'edge':{'parent':'Sibling-1'}},
                          {'id':'Sibling-1','kind':'person'}, {'id':'Father-1','kind':'person'}]}
        fresh=deepcopy(old);fresh['meta'].update(date='2026-10-16',reviewedParentReplacementIds=['Child-1'])
        fresh['people'][0].update(parents=[{'id':'Father-1','status':'strongly_supported'}],
                                   edge={'parent':'Father-1','type':'recorded'})
        result=overlay_model(old,fresh)
        self.assertEqual(result['people'][0]['edge']['parent'],'Father-1')
        self.assertEqual(result['meta']['reviewedParentReplacementIds'],['Child-1'])
        fresh['meta']['reviewedParentReplacementIds']=[];fresh['people'][0]=deepcopy(old['people'][0])
        self.assertEqual(overlay_model(result,fresh)['people'][0],old['people'][0])

    def test_overlay_preserves_approved_features_and_updates_subjects(self):
        old = {'meta': {}, 'dna': [{'id': 'Child-1', 'approved': True}],
               'landmarks': ['Child-1'], 'sections': [{'id': 'Child-1'}],
               'people': [{'id': '@root', 'kind': 'group'},
                          {'id': 'Child-1', 'kind': 'person', 'parents': [], 'edge': {'parent': '@root'}},
                          {'id': 'Other-1', 'kind': 'person', 'note': 'retained'}]}
        fresh = deepcopy(old)
        fresh['meta']['date'] = '2026-10-15'
        fresh['people'][1].update(parents=[{'id': 'record-father', 'status': 'uncertain'}],
                                   edge={'parent': 'record-father', 'type': 'hypothesis'})
        fresh['people'].append({'id': 'record-father', 'kind': 'person', 'documentary': True,
                                'born': None, 'died': None, 'edge': {'parent': '@root'}})
        fresh['sections'].append({'id': 'record-father'})
        result = overlay_model(old, fresh)
        self.assertEqual(result['dna'], old['dna'])
        self.assertTrue(set(old['landmarks']) <= set(result['landmarks']))
        self.assertEqual(result['people'][2], old['people'][2])
        self.assertEqual(result['meta']['hypotheses'], 1)
        self.assertEqual(result, overlay_model(result, fresh))
        # Withdrawing a selected hypothesis restores the current public parent fields.
        fresh['people'][1] = deepcopy(old['people'][1])
        self.assertEqual(overlay_model(result, fresh)['people'][1]['parents'], [])

    def test_renderer_transform_preserves_other_functions(self):
        source = "const wiki=id=>'https://www.wikitree.com/wiki/'+encodeURIComponent(id);\nconst catalogue=p=>p.catalogueId===null?'x':'/people/'+encodeURIComponent(p.catalogueId||p.id.toLowerCase())+'.html';\nfunction renderDNA(){return 'approved controls'}"
        output = documentary_renderer(source)
        self.assertIn('p?.recordUrl', output)
        self.assertIn("function renderDNA(){return 'approved controls'}", output)
        self.assertEqual(output, documentary_renderer(output))


class AtlasPublishedFamilyTests(unittest.TestCase):
    def test_published_family_updates_father_but_retains_approved_account_and_mother(self):
        old = {'meta': {}, 'landmarks': [], 'sections': [], 'dna': [{'approved': True}], 'people': [
            {'id': '@root', 'kind': 'group'}, {'id': '@smaller-families', 'kind': 'group'},
            {'id': 'Child-1', 'kind': 'person', 'name':'Approved name', 'note':'Approved annotation',
             'born':1600,'parents':[{'id':'Old-1','role':'father','status':'unmarked'}, {'id':'Mother-1','role':'mother','status':'uncertain'}],
             'edge':{'parent':'Old-1','role':'father'},'childrenRecorded':[]},
            {'id':'Old-1','kind':'person','childrenRecorded':[{'id':'Child-1'},{'id':'Other-1'}]},
            {'id':'Father-1','kind':'person','childrenRecorded':[]},
            {'id':'Mother-1','kind':'person','childrenRecorded':[]}]}
        fresh = deepcopy(old);fresh['meta'].update(date='2026-10-16',publicFamilyScopeIds=['Child-1'],publicFamilyRelatedIds=['Old-1','Father-1'])
        fresh['people'][2].update(name='Different export name',note='',born=1601,
            parents=[{'id':'Father-1','role':'father','status':'proved'}],
            edge={'parent':'Father-1','role':'father','status':'proved','type':'recorded'})
        fresh['people'][3]['childrenRecorded']=[{'id':'Other-1'}]
        fresh['people'][4]['childrenRecorded']=[{'id':'Child-1','status':'proved'}]
        out=overlay_model(old,fresh);p={p['id']:p for p in out['people']}
        self.assertEqual(out['dna'],old['dna'])
        self.assertEqual([p['Child-1'][k] for k in ['name','note','born']],['Approved name','Approved annotation',1600])
        self.assertEqual(p['Child-1']['edge']['parent'],'Father-1')
        self.assertEqual(p['Child-1']['parents'][0]['id'],'Mother-1')
        self.assertEqual(p['Old-1']['childrenRecorded'],[{'id':'Other-1'}])
        self.assertEqual(p['Father-1']['childrenRecorded'][0]['id'],'Child-1')
        self.assertEqual(overlay_model(out,fresh),out)
