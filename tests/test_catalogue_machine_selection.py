import unittest
from unittest.mock import patch

from tools import catalogue_machine_data as machine


class SelectedDossierTests(unittest.TestCase):
    def test_discovery_catalogue_description_of_unexamined_journal_is_derivative(self):
        url = 'https://discovery.nationalarchives.gov.uk/details/r/C10568938'
        title = "ADM 101/103/1/1, catalogue description. The original journal has not been examined."
        nearby = [("The original journal was examined.", url, "original"),
                  (title, "https://example.com/details/r/C10568938", "original"),
                  (title, url, "derivative")]
        for description, source_url, expected in nearby:
            with self.subTest(description=description, url=source_url):
                person = {'wikitree_evidence': [{'profile_id': 'Glasgow-4550', 'sources': [
                    {'citation': description, 'urls': [source_url]}]}]}
                self.assertEqual(machine._profile_source_evidence(person)[0]['source_quality'], expected)

    def test_explicit_index_preserves_negation_scope_across_phrase_variants(self):
        url = 'https://www.ancestry.co.uk/search/collections/62624/records/214557'
        variants = (
            ('Index transcription. The original page has not been inspected.', 'derivative'),
            ('Index transcript; original register uninspected.', 'derivative'),
            ('Transcription of the index; the original image was never viewed.', 'derivative'),
            ('Index abstract only; no original record was consulted.', 'derivative'),
            ('Index transcript; not checked against the original entry.', 'derivative'),
            ('Index transcript initially. Original register image later examined.', 'original'),
            ('Index transcript; original page not examined, then original register inspected in person.', 'original'),
            ('Book of original records. The original page has not been inspected.', 'original'),
        )
        for title, expected in variants:
            with self.subTest(title=title):
                self.assertEqual(machine._profile_citation_quality(title, url), expected)

    def test_full_build_preserves_pending_documentary_hold_for_dashboard(self):
        basis = {'latest_birth_year': 1650, 'source_url': 'https://archive.example/record'}
        person = dict(catalogue_id='record-parent', name='Ada Fable', profile_ids=[], records=[],
                      wikitree_evidence=[], pending_profile_creation=True, creation_ready=False,
                      creation_status='identity_hold', creation_historical_basis={**basis, 'internal': 'omit'})
        with patch.object(machine, '_relationship_assessments', return_value=[]), \
                patch.object(machine, '_research_plans', return_value={}):
            dossiers, _ = machine.build_machine_models([person])
        row = dossiers['record-parent']
        self.assertIs(row['pending_profile_creation'], True)
        self.assertIs(row['creation_ready'], False)
        self.assertEqual(row['creation_status'], 'identity_hold')
        self.assertEqual(row['historical_basis'], basis)
        self.assertEqual(machine.creation_metadata({**person, 'profile_ids': ['Fable-1']}), {})
        self.assertEqual(machine.creation_metadata({**person, 'pending_profile_creation': False}), {})

    def test_unlinked_record_identity_is_not_a_wikitree_profile_url(self):
        for ident in ('record-ancestry-glasgow-6c9f95c319c0', 'record-george-mureistoun-1586'):
            with self.subTest(ident=ident):
                person = dict(
                    profile_ids=['Glasgow-1'], father=[{'id': ident}],
                    mother=[], spouses=[], children=[], wikitree_evidence=[],
                )
                relation = machine._tree_relations(person, {'Glasgow-1': person}, {'Glasgow-1'})[0]
                self.assertIsNone(relation['wikitree_url'])

    def test_valid_unlinked_wikitree_profile_keeps_its_profile_url(self):
        person = dict(
            profile_ids=['Glasgow-1'], father=[{'id': 'Glasgow-2'}],
            mother=[], spouses=[], children=[], wikitree_evidence=[],
        )
        relation = machine._tree_relations(person, {'Glasgow-1': person}, {'Glasgow-1'})[0]
        self.assertEqual('https://www.wikitree.com/wiki/Glasgow-2', relation['wikitree_url'])

    def test_reviewed_on_and_reopen_when_keep_the_recorded_date_and_condition(self):
        plans = {'Fable-1': {'research_state': {
            'reviewed_on': '2026-10-31', 'next_test': 'Find a parent record.',
            'reopen_when': 'New identifying evidence is available.'}}}
        with patch.object(machine, '_research_plans', return_value=plans):
            result = machine.public_research_states({'Fable-1'})
        self.assertEqual(result['Fable-1']['reviewed'], '2026-10-31')
        self.assertEqual(result['Fable-1']['resume_when'], 'New identifying evidence is available.')
        self.assertNotIn('reviewed_on', result['Fable-1'])

    def test_public_review_state_excludes_private_fields_and_unreviewed_plans(self):
        plans = {
            'Fable-1': {'research_state': {
                'reviewed': '2026-10-26', 'disposition': 'reviewed_no_change',
                'last_test': 'Census already checked.', 'next_test': 'Inspect the lease.',
                'resume_when': 'The original lease is available.',
                'private_capture': 'Do not export', 'credentials': 'Do not export'}},
            'Fable-2': {'research_state': {'next_test': 'Unreviewed lead'}},
            'Private-1': {'research_state': {'reviewed': '2026-10-26', 'next_test': 'Private'}},
        }
        with patch.object(machine, '_research_plans', return_value=plans):
            result = machine.public_research_states({'Fable-1', 'Fable-2'})
        self.assertEqual(set(result), {'Fable-1'})
        self.assertEqual(result['Fable-1']['next_test'], 'Inspect the lease.')
        self.assertNotIn('private_capture', result['Fable-1'])
        self.assertNotIn('credentials', result['Fable-1'])

    def test_alternative_or_negated_hypotheses_do_not_imply_parentage(self):
        for relation in ('grandfather of', 'possible father or grandfather of',
                         'possible collateral of, not established father of',
                         'not the daughter of'):
            with self.subTest(relation=relation):
                self.assertEqual((None, None), machine._assessment_roles({'relationship': relation}))
        self.assertEqual(('child', 'father'), machine._assessment_roles({'relationship': 'probable father of'}))
        self.assertEqual(('parent', 'child'), machine._assessment_roles({'relationship': 'son of, possibly by an earlier partner'}))

    def test_parent_assessments_do_not_upgrade_the_opposite_role(self):
        relative = dict(catalogue_id='fable-2', profile_ids=['Fable-2'], name='Rowan Fable')
        for role, other_role in (('father', 'mother'), ('mother', 'father')):
            with self.subTest(role=role):
                child = dict(catalogue_id='fable-1', profile_ids=['Fable-1'], name='Ada Fable',
                             mother=[{'id': 'Fable-2'}], father=[{'id': 'Fable-2'}])
                if role == 'father':
                    # A documented father may also be absent from the imported tree.
                    child['father'] = []
                assessment = dict(person_a='Fable-2', person_b='Fable-1', relationship=f'{role} of',
                                  status='probable', status_label=f'Probable {role}',
                                  basis=f'The record identifies a likely {role}.', provenance='example')
                with patch.object(machine, '_relationship_assessments', return_value=[assessment]), \
                        patch.object(machine, '_research_plans', return_value={}):
                    dossiers, _ = machine.build_machine_models([child, relative], catalogue_ids={'fable-1'})
                links = dossiers['fable-1']['relationships']['parents']
                self.assertEqual({role: 'probable', other_role: 'unknown'},
                                 {link['relationship']: link['status'] for link in links})
                self.assertEqual(2, len(links))

    def test_selected_child_retains_unselected_parent_context(self):
        child = dict(catalogue_id='fable-1', profile_ids=['Fable-1'], name='Ada Fable',
                     father=[{'id': 'Fable-2'}], records=[], wikitree_evidence=[])
        father = dict(catalogue_id='fable-2', profile_ids=['Fable-2'], name='Rowan Fable',
                      records=[], wikitree_evidence=[])
        with patch.object(machine, '_relationship_assessments', return_value=[]), \
                patch.object(machine, '_research_plans', return_value={}):
            dossiers, index = machine.build_machine_models([child, father], catalogue_ids={'fable-1'})
        self.assertEqual({'fable-1'}, set(dossiers))
        self.assertEqual(['fable-1'], [row['catalogue_id'] for row in index])
        relation = dossiers['fable-1']['relationships']['parents'][0]
        self.assertEqual(('Rowan Fable', '/people/fable-2.json'), (relation['name'], relation['json_url']))
        self.assertEqual(index[0], machine.build_compact_person_index(child, dossiers['fable-1']))
