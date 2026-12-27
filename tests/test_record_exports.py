import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.record_exports import record_rows, refresh_rows, write_records, NAMES
from tools.check_publication_boundary import file_capture_issues


class RecordExportTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.web = Path(directory.name)
        self.data = self.web / 'data'
        self.data.mkdir()

    def test_array_blocks_match_standard_decoding_and_reject_truncation(self):
        path = self.data / 'records-index.json'
        rows = [{'id': 'first', 'text': 'Bàrd, a "quotation"\n[]}'}, {'id': 'next', 'years': [1670, 1680]}]
        for size in (1, 3, 16, 200):
            for value in [[], rows]:
                path.write_text(json.dumps(value, indent=2, ensure_ascii=False))
                self.assertEqual(list(record_rows(path, block_size=size)), value)
            obj = {'count': 1234, 'people': rows, 'dates': ['1900', '1890'], 'ratio': 1.23e-12}
            path.write_text(json.dumps(obj, ensure_ascii=False))
            fields = {}
            self.assertEqual(list(record_rows(path, block_size=size, people_metadata=fields)), rows)
            self.assertEqual(fields, {'count': 1234, 'dates': ['1900', '1890'], 'ratio': 1.23e-12})
        for malformed in ('[{}', '[{},]', '[{}] garbage', '{}', '[1]', '[{}{}]', '[{"text": "unfinished'):
            path.write_text(malformed)
            with self.assertRaises(ValueError):
                list(record_rows(path, block_size=2))

    def test_public_downloads_keep_coordinates_only_for_an_unchanged_place(self):
        entries = [
            dict(record_id='r1', catalogue_id='one', record_location='Edinburgh', latitude='55.95',
                 supporting_source_status='candidate'),
            dict(record_id='r2', source_type='Reviewed canonical record', supporting_source_status='explicit',
                 catalogue_url='/sources/s-123/'),
        ]
        write_records(self.data, entries)
        (self.data / 'records-index.json').write_text(json.dumps([
            {k: v for k, v in row.items() if k != 'latitude'} for row in entries]))
        refreshed = list(refresh_rows(self.web))
        self.assertEqual(refreshed[0]['latitude'], '55.95')
        self.assertEqual(refreshed[1]['catalogue_url'], 'https://glasgow.phenotype.dev/sources/s-123/')
        moved = dict(entries[0], record_location='Perth')
        del moved['latitude']
        (self.data / 'records-index.json').write_text(json.dumps([moved]))
        self.assertFalse(next(refresh_rows(self.web)).get('latitude'))
        counts = write_records(self.data, refreshed)
        self.assertEqual(counts, {'records.csv': 2, 'source-gaps.csv': 1, 'source-review.csv': 1})
        for name in NAMES:
            self.assertEqual((self.data / name).read_bytes(), (self.data / (name + '.txt')).read_bytes())
            with (self.data / name).open(encoding='utf-8-sig', newline='') as handle:
                self.assertEqual(len(list(csv.DictReader(handle))), counts[name])
        before = (self.data / 'records.csv').read_bytes()
        with self.assertRaises(ValueError):
            write_records(self.data, [entries[0], entries[0]])
        self.assertEqual(before, (self.data / 'records.csv').read_bytes())

    def test_capture_checks_include_late_rows_and_download_metadata(self):
        capture = {'profile_id': 'Example-9', 'biography_wikitext': 'Restricted text', 'privacy': 35}
        for path, payload in [('data/records-index.json', [{}, {'nested': capture}]),
                              ('data/people.json', {'people': [{}, capture]}),
                              ('data/people.json', {'people': [], 'unexpected': [capture]})]:
            content = json.dumps(payload, separators=(',', ':'))
            file = self.web / path
            file.write_text(content)
            self.assertEqual(file_capture_issues(file, Path(path), content), {'Raw capture', 'Restricted capture'})
