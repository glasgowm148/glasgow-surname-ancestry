import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.catalogue_search_index import profile_record_summary, refresh_profile_record_summary


class SelectedRecordSummaryTests(unittest.TestCase):
    def test_documented_record_dedupes_and_stale_flags_clear(self):
        alias = 'glasgow-4550'
        url = 'https://discovery.nationalarchives.gov.uk/details/r/C10568938'
        published = {'record_id': 'stable', 'source_url': url, 'supporting_source_quality': 'derivative',
                     'profile_context': {'Glasgow-4550': {'assessment': 'documentary'}}}
        comparison = {'record_id': 'possible', 'source_url': 'https://example.org/possible',
                      'supporting_source_quality': 'original',
                      'profile_context': {'Glasgow-4550': {'assessment': 'probable',
                                                           'timeline_group': 'Possible family records'}}}
        search = [{'id': alias, 'record_count': 0, 'has_original_record': True, 'source_qualities': ['original']},
                  {'id': 'glasgow-6', 'record_count': 7, 'has_original_record': True}]
        other = search[1].copy()
        mapped = [{'catalogue_id': alias, 'records': [{**published, 'record_id': 'earlier-alias'}]}]
        dossiers = {alias: {'evidence': [{'source_quality': 'derivative'}]}}
        profile_record_summary(search, mapped, [published, comparison], dossiers)
        self.assertEqual(search[0], {'id': alias, 'record_count': 1, 'has_original_record': False,
                                     'source_qualities': ['derivative']})
        self.assertEqual(search[1], other)

    def test_prior_mapped_original_and_distinct_entries_on_one_page_survive(self):
        alias = 'glasgow-9'
        rows = [{'id': alias, 'has_original_record': False}]
        mapped = [{'catalogue_id': alias, 'records': [{'source_url': 'https://example.org/manuscript',
                                                     'source_title': 'Original court manuscript', 'supporting_source_quality': 'unknown',
                                                     'record_id': 'mapped'}]}]
        page = {'source_url': 'https://example.org/page', 'supporting_source_quality': 'derivative',
                'profile_context': {'Glasgow-9': {'assessment': 'documentary'}}}
        dossiers = {alias: {'evidence': [{'source_quality': 'derivative'}]}}
        profile_record_summary(rows, mapped, [{**page, 'record_id': key} for key in ('one', 'two')], dossiers)
        self.assertEqual(rows[0]['record_count'], 3)
        self.assertEqual(rows[0]['source_qualities'], ['derivative', 'original'])
        self.assertTrue(rows[0]['has_original_record'])

    def test_authorized_refresh_reads_existing_public_inputs_and_is_repeatable(self):
        with TemporaryDirectory() as scratch:
            site = Path(scratch)
            for name in ('data', 'people'):
                (site / name).mkdir()
            conf = {'data/catalogue-search-index.json': [{'id': 'glasgow-9'}, {'id': 'glasgow-8'}],
                    'people/glasgow-9.json': {'id': 'Glasgow-9', 'evidence': [{'source_quality': 'derivative'}]},
                    'data/people.json': {'people': []},
                    'data/records-index.json': [{'record_id': 'id-9', 'source_url': 'https://example.org/entry',
                                                 'supporting_source_quality': 'derivative',
                                                 'profile_context': {'Glasgow-9': {'assessment': 'documentary'}}}]}
            for path, value in conf.items():
                (site / path).write_text(json.dumps(value))
            refresh_profile_record_summary(site, ['Glasgow-9'])
            result = (site / 'data/catalogue-search-index.json').read_bytes()
            refreshed = json.loads(result)
            self.assertEqual(refreshed[0]['record_count'], 1)
            self.assertEqual(refreshed[1], conf['data/catalogue-search-index.json'][1])
            refresh_profile_record_summary(site, ['Glasgow-9'])
            self.assertEqual((site / 'data/catalogue-search-index.json').read_bytes(), result)
            self.assertEqual(json.loads((site / 'data/records-index.json').read_bytes()),
                             conf['data/records-index.json'])
