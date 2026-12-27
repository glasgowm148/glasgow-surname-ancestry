"""Guarded record/source ingest preserves identities and unrelated publications."""
import json
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.ingest_canonical_records import apply, plan, publish_reviewed, reconcile_record_subjects, reviewed_event_rows
from tools.source_collection_index import build_index


class CanonicalRecordIngestTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.web = self.root / 'www'
        self.url = 'https://www.findmypast.co.uk/transcript?id=R_123'
        self.canonical = {
            'record_id': 'new-canonical-id', 'provider_record_id': 'R_123',
            'association': 'Unnamed Glasgow child — Scotland parish baptism',
            'year': 1784, 'date': '1784', 'place': 'Glasgow',
            'source_url': self.url + '&tab=this', 'status': 'Inspected transcript; identity unresolved',
            'reviewed_on': '2026-10-22', 'provenance': 'research/reviewed.json',
            'profiles': {'Glasgow-32': {'role': 'Compatible candidate only; record role not assigned',
                                       'timeline_group': 'Records for identity comparison'}},
        }
        self.put('research/canonical_records.json', [self.canonical])
        self.put('www/data/catalogue-search-index.json', [
            {'id': 'glasgow-32', 'name': 'Agnes Glasgow', 'profile_ids': ['Glasgow-32']}])
        self.put('www/people/glasgow-32.html', '<html>Original person, unchanged</html>')
        self.unrelated = {'record_id': 'unrelated', 'source_url': 'https://example.org/old', 'person': 'Keep me'}
        self.put('www/data/records-index.json', [self.unrelated, {'record_id': 'stable-record', 'source_url': self.url}])
        self.put('www/assets/research/record-index.json', [{'id': 'unrelated'}, {'id': 'stable-record'}])
        self.source = {'id': 's-0123456789abcdef', 'title': 'Maintained title', 'url': self.url,
                       'reference': 'Original reference', 'grouping_basis': 'exact source URL',
                       'members': [], 'records': [], 'citations': [], 'events': [],
                       'transcription': 'Preserved original reading', 'image': None}
        self.put('www/assets/v3/source-index.json', [
            {'id': self.source['id'], 'title': self.source['title'], 'members': [], 'records': 0, 'citations': 0}])
        self.put('www/assets/v3/sources/' + self.source['id'] + '.json', self.source)
        self.shell = '<html><head><title>Maintained</title></head><body><nav>Keep navigation</nav><main id="main">Original reading</main><footer>Keep footer</footer></body></html>'
        self.put('www/sources/' + self.source['id'] + '/index.html', self.shell)
        self.put('www/records/index.html', self.shell)
        self.put('www/sources/browse/index.html', self.shell.replace('Original reading', '<header>Maintained browse header</header>Old rows'))

    def put(self, relative, value):
        p = self.root / relative
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(value if isinstance(value, str) else json.dumps(value))

    def replacement_fixture(self):
        self.canonical.update(supersedes_public_record_ids=['stale-occurrence'],
                              public_record_replacement_reason='Reviewed participant conflation')
        self.put('research/canonical_records.json', [self.canonical])
        self.put('www/data/records-index.json', [self.unrelated,
                 {'record_id': 'stable-record', 'source_url': self.url},
                 {'record_id': 'stale-occurrence', 'source_url': self.url,
                  'catalogue_id': 'glasgow-99'}])
        self.put('www/assets/research/record-index.json',
                 [{'id': 'unrelated'}, {'id': 'stable-record'}, {'id': 'stale-occurrence'}])
        citation = dict(evidence_id='old-mapped-citation', person='glasgow-99',
                        source={'reference': 'stale-occurrence', 'url': self.url},
                        claims=[{'id': 'old-claim', 'provenance': 'mapped_record'}])
        old_record = dict(id='stale-occurrence', person='glasgow-99', year=1784, date='1784')
        self.source.update(members=['glasgow-99'], citations=[citation], records=[old_record])
        self.put('www/assets/v3/sources/' + self.source['id'] + '.json', self.source)
        return citation, old_record

    def test_explicit_replacement_archives_occurrence_and_keeps_old_lookup(self):
        citation, old_record = self.replacement_fixture()
        generated = dict(evidence_id='E-' + sha256(b'stale-occurrence|glasgow-98').hexdigest()[:16],
                         person='glasgow-98', source={'reference': 'provider/reference'}, claims=[])
        self.source['citations'].append(generated)
        self.source['members'].append('glasgow-98')
        self.put('www/assets/v3/sources/' + self.source['id'] + '.json', self.source)
        apply(self.root, ['new-canonical-id'], refresh_sources=False)
        rows = json.loads((self.web / 'data/records-index.json').read_text())
        self.assertEqual([r['record_id'] for r in rows], ['unrelated', 'stable-record'])
        source = json.loads((self.web / 'assets/v3/sources' / (self.source['id'] + '.json')).read_text())
        self.assertEqual(source['annotations']['superseded_citations'], [citation, generated])
        self.assertEqual(source['annotations']['superseded_records'], [old_record])
        self.assertNotIn('glasgow-99', source['members'])
        self.assertNotIn('glasgow-98', source['members'])
        self.assertEqual(source['transcription'], 'Preserved original reading')
        alias = json.loads((self.web / 'assets/research/records/stale-occurrence.json').read_text())
        self.assertEqual(alias['canonical_record_id'], 'stable-record')
        self.assertEqual(alias['profile_ids'], 'Glasgow-32')
        self.assertEqual(apply(self.root, ['new-canonical-id'], refresh_sources=False)['changed_files'], 0)

    def test_explicit_replacement_refuses_another_source_or_manual_claim(self):
        self.replacement_fixture()
        self.canonical['supersedes_public_record_ids'] = ['unrelated']
        self.put('research/canonical_records.json', [self.canonical])
        with self.assertRaisesRegex(ValueError, 'different or missing source'):
            plan(self.root, ['new-canonical-id'])
        self.canonical['supersedes_public_record_ids'] = ['stale-occurrence']
        self.put('research/canonical_records.json', [self.canonical])
        self.source['citations'][0]['claims'][0]['provenance'] = 'manual'
        self.put('www/assets/v3/sources/' + self.source['id'] + '.json', self.source)
        with self.assertRaisesRegex(ValueError, 'non-generated claims'):
            plan(self.root, ['new-canonical-id'])

    def test_preserves_stable_ids_unrelated_rows_and_candidate_qualification(self):
        writes = plan(self.root, ['new-canonical-id'])
        rows = writes[self.web / 'data/records-index.json']
        self.assertEqual(rows[0], self.unrelated)
        self.assertEqual([r['record_id'] for r in rows], ['unrelated', 'stable-record'])
        record = rows[1]
        self.assertEqual(record['document_id'], self.source['id'])
        self.assertEqual(record['profile_context'], self.canonical['profiles'])
        self.assertIn('Compatible candidate only', record['note'])
        self.assertNotEqual(record['person'], 'Agnes Glasgow')
        source = writes[self.web / 'assets/v3/sources' / (self.source['id'] + '.json')]
        self.assertEqual(source['transcription'], 'Preserved original reading')
        self.assertEqual(source['title'], 'Maintained title')
        self.assertEqual(source['citations'][0]['status'], 'unassessed')
        page = writes[self.web / 'sources' / self.source['id'] / 'index.html']
        self.assertIn('Original reading', page)
        self.assertIn('Keep navigation', page)
        self.assertIn('Keep footer', page)
        self.assertIn('Compatible candidate only', page)
        self.assertFalse(any(p.parent == self.web / 'people' for p in writes))
        packed = writes[self.web / 'assets/v3/source-index-packed.json']
        self.assertEqual(packed['rows'][0][0], self.source['id'])
        browse = writes[self.web / 'sources/browse/index.html']
        self.assertIn(self.source['id'], browse)
        self.assertIn('Keep navigation', browse)
        self.assertIn('Maintained browse header', browse)

    def test_linking_a_held_entry_supersedes_only_its_generated_unassigned_citation(self):
        earlier = dict(evidence_id='E-' + sha256(b'stable-record|').hexdigest()[:16],
                       person='', assertion='Search-result lead only.')
        unrelated = dict(evidence_id='manual-note', person='', assertion='Retain this reading')
        self.source['citations'] = [earlier, unrelated]
        self.put('www/assets/v3/sources/' + self.source['id'] + '.json', self.source)
        writes = plan(self.root, ['new-canonical-id'])
        source = writes[self.web / 'assets/v3/sources' / (self.source['id'] + '.json')]
        self.assertNotIn(earlier, source['citations'])
        self.assertIn(unrelated, source['citations'])
        self.assertEqual(source['annotations']['superseded_citations'], [earlier])
        self.assertEqual(source['citations'][-1]['person'], 'glasgow-32')
        page = writes[self.web / 'sources' / self.source['id'] / 'index.html']
        self.assertNotIn('Search-result lead only.', page)
        self.assertIn('Retain this reading', page)

    def test_reassigned_entry_retires_stale_generated_source_binding_and_replays_stably(self):
        old = dict(evidence_id='E-' + sha256(b'stable-record|glasgow-99').hexdigest()[:16],
                   person='glasgow-99', assertion='Complete earlier candidate reading.',
                   source={'title': 'Earlier source', 'url': self.url}, claims=[])
        manual = dict(evidence_id='manual-note', person='glasgow-88',
                      assertion='Keep manual reading.', claims=[])
        other = dict(evidence_id='E-' + sha256(b'other-entry|glasgow-77').hexdigest()[:16],
                     person='glasgow-77', assertion='Other entry reading.', claims=[])
        other_record = dict(id='other-entry', person='glasgow-77', year=1780, date='1780')
        self.source.update(members=['glasgow-99', 'glasgow-88', 'glasgow-77', 'unrelated-binding'],
                           citations=[old, manual, other],
                           records=[dict(id='stable-record', person='glasgow-99', year=1784, date='1784'), other_record])
        self.put('www/assets/v3/sources/' + self.source['id'] + '.json', self.source)
        # Reproduce a partial prior refresh: the public record already has the
        # new profile, while the source JSON still has the old generated binding.
        self.put('www/data/records-index.json', [self.unrelated,
            dict(record_id='stable-record', source_url=self.url,
                 profile_ids='Glasgow-32', profile_context=self.canonical['profiles'])])
        apply(self.root, ['new-canonical-id'], refresh_sources=False)
        path = self.web / 'assets/v3/sources' / (self.source['id'] + '.json')
        source = json.loads(path.read_text())
        self.assertNotIn(old, source['citations'])
        self.assertEqual(source['annotations']['superseded_citations'], [old])
        self.assertIn(manual, source['citations'])
        self.assertIn(other, source['citations'])
        self.assertIn(other_record, source['records'])
        self.assertNotIn('glasgow-99', source['members'])
        self.assertEqual(source['members'], ['glasgow-88', 'glasgow-77', 'unrelated-binding', 'glasgow-32'])
        self.assertEqual(next(r for r in source['records'] if r['id'] == 'stable-record')['person'], 'glasgow-32')
        self.assertTrue(any(c['person'] == 'glasgow-32' for c in source['citations']))
        index = json.loads((self.web / 'assets/v3/source-index.json').read_text())
        self.assertEqual(next(r for r in index if r['id'] == self.source['id'])['members'], source['members'])
        self.assertEqual(apply(self.root, ['new-canonical-id'], refresh_sources=False)['changed_files'], 0)
        self.assertEqual(json.loads(path.read_text())['annotations']['superseded_citations'], [old])

    def test_retired_member_stays_when_an_unrelated_active_binding_requires_it(self):
        old = dict(evidence_id='E-' + sha256(b'stable-record|glasgow-99').hexdigest()[:16],
                   person='glasgow-99', assertion='Earlier candidate', claims=[])
        for binding in ('manual-citation', 'other-entry-citation', 'other-entry-record'):
            with self.subTest(binding=binding):
                citations, records = [old], []
                if binding.endswith('citation'):
                    evidence_id = ('manual-note' if binding == 'manual-citation' else
                                   'E-' + sha256(b'other-entry|glasgow-99').hexdigest()[:16])
                    citations.append(dict(evidence_id=evidence_id, person='glasgow-99',
                                          assertion='Independent binding remains.', claims=[]))
                else:
                    records.append(dict(id='other-entry', person='glasgow-99', year=1780, date='1780'))
                self.source.update(members=['glasgow-99'], citations=citations, records=records)
                self.put('www/assets/v3/sources/' + self.source['id'] + '.json', self.source)
                source = plan(self.root, ['new-canonical-id'])[self.web / 'assets/v3/sources' / (self.source['id'] + '.json')]
                self.assertIn('glasgow-99', source['members'])
                self.assertNotIn(old, source['citations'])
                self.assertEqual(source['annotations']['superseded_citations'], [old])
                for citation in citations[1:]:
                    self.assertIn(citation, source['citations'])
                for record in records:
                    self.assertIn(record, source['records'])

    def test_retiring_generated_citation_with_attached_claims_fails_before_writes(self):
        self.source['citations'] = [dict(
            evidence_id='E-' + sha256(b'stable-record|glasgow-99').hexdigest()[:16],
            person='glasgow-99', assertion='Reviewed claim', claims=[{'id': 'manual-claim'}])]
        self.put('www/assets/v3/sources/' + self.source['id'] + '.json', self.source)
        path = self.web / 'assets/v3/sources' / (self.source['id'] + '.json')
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'attached claims; review required'):
            apply(self.root, ['new-canonical-id'], refresh_sources=False)
        self.assertEqual(path.read_bytes(), before)

    def test_source_only_candidate_links_are_clickable_without_person_assignment(self):
        self.canonical.update(profiles={}, note='Compare [Janet <&>](/people/glasgow-32.html) only; no event assigned. '
                              '[Original](https://example.org/record?id=1&part=2)')
        self.put('research/canonical_records.json', [self.canonical])
        writes = plan(self.root, ['new-canonical-id'])
        page = writes[self.web / 'sources' / self.source['id'] / 'index.html']
        anchor = '<a href="/people/glasgow-32.html">Janet &lt;&amp;&gt;</a>'
        # Both record note and repeated citation assertion use the safe renderer.
        self.assertEqual(page.count(anchor), 2)
        self.assertIn('<a href="https://example.org/record?id=1&amp;part=2">Original</a>', page)
        record = writes[self.web / 'data/records-index.json'][1]
        source = writes[self.web / 'assets/v3/sources' / (self.source['id'] + '.json')]
        self.assertEqual(record['profile_context'], {})
        self.assertEqual(record['catalogue_id'], '')
        self.assertEqual(source['members'], [])
        self.assertTrue(all(not c['person'] for c in source['citations']))

    def test_source_note_links_reject_unsafe_or_unverified_targets_and_escape_html(self):
        from html.parser import HTMLParser
        from tools.ingest_canonical_records import source_page
        class Tags(HTMLParser):
            def __init__(self):
                super().__init__()
                self.tags = []
                self.links = []
            def handle_starttag(self, tag, attrs):
                self.tags.append(tag)
                if tag == 'a':
                    self.links.append(dict(attrs).get('href'))
        note = ('[js](javascript:alert) [data](data:text/html,x) [relative](//evil.example/x) '
                '[missing](/people/glasgow-999.html) [traversal](/people/../glasgow-32.html) '
                '[query](/people/glasgow-32.html?redirect=evil) [credentials](https://u:p@example.org/x) '
                '<script>alert(1)</script><img src=x onerror=alert(1)><a href="//evil.example">raw</a>')
        self.canonical.update(profiles={}, note=note)
        self.put('research/canonical_records.json', [self.canonical])
        page = plan(self.root, ['new-canonical-id'])[self.web / 'sources' / self.source['id'] / 'index.html']
        parsed = Tags(); parsed.feed(page)
        self.assertNotIn('script', parsed.tags)
        self.assertNotIn('img', parsed.tags)
        self.assertFalse(any(href and (href.startswith(('javascript:', 'data:', '//', '/people/'))
                                      or 'u:p@' in href) for href in parsed.links))
        self.assertIn('&lt;script&gt;', page)
        # An existing file cannot become a local link without a supplied site root.
        doc = {**self.source, 'records': [{'note': '[Candidate](/people/glasgow-32.html)'}]}
        self.assertNotIn('href="/people/glasgow-32.html"', source_page(self.shell, doc))

    def test_search_result_does_not_claim_transcript_locality(self):
        self.canonical.update(
            status='Search result only; transcript uninspected',
            record_precision='Search-result locality; transcript uninspected',
        )
        self.put('research/canonical_records.json', [self.canonical])
        writes = plan(self.root, ['new-canonical-id'])
        record = next(r for r in writes[self.web / 'data/records-index.json']
                      if r['record_id'] == 'stable-record')
        self.assertEqual(record['record_precision'],
                         'Search-result locality; transcript uninspected')
        page = writes[self.web / 'sources' / self.source['id'] / 'index.html']
        self.assertIn('Search result only; transcript uninspected', page)
        self.assertIn('Original reading', page)

    def test_second_apply_is_idempotent(self):
        first = apply(self.root, ['new-canonical-id'], refresh_sources=False)
        self.assertGreater(first['changed_files'], 0)
        self.assertEqual(apply(self.root, ['new-canonical-id'], refresh_sources=False)['changed_files'], 0)

    def test_reviewed_original_and_history_quality_survive_all_public_views(self):
        for reviewed, expected in [('original_manuscript', 'original'),
                                   ('original_register', 'original'),
                                   ('late_compiled_history', 'secondary'),
                                   ('derivative_transcription', 'derivative')]:
            with self.subTest(reviewed=reviewed):
                self.canonical.update(source_quality=reviewed, source_title='Exact archival citation')
                self.put('research/canonical_records.json', [self.canonical])
                writes = plan(self.root, ['new-canonical-id'])
                record = writes[self.web / 'data/records-index.json'][1]
                compact = writes[self.web / 'assets/research/record-index.json'][1]
                source = writes[self.web / 'assets/v3/sources' / (self.source['id'] + '.json')]
                self.assertEqual(record['supporting_source_quality'], expected)
                self.assertEqual(compact['quality'], expected)
                self.assertEqual(source['citations'][0]['quality'], expected)
                self.assertEqual(record['source_title'], 'Exact archival citation')
                self.assertEqual(compact['title'], 'Exact archival citation')
                self.assertEqual(source['citations'][0]['source']['title'], 'Exact archival citation')
                self.assertEqual(source['title'], 'Maintained title')

    def test_new_source_uses_the_citation_title_not_the_family_assessment(self):
        self.canonical.update(source_title='Exact archival citation', source_url='https://example.org/new')
        self.canonical.pop('provider_record_id')
        self.put('research/canonical_records.json', [self.canonical])
        writes = plan(self.root, ['new-canonical-id'])
        record = writes[self.web / 'data/records-index.json'][-1]
        source = writes[self.web / 'assets/v3/sources' / (record['document_id'] + '.json')]
        self.assertEqual(source['title'], 'Exact archival citation')

    def test_explicit_title_correction_keeps_identity_and_labels_earlier_reading(self):
        self.canonical.update(source_title='Corrected archival title',
                              source_title_supersedes='Maintained title',
                              source_title_correction_reason='Both originals confirm the corrected name.')
        self.put('research/canonical_records.json', [self.canonical])
        self.source['records'] = [dict(id='new-canonical-id', year=1784, date='1784')]
        self.source['citations'] = [dict(evidence_id='earlier-citation', person='glasgow-32',
                                       assertion='Earlier contributor reading.',
                                       source={'title': 'Maintained title'})]
        self.put('www/assets/v3/sources/' + self.source['id'] + '.json', self.source)
        self.put('www/sources/' + self.source['id'] + '/index.html', self.shell.replace(
            '</main>', '<!-- static-source-evidence:start -->Stale evidence<!-- static-source-evidence:end --></main>'))
        writes = plan(self.root, ['new-canonical-id'])
        source = writes[self.web / 'assets/v3/sources' / (self.source['id'] + '.json')]
        self.assertEqual(source['title'], 'Corrected archival title')
        self.assertEqual([r['id'] for r in source['records']], ['stable-record'])
        self.assertEqual(source['transcription'], 'Preserved original reading')
        self.assertTrue(source['citations'][0]['type'].startswith('Earlier source reading, superseded'))
        page = writes[self.web / 'sources' / self.source['id'] / 'index.html']
        self.assertIn('Earlier reading, superseded:', page)
        self.assertIn('Earlier contributor reading.', page)
        self.assertNotIn('Stale evidence', page)
        self.assertIn('Earlier source reading, superseded', page)
        apply(self.root, ['new-canonical-id'], refresh_sources=False)
        self.assertEqual(apply(self.root, ['new-canonical-id'], refresh_sources=False)['changed_files'], 0)

    def test_title_correction_rejects_unexpected_maintained_title_before_writing(self):
        self.canonical.update(source_title='Corrected title', source_title_supersedes='Different old title',
                              source_title_correction_reason='Reviewed correction.')
        self.put('research/canonical_records.json', [self.canonical])
        path = self.web / 'assets/v3/sources' / (self.source['id'] + '.json')
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'source-title correction'):
            apply(self.root, ['new-canonical-id'], refresh_sources=False)
        self.assertEqual(path.read_bytes(), before)

    def test_discovery_retired_subject_keeps_corrected_canonical_lookup(self):
        target = 'Glasgow-32'
        retired = 'record-prior-naval-person'
        url = 'https://discovery.nationalarchives.gov.uk/details/r/C10568938'
        self.canonical.update(source_url=url, retired_catalogue_id=retired,
                              canonical_profile_id=target, source_quality='derivative')
        self.source['url'] = url
        self.put('research/canonical_records.json', [self.canonical])
        self.put('www/assets/v3/sources/' + self.source['id'] + '.json', self.source)
        self.put('www/data/records-index.json', [self.unrelated,
                 {'record_id': 'stable-record', 'source_url': url, 'profile_ids': target}])
        alias = self.web / 'assets/research/records/new-canonical-id.json'
        prior = {'record_id': 'new-canonical-id', 'source_url': url, 'profile_ids': retired}
        self.put(alias.relative_to(self.root), prior)
        writes = plan(self.root, ['new-canonical-id'])
        self.assertEqual(writes[alias]['canonical_record_id'], 'stable-record')
        self.assertEqual(writes[alias]['profile_ids'], target)
        self.assertEqual(writes[alias]['supporting_source_quality'], 'derivative')
        self.assertEqual(writes[self.web / 'data/records-index.json'][0], self.unrelated)
        apply(self.root, ['new-canonical-id'], refresh_sources=False)
        self.assertEqual(apply(self.root, ['new-canonical-id'], refresh_sources=False)['changed_files'], 0)
        self.put(alias.relative_to(self.root), {**prior, 'profile_ids': 'different-subject'})
        self.assertNotIn(alias, plan(self.root, ['new-canonical-id']))

    def test_retained_record_identity_replaces_its_earlier_canonical_alias(self):
        url = 'https://example.org/register/page1'
        self.canonical['source_url'] = url
        self.canonical.pop('provider_record_id')
        self.put('research/canonical_records.json', [self.canonical])
        self.source['url'] = url
        self.put('www/assets/v3/sources/' + self.source['id'] + '.json', self.source)
        self.put('www/data/records-index.json', [self.unrelated,
            dict(record_id='stable-record', source_url=url, profile_ids='Glasgow-32'),
            dict(record_id='new-canonical-id', source_url=url, profile_ids='Glasgow-99')])
        self.put('www/assets/research/record-index.json', [dict(id='stable-record'), dict(id='new-canonical-id')])
        writes = plan(self.root, ['new-canonical-id'])
        self.assertEqual([r['record_id'] for r in writes[self.web / 'data/records-index.json']], ['unrelated', 'stable-record'])
        self.assertEqual([r['id'] for r in writes[self.web / 'assets/research/record-index.json']], ['stable-record'])

    def test_reviewed_will_category_reaches_full_and_compact_indexes(self):
        self.canonical.update(record_category='Wills and probate',
                              association='James Glasgow, nephew in a will abstract')
        self.put('research/canonical_records.json', [self.canonical])
        writes = plan(self.root, ['new-canonical-id'])
        record = writes[self.web / 'data/records-index.json'][1]
        compact = writes[self.web / 'assets/research/record-index.json'][1]
        self.assertEqual(record['record_category'], 'Wills and probate')
        self.assertEqual(compact['category'], 'Wills and probate')

    def test_anonymous_record_does_not_invent_person(self):
        self.canonical['profiles'] = {}
        self.put('research/canonical_records.json', [self.canonical])
        record = plan(self.root, ['new-canonical-id'])[self.web / 'data/records-index.json'][1]
        self.assertEqual(record['catalogue_id'], '')
        self.assertTrue(record['person_url'].startswith('/sources/'))

    def test_unpublished_draft_profile_is_refused_unless_deferred(self):
        self.canonical['profiles'] = {'record-draft-1': {'role': 'Subject'}}
        self.put('research/canonical_records.json', [self.canonical])
        with self.assertRaisesRegex(ValueError, 'not public'):
            plan(self.root, ['new-canonical-id'])
        record = plan(self.root, ['new-canonical-id'], defer_unpublished_profiles=True)[self.web / 'data/records-index.json'][1]
        self.assertEqual(record['pending_profile_ids'], ['record-draft-1'])
        self.assertEqual(record['catalogue_id'], '')
        self.assertTrue(record['person_url'].startswith('/sources/'))
        self.assertIn('not yet published', record['note'])

    def test_unreviewed_or_nonpublic_context_aborts_before_writes(self):
        self.canonical.pop('reviewed_on')
        self.put('research/canonical_records.json', [self.canonical])
        with self.assertRaises(ValueError):
            plan(self.root, ['new-canonical-id'])
        self.assertEqual((self.web / 'records/index.html').read_text(), self.shell)

    def test_duplicate_existing_provider_identity_fails_closed(self):
        self.put('www/data/records-index.json', [
            {'record_id': 'one', 'source_url': self.url},
            {'record_id': 'two', 'source_url': self.url + '&tab=this'}])
        with self.assertRaisesRegex(ValueError, 'multiple existing record IDs'):
            plan(self.root, ['new-canonical-id'])

    def use_register_page(self, existing):
        page = 'https://example.org/register/Baptisms_1834.html'
        self.canonical.update(source_url=page, provider_record_id=None)
        self.put('research/canonical_records.json', [self.canonical])
        self.put('www/data/records-index.json', [{'source_url': page, **row} for row in existing])
        return page

    def test_entries_on_one_register_page_are_told_apart_by_the_people_named(self):
        self.use_register_page([{'record_id': 'other-baptism', 'profile_ids': 'Glasgow-951 | McCaughan-222'},
                                {'record_id': 'same-entry', 'profile_ids': 'Glasgow-32'},
                                {'record_id': 'third-baptism', 'profile_ids': ['Glasgow-973']}])
        rows = plan(self.root, ['new-canonical-id'])[self.web / 'data/records-index.json']
        self.assertEqual([r['record_id'] for r in rows], ['other-baptism', 'same-entry', 'third-baptism'])
        self.assertEqual(rows[1]['profile_context'], self.canonical['profiles'])

    def test_index_page_repeated_names_keep_distinct_years_on_replay(self):
        for kind in ('Tax index', 'Testament index'):
            with self.subTest(kind=kind):
                self.use_register_page([])
                first = dict(self.canonical, record_type=kind)
                second = dict(first, year='1766', date='25 March 1766', record_id='earlier')
                self.put('research/canonical_records.json', [first, second])
                ids = [first['record_id'], second['record_id']]
                written = plan(self.root, ids)
                rows = written[self.web / 'data/records-index.json']
                self.assertEqual([r['record_id'] for r in rows], ids)
                self.assertEqual(len({r['document_id'] for r in rows}), 1)
                self.put('www/data/records-index.json', rows)
                replay = plan(self.root, ids[::-1])[self.web / 'data/records-index.json']
                self.assertEqual(replay, rows)
                self.put('research/canonical_records.json', [first, dict(first, record_id='earlier')])
                with self.assertRaisesRegex(ValueError, 'duplicate selected provider record'):
                    plan(self.root, ids)

    def test_a_new_entry_on_a_known_page_becomes_its_own_record(self):
        self.use_register_page([{'record_id': 'other-baptism', 'profile_ids': 'Glasgow-951'}])
        rows = plan(self.root, ['new-canonical-id'])[self.web / 'data/records-index.json']
        self.assertEqual([r['record_id'] for r in rows], ['other-baptism', 'new-canonical-id'])

    def test_only_a_unique_description_can_identify_an_unnamed_legacy_row(self):
        self.use_register_page([dict(record_id='old', source_title='Register', association='Second entry')])
        second = dict(self.canonical, source_title='Register', association='Second entry',
                      record_id='second', profiles={'Glasgow-33': {'role': 'Subject'}})
        self.put('research/canonical_records.json', [self.canonical, second])
        for ids in (['new-canonical-id', 'second'], ['second', 'new-canonical-id']):
            rows = plan(self.root, ids, defer_unpublished_profiles=True)[self.web / 'data/records-index.json']
            self.assertEqual([r['record_id'] for r in rows], ['old', 'new-canonical-id'])
            self.assertEqual(rows[0]['association'], 'Second entry')
        self.canonical.update(source_title='Register', association='Second entry')
        self.put('research/canonical_records.json', [self.canonical, second])
        with self.assertRaisesRegex(ValueError, 'ambiguous unnamed'):
            plan(self.root, ids, defer_unpublished_profiles=True)

    def test_two_existing_rows_for_the_same_entry_still_fail_closed(self):
        self.use_register_page([{'record_id': 'one', 'profile_ids': 'Glasgow-32'},
                                {'record_id': 'two', 'profile_ids': ['Glasgow-32']}])
        with self.assertRaisesRegex(ValueError, 'multiple existing record IDs'):
            plan(self.root, ['new-canonical-id'])

    def test_scotlandspeople_search_form_preserves_distinct_referenced_entries(self):
        url = 'https://www.scotlandspeople.gov.uk/search-records/statutory-records/stat-deaths'
        first = {**self.canonical, 'source_url': url, 'reference': '596/107'}
        second = {**first, 'record_id': 'second-canonical-id', 'reference': '581/22'}
        self.put('research/canonical_records.json', [first, second])
        self.put('www/data/records-index.json', [
            {'record_id': first['record_id'], 'source_url': url, 'profile_ids': ['Glasgow-32']}])
        self.put('www/assets/research/record-index.json', [{'id': first['record_id']}])
        result = plan(self.root, [first['record_id'], second['record_id']])
        rows = result[self.web / 'data/records-index.json']
        self.assertEqual([row['record_id'] for row in rows], [first['record_id'], second['record_id']])
        self.assertEqual(len({row['document_id'] for row in rows}), 1)

    def test_shared_image_uses_the_unique_record_owner_for_each_entry(self):
        url = self.use_register_page([])
        first = self.canonical
        second = {**first, 'record_id': 'second-entry', 'profiles': {
            'Glasgow-33': {'role': 'Second baptism on the same page'}}}
        self.put('research/canonical_records.json', [first, second])
        self.put('www/data/catalogue-search-index.json', [
            {'id': 'glasgow-32', 'name': 'Agnes Glasgow', 'profile_ids': ['Glasgow-32']},
            {'id': 'glasgow-33', 'name': 'Mary Glasgow', 'profile_ids': ['Glasgow-33']}])
        self.put('www/people/glasgow-33.html', self.shell)
        documents = []
        for i, row in enumerate((first, second, None), 1):
            sid = f's-{i:016d}'
            doc = {**self.source, 'id': sid, 'url': url,
                   'records': [{'id': row['record_id']}] if row else []}
            documents.append(doc)
            self.put(f'www/assets/v3/sources/{sid}.json', doc)
            self.put(f'www/sources/{sid}/index.html', self.shell)
        self.put('www/assets/v3/source-index.json', documents)
        result = plan(self.root, [first['record_id'], second['record_id']])
        rows = result[self.web / 'data/records-index.json']
        self.assertEqual([row['document_id'] for row in rows], [doc['id'] for doc in documents[:2]])
        self.assertNotIn(self.web / f"assets/v3/sources/{documents[2]['id']}.json", result)
        documents[2]['records'] = documents[0]['records']
        self.put(f"www/assets/v3/sources/{documents[2]['id']}.json", documents[2])
        with self.assertRaisesRegex(ValueError, 'ambiguous existing exact-URL'):
            plan(self.root, [first['record_id']])

    def test_general_archive_portal_does_not_join_records_or_claim_an_unrelated_citation(self):
        urls = ('https://www.scotlandspeople.gov.uk/', 'https://apps.proni.gov.uk/ProniNames_IE/SearchPage.aspx',
                'https://guide.msa.maryland.gov/pages/item.aspx?ID=CM335-14')
        for url in urls:
            with self.subTest(url=url):
                first = {**self.canonical, 'source_url': url, 'provider_record_id': None}
                second = {**first, 'record_id': 'second-entry'}
                self.put('research/canonical_records.json', [first, second])
                self.put('www/data/records-index.json', [])
                self.put('www/assets/research/record-index.json', [])
                old = {**self.source, 'url': url, 'records': [{'id': 'unrelated'}]}
                self.put('www/assets/v3/source-index.json', [{**old, 'records': 1, 'citations': 0}])
                self.put(f"www/assets/v3/sources/{old['id']}.json", old)
                ids = [first['record_id'], second['record_id']]
                apply(self.root, ids, refresh_sources=False)
                original = json.loads((self.web / 'data/records-index.json').read_text())
                self.assertEqual(len({row['document_id'] for row in original}), 2)
                self.assertNotIn(old['id'], {row['document_id'] for row in original})
                replay = plan(self.root, ids)
                self.assertEqual(replay[self.web / 'data/records-index.json'], original)
                self.assertNotIn(self.web / f"assets/v3/sources/{old['id']}.json", replay)

    def test_maryland_manuscript_item_is_not_a_microfilm_volume(self):
        url = 'https://guide.msa.maryland.gov/pages/item.aspx?ID=S1005-5-15'
        first = {**self.canonical, 'source_url': url, 'provider_record_id': None}
        second = {**first, 'record_id': 'duplicate-answer'}
        self.put('research/canonical_records.json', [first, second])
        with self.assertRaisesRegex(ValueError, 'duplicate selected provider record'):
            plan(self.root, [first['record_id'], second['record_id']])

    def test_newspaper_issue_and_page_keep_the_existing_citation(self):
        url = 'https://www.findmypast.co.uk/image-viewer?issue=BL%2F0000970%2F18491005&page=3'
        self.canonical.update(source_url=url, provider_record_id='5 October 1849, p. 3')
        self.put('research/canonical_records.json', [self.canonical])
        self.put(f"www/assets/v3/sources/{self.source['id']}.json", {**self.source, 'url': url})
        result = plan(self.root, [self.canonical['record_id']])
        self.assertEqual(result[self.web / 'data/records-index.json'][-1]['document_id'], self.source['id'])

    def test_a_new_source_page_keeps_the_standard_reader_container(self):
        self.put('www/assets/v3/source-index.json', [])
        rows = plan(self.root, ['new-canonical-id'])
        page = next(text for path, text in rows.items() if path.name == 'index.html' and 'sources/s-' in path.as_posix())
        self.assertEqual(page.count('<div id="v3-reader"'), 1)
        self.assertLess(page.index('canonical-record-ingest:end'), page.index('<div id="v3-reader"'))

    def test_repair_layout_adds_the_reader_once_to_pages_without_it(self):
        from tools.ingest_canonical_records import repair_layout
        self.put('www/sources/' + self.source['id'] + '/index.html', '<html><main id="main">Old</main></html>')
        self.assertEqual(repair_layout(self.root), ['sources/' + self.source['id'] + '/index.html'])
        self.assertEqual(repair_layout(self.root), [])
        text = (self.web / 'sources' / self.source['id'] / 'index.html').read_text()
        self.assertIn('Open the cited archive', text)

    def test_duplicate_existing_source_url_ids_remain_ambiguous(self):
        duplicate_id = 's-2222222222222222'
        self.put('www/assets/v3/source-index.json', [
            {'id': self.source['id'], 'title': self.source['title']},
            {'id': duplicate_id, 'title': 'Duplicate provider source'}])
        self.put('www/assets/v3/sources/' + duplicate_id + '.json', {
            **self.source, 'id': duplicate_id, 'title': 'Duplicate provider source'})
        with self.assertRaisesRegex(ValueError, 'ambiguous existing exact-URL source IDs'):
            plan(self.root, ['new-canonical-id'])

    def test_reviewed_findmypast_url_wins_without_removing_wikitree_citation_variant(self):
        variant_id = 's-2222222222222222'
        reviewed_path = self.web / 'assets/v3/sources' / (self.source['id'] + '.json')
        variant_path = self.web / 'assets/v3/sources' / (variant_id + '.json')
        self.source['url'] = self.canonical['source_url']
        variant = {**self.source, 'id': variant_id, 'url': self.url,
                   'citations': [{'person': 'glasgow-32', 'evidence_id': 'E-0123456789ab'}]}
        self.put('www/assets/v3/source-index.json', [
            {'id': self.source['id'], 'title': self.source['title']},
            {'id': variant_id, 'title': variant['title']}])
        self.put(str(reviewed_path.relative_to(self.root)), self.source)
        self.put(str(variant_path.relative_to(self.root)), variant)
        self.put('www/sources/' + variant_id + '/index.html', self.shell)
        plan_result = plan(self.root, ['new-canonical-id'])
        self.assertEqual(plan_result[reviewed_path]['records'][0]['id'], 'stable-record')
        self.assertNotIn(variant_path, plan_result)

        variant['records'] = [{'id': 'another-record'}]
        self.put(str(variant_path.relative_to(self.root)), variant)
        with self.assertRaisesRegex(ValueError, 'ambiguous existing exact-URL source IDs'):
            plan(self.root, ['new-canonical-id'])

    def test_generated_source_id_collision_is_checked_lazily(self):
        url = 'https://example.org/new-reviewed-source'
        sid = 's-' + sha256(url.encode()).hexdigest()[:16]
        self.canonical.update(source_url=url)
        self.canonical.pop('provider_record_id')
        self.put('research/canonical_records.json', [self.canonical])
        self.put('www/assets/v3/source-index.json', [{'id': sid, 'title': 'Unrelated collision'}])
        self.put('www/assets/v3/sources/' + sid + '.json', {
            'id': sid, 'title': 'Unrelated collision', 'url': 'https://example.org/old-source',
            'records': [], 'citations': [], 'members': []})
        with self.assertRaisesRegex(ValueError, 'Source ID collision'):
            plan(self.root, ['new-canonical-id'])

    def test_unrelated_source_rows_and_details_survive(self):
        old = {'id': 's-1111111111111111', 'title': 'Unrelated source', 'members': ['another-person'],
               'records': 7, 'citations': 9, 'from': 1700, 'custom': 'retain'}
        source = {**old, 'url': 'https://example.org/old-source', 'records': [], 'citations': []}
        self.put('www/assets/v3/source-index.json', [old, {'id': self.source['id'], 'title': self.source['title']}])
        self.put('www/assets/v3/sources/' + old['id'] + '.json', source)
        writes = plan(self.root, ['new-canonical-id'])
        self.assertEqual(writes[self.web / 'assets/v3/source-index.json'][0], old)
        self.assertNotIn(self.web / 'assets/v3/sources' / (old['id'] + '.json'), writes)

    def test_provider_id_must_agree_with_url(self):
        self.canonical['provider_record_id'] = 'R_other'
        self.put('research/canonical_records.json', [self.canonical])
        with self.assertRaisesRegex(ValueError, 'disagrees'):
            plan(self.root, ['new-canonical-id'])

    def test_collection_uses_record_year_and_jurisdiction_not_collection_span(self):
        self.source['title'] = 'Scotland, Parish Births & Baptisms 1564-1929'
        self.put('www/assets/v3/sources/' + self.source['id'] + '.json', self.source)
        self.canonical['place'] = 'Birmingham, England'
        self.put('research/canonical_records.json', [self.canonical])
        apply(self.root, ['new-canonical-id'], refresh_sources=False)
        row = build_index(self.web)[0]
        self.assertEqual(row['year'], 1784)
        self.assertEqual(row['years'], [1784])
        self.assertEqual(row['countries'], ['England'])
        self.assertEqual(row['year_basis'], 'record year')

    def test_wholly_dated_source_preserves_maintained_source_bounds(self):
        self.put('www/assets/v3/source-index.json', [
            {'id': self.source['id'], 'title': self.source['title'], 'members': [],
             'records': 0, 'citations': 0, 'from': 1700, 'to': 1800}])
        source = plan(self.root, ['new-canonical-id'])[self.web / 'assets/v3/source-index.json'][0]
        self.assertEqual((source['from'], source['to']), (1700, 1800))

    def test_source_reader_append_uses_secondary_heading(self):
        writes = plan(self.root, ['new-canonical-id'])
        page = writes[self.web / 'sources' / self.source['id'] / 'index.html']
        self.assertIn('<h2>Maintained title</h2>', page)
        self.assertNotIn('<h1>Maintained title</h1>', page)

    def test_glasgow_surname_does_not_override_reviewed_event_country(self):
        for country, place, label in (
                ('United States', 'Wayne County, Ohio', 'Alexander Glasgow — Ohio Obituary Index'),
                ('Ireland', 'Cork, Ireland', 'Alexander Glasgow — Irish Deaths 1864 - 1958')):
            with self.subTest(country=country):
                self.canonical.update(country=country, place=place, association=label)
                self.put('research/canonical_records.json', [self.canonical])
                record = plan(self.root, ['new-canonical-id'])[self.web / 'data/records-index.json'][1]
                self.assertEqual(record['country'], country.casefold())
                self.assertEqual(record['region'], country)
                self.assertEqual(record['record_category'], 'Deaths and burials')

    def test_event_place_precedes_collection_country_without_reviewed_country(self):
        self.canonical.update(place='Cork, Ireland', association='Alexander Glasgow — Scotland collection')
        self.put('research/canonical_records.json', [self.canonical])
        record = plan(self.root, ['new-canonical-id'])[self.web / 'data/records-index.json'][1]
        self.assertEqual(record['country'], 'ireland')

    def test_a_surname_and_a_city_are_not_jurisdictions_or_event_types(self):
        self.canonical.update(place='', association='John Glasgow, Edinburgh merchant', year='1719')
        self.put('research/canonical_records.json', [self.canonical])
        row = plan(self.root, ['new-canonical-id'])[self.web / 'data/records-index.json'][1]
        self.assertEqual((row['country'], row['record_category'], row['filter_year']), ('other', 'Other records', 1719))
        for year in ['c. 1719', '1719?', '2999', '0000', '1719.0']:
            self.put('research/canonical_records.json', [dict(self.canonical, year=year)])
            with self.assertRaisesRegex(ValueError, 'historical record year'):
                plan(self.root, ['new-canonical-id'])

    def test_record_replay_only_follows_an_explicit_active_public_merge(self):
        old, new = 'record-older', 'glasgow-32'
        full = [{'record_id': 'r', 'catalogue_id': old, 'person_url': f'/people/{old}.html'}]
        brief = [{'id': 'r', 'p': new, 'native_merge_original_person': old}]
        public = [{'id': new}]
        receipt = {'id': old, 'native_merge_redirect': new, 'redirect_to': '/people/unrelated.json'}
        self.put('www/people/record-older.json', receipt)
        reconcile_record_subjects(self.web, full, brief, public)
        self.assertEqual(old, full[0]['catalogue_id'])
        self.put('www/people/record-older.json', dict(receipt, redirect_to=f'/people/{new}.json'))
        reconcile_record_subjects(self.web, full, brief, [])
        self.assertEqual(old, full[0]['catalogue_id'])
        reconcile_record_subjects(self.web, full, brief, public)
        self.assertEqual((new, old), (full[0]['catalogue_id'], full[0]['native_merge_original_person']))
        self.assertEqual(f'/people/{new}.html', full[0]['person_url'])
        reconcile_record_subjects(self.web, full, brief, [*public, {'id': old}])
        self.assertEqual([{'record_id': 'r', 'catalogue_id': old, 'person_url': f'/people/{old}.html'}], full)
        self.assertEqual([{'id': 'r', 'p': old}], brief)

    def test_event_review_requires_the_right_profile_and_an_unambiguous_entry(self):
        source = dict(self.canonical, event_role='child born (indexed birth)')
        other = dict(source, record_id='second', profiles={'Glasgow-33': {'role': 'Another child'}})
        event = dict(source_url=source['source_url'], p='glasgow-32')
        missing = dict(source, profiles={'Glasgow-32': None})
        self.assertEqual(reviewed_event_rows([event], [missing]), [event])
        self.assertEqual(reviewed_event_rows([event], [source, other])[0]['event_type'], 'birth_index')
        other['profiles'] = source['profiles']
        self.assertEqual(reviewed_event_rows([event], [source, other]), [event])
        exact = dict(event, record_id='second')
        self.assertEqual(reviewed_event_rows([exact], [source, other])[0]['event_type'], 'birth_index')
        portal = 'https://www.scotlandspeople.gov.uk/'
        event['source_url'] = portal
        self.assertEqual(reviewed_event_rows([event], [dict(source, source_url=portal)]), [event])

    def test_reviewed_override_can_withhold_structured_year_and_country(self):
        apply(self.root, ['new-canonical-id'], refresh_sources=False)
        override = {'sources': [{'id': self.source['id'],
                                'title_sha256': sha256(self.source['title'].encode()).hexdigest(),
                                'years': [], 'countries': []}]}
        original_read, original_exists = Path.read_text, Path.exists
        def read(path, *args, **kwargs):
            return json.dumps(override) if path.name == 'census-reference-overrides.json' else original_read(path, *args, **kwargs)
        def exists(path):
            return path.name == 'census-reference-overrides.json' or original_exists(path)
        with patch.object(Path, 'read_text', read), patch.object(Path, 'exists', exists):
            row = build_index(self.web)[0]
        self.assertIsNone(row['year'])
        self.assertEqual(row['years'], [])
        self.assertEqual(row['countries'], [])
        self.assertEqual(row['year_basis'], 'reviewed citation title')

    def test_replay_requires_explicit_boolean_opt_in(self):
        ignored = {**self.canonical, 'record_id': 'ignored', 'publish_to_record_index': 'true'}
        self.canonical['publish_to_record_index'] = True
        self.put('research/canonical_records.json', [ignored, self.canonical])
        result = publish_reviewed(self.root)
        self.assertEqual(result['selected_records'], 1)
        rows = json.loads((self.web / 'data/records-index.json').read_text())
        self.assertNotIn('ignored', [row['record_id'] for row in rows])
        self.assertEqual(publish_reviewed(self.root)['changed_files'], 0)

    def test_no_opt_ins_does_not_require_or_mutate_generated_site(self):
        self.put('research/canonical_records.json', [{'record_id': 'old-unreviewed-record'}])
        before = (self.web / 'records/index.html').read_text()
        with patch('tools.ingest_canonical_records.apply') as mutation:
            self.assertEqual(publish_reviewed(self.root), {'selected_records': 0, 'changed_files': 0})
        mutation.assert_not_called()
        self.assertEqual((self.web / 'records/index.html').read_text(), before)

    def test_replay_lists_unpublished_draft_record_without_link(self):
        self.canonical['publish_to_record_index'] = True
        self.canonical['profiles'] = {'record-draft-1': {'role': 'Subject'}}
        self.put('research/canonical_records.json', [self.canonical])
        self.assertEqual(publish_reviewed(self.root)['selected_records'], 1)
        row = next(r for r in json.loads((self.web / 'data/records-index.json').read_text())
                   if r.get('pending_profile_ids'))
        self.assertEqual(row['pending_profile_ids'], ['record-draft-1'])
        self.assertEqual(row['catalogue_id'], '')

    def test_opt_in_does_not_bypass_review_guard(self):
        self.canonical['publish_to_record_index'] = True
        self.canonical.pop('reviewed_on')
        self.put('research/canonical_records.json', [self.canonical])
        before = (self.web / 'data/records-index.json').read_text()
        with self.assertRaises(ValueError):
            publish_reviewed(self.root)
        self.assertEqual((self.web / 'data/records-index.json').read_text(), before)


    def test_later_event_for_sourced_historical_person_is_allowed(self):
        self.canonical.update(year=1901, date='1901', historical_basis={
            'latest_birth_year': 1799, 'source_url': 'https://example.org/birth-1799'})
        self.put('research/canonical_records.json', [self.canonical])
        record = plan(self.root, ['new-canonical-id'])[self.web / 'data/records-index.json'][1]
        self.assertEqual(record['filter_year'], 1901)
        self.assertEqual(record['historical_basis'], self.canonical['historical_basis'])

    def test_later_event_requires_independent_sourced_historical_bound(self):
        for basis in (None, {'latest_birth_year': 1799},
                      {'latest_birth_year': 1799, 'source_url': 'file:///private/capture'},
                      {'latest_birth_year': date.today().year - 120, 'source_url': 'https://example.org/birth'},
                      {'latest_birth_year': 1910, 'source_url': 'https://example.org/birth'},
                      {'latest_birth_year': True, 'source_url': 'https://example.org/birth'}):
            with self.subTest(basis=basis):
                self.canonical.update(year=1901, historical_basis=basis)
                self.put('research/canonical_records.json', [self.canonical])
                with self.assertRaisesRegex(ValueError, 'sourced historical birth bound'):
                    plan(self.root, ['new-canonical-id'])

    def test_later_event_never_bypasses_living_or_future_guards(self):
        self.canonical.update(year=1901, historical_basis={
            'latest_birth_year': 1799, 'source_url': 'https://example.org/birth'})
        for change in ({'living': True}, {'likely_living': True}, {'private': True},
                       {'year': date.today().year + 1}):
            with self.subTest(change=change):
                self.put('research/canonical_records.json', [{**self.canonical, **change}])
                with self.assertRaises(ValueError):
                    plan(self.root, ['new-canonical-id'])

    def undated(self):
        self.canonical.update(year=None, date_status='undated', date='Undated',
                              historical_basis={'latest_event_year': 1784,
                                                'source_url': 'https://example.org/event-1784',
                                                'reason': 'A separately dated public parish entry bounds this occurrence.'})
        self.put('research/canonical_records.json', [self.canonical])

    def test_reviewed_undated_publish_replay_keeps_null_years_and_source_ids(self):
        self.undated()
        self.canonical['publish_to_record_index'] = True
        self.canonical['source_title'] = 'Scotland, Parish Births & Baptisms 1564-1929'
        self.put('research/canonical_records.json', [self.canonical])
        result = publish_reviewed(self.root)
        self.assertEqual(result['selected_records'], 1)
        record = json.loads((self.web / 'data/records-index.json').read_text())[1]
        compact = json.loads((self.web / 'assets/research/record-index.json').read_text())[1]
        self.assertEqual(record['record_id'], 'stable-record')
        self.assertEqual(record['document_id'], self.source['id'])
        self.assertEqual((record['year'], record['filter_year'], compact['y']), ('Undated', None, None))
        self.assertEqual(compact['year'], 'Undated')
        self.assertEqual(record['date_status'], 'undated')
        source = json.loads((self.web / 'assets/v3/source-index.json').read_text())[0]
        doc = json.loads((self.web / 'assets/v3/sources' / (self.source['id'] + '.json')).read_text())
        self.assertEqual((source['from'], source['to'], source['date_basis']), (None, None, 'reviewed undated'))
        self.assertIsNone(doc['records'][0]['year'])
        collection = build_index(self.web)[0]
        self.assertIsNone(collection['year'])
        self.assertEqual(collection['years'], [])
        self.assertEqual(collection['year_basis'], 'reviewed undated')
        self.assertEqual(publish_reviewed(self.root)['changed_files'], 0)

    def test_undated_label_and_sourced_birth_bound(self):
        self.undated()
        self.canonical['date'] = 'Undated parish occurrence'
        self.canonical['historical_basis'] = {'latest_birth_year': 1780,
                                              'source_url': 'https://example.org/birth-1780',
                                              'explanation': 'The named person has an independently indexed 1780 birth.'}
        self.put('research/canonical_records.json', [self.canonical])
        record = plan(self.root, ['new-canonical-id'])[self.web / 'data/records-index.json'][1]
        self.assertEqual(record['year'], 'Undated parish occurrence')
        self.assertIsNone(record['filter_year'])

    def test_undated_census_collection_title_cannot_supply_event_year(self):
        self.undated()
        self.source['title'] = 'Scotland Census 1881 collection'
        self.put('www/assets/v3/sources/' + self.source['id'] + '.json', self.source)
        apply(self.root, ['new-canonical-id'], refresh_sources=False)
        collection = build_index(self.web)[0]
        self.assertEqual(collection['year_basis'], 'reviewed undated')
        self.assertIsNone(collection['year'])
        self.assertEqual(collection['years'], [])

    def test_mixed_source_retains_only_actual_dated_record_year(self):
        self.undated()
        self.source['records'] = [{'id': 'older', 'year': 1790, 'date': '1790', 'country': 'Scotland'}]
        self.put('www/assets/v3/sources/' + self.source['id'] + '.json', self.source)
        writes = plan(self.root, ['new-canonical-id'])
        source = writes[self.web / 'assets/v3/source-index.json'][0]
        doc = writes[self.web / 'assets/v3/sources' / (self.source['id'] + '.json')]
        self.assertEqual((source['from'], source['to']), (1790, 1790))
        self.assertEqual(doc['date_basis'], 'reviewed record years with undated records')
        apply(self.root, ['new-canonical-id'], refresh_sources=False)
        collection = build_index(self.web)[0]
        self.assertEqual((collection['year'], collection['years']), (1790, [1790]))

    def test_undated_requires_explicit_safe_historical_bound(self):
        self.undated()
        good = dict(self.canonical)
        invalid = [
            {'year': None, 'date_status': None}, {'year': None, 'date_status': 'undated', 'historical_basis': None},
            {'year': None, 'date_status': 'undated', 'historical_basis': {'latest_event_year': 1901, 'source_url': 'https://example.org/x', 'reason': 'Bound'}},
            {'year': None, 'date_status': 'undated', 'historical_basis': {'latest_event_year': True, 'source_url': 'https://example.org/x', 'reason': 'Bound'}},
            {'year': None, 'date_status': 'undated', 'historical_basis': {'latest_birth_year': date.today().year - 120, 'source_url': 'https://example.org/x', 'reason': 'Bound'}},
            {'year': None, 'date_status': 'undated', 'historical_basis': {'latest_event_year': 1784, 'source_url': 'file:///private/capture', 'reason': 'Bound'}},
            {'year': None, 'date_status': 'undated', 'historical_basis': {'latest_event_year': 1784, 'source_url': 'https://example.org/x', 'reason': '  '}},
            {'year': False}, {'year': date.today().year + 1},
        ]
        for change in invalid:
            with self.subTest(change=change):
                self.put('research/canonical_records.json', [{**good, **change}])
                with self.assertRaises(ValueError):
                    plan(self.root, ['new-canonical-id'])


if __name__ == '__main__':
    unittest.main()
