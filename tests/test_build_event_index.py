"""Vital rows of the event index follow the dossiers (fictional data)."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools import build_event_index as index


class EventIndex(unittest.TestCase):
    def test_name_only_correction_and_qualified_review_retain_their_sources(self):
        with TemporaryDirectory() as directory:
            web = Path(directory)
            (web / 'people').mkdir()
            path = web / 'assets/research/event-index.json'
            path.parent.mkdir(parents=True)
            common = {'p': 'harrow-1', 'kind': 'personal', 'person': 'A Harrow', 'basis': 'imported_vital'}
            path.write_text(json.dumps([{**common, 'id': 'birth', 'raw_date': '1801', 'note': 'From the register'},
                                        {**common, 'id': 'death', 'raw_date': '1870'}]))
            death = {'date': '1870', 'display_date': 'Probably 1870', 'note': 'Only a transcript survives.',
                     'source_url': 'https://example.org/register', 'provenance': {'assessment_id': 'test-review'}}
            dossier = {'id': 'Harrow-1', 'name': 'Ada Harrow', 'vitals': {'birth': {'date': '1801'}, 'death': death}}
            (web / 'people/harrow-1.json').write_text(json.dumps(dossier))
            rows, _ = index.build(web)
            self.assertEqual([row['person'] for row in rows], ['Ada Harrow', 'Ada Harrow'])
            self.assertEqual(rows[0]['note'], 'From the register')
            self.assertEqual(rows[1]['date'], 'Probably 1870')
            self.assertEqual(rows[1]['source_url'], death['source_url'])
            self.assertEqual(rows[1]['vital_review'], 'test-review')
            path.write_text(json.dumps(rows))
            self.assertIsNone(index.build(web)[0])

    def test_vital_rows_are_updated_added_and_reviewed_rows_kept(self):
        with TemporaryDirectory() as directory:
            web = Path(directory)
            def put(relative, value):
                path = web / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(value))
            put('people/harrow-1.json', {'id': 'Harrow-1', 'name': 'Ada Harrow', 'vitals': {
                'birth': {'date': '1801-05-03', 'place': 'Fennick, Ayrshire', 'status': 'exact'},
                'death': {'date': '1870', 'place': 'Ohio', 'status': 'certain'}}})
            put('people/harrow-2.json', {'id': 'Harrow-2', 'name': 'Ben Harrow', 'vitals': {'birth': {'date': 'c. 1805', 'place': None}}})
            put('people/harrow-9.json', {'id': 'Harrow-9', 'likely_living': True, 'vitals': {'birth': {'date': '1990'}}})
            put('assets/research/event-index.json', [
                {'p': 'harrow-1', 'id': 'birth', 'kind': 'personal', 'basis': 'imported_vital', 'raw_date': '1800',
                 'place': 'Fennick, Ayrshire', 'status': 'uncertain', 'country': 'scotland'},
                {'p': 'harrow-1', 'id': 'death', 'kind': 'personal', 'basis': 'reviewed_vital', 'raw_date': '1871'},
                {'p': 'harrow-1', 'id': 'E-aaaaaaaaaaaa', 'kind': 'mention', 'label': 'Kept'}])
            rows, counts = index.build(web)
            self.assertEqual(dict(counts), {'vital rows updated': 1, 'vital rows added': 1})
            birth = rows[0]
            self.assertEqual((birth['date'], birth['raw_date'], birth['year'], birth['status']), ('3 May 1801', '1801-05-03', 1801, 'exact'))
            self.assertEqual(birth['country'], 'scotland')                      # same place: country kept
            self.assertEqual(rows[1]['raw_date'], '1871')                       # reviewed row kept
            self.assertEqual(rows[2]['label'], 'Kept')                          # other kinds kept
            self.assertEqual(rows[3]['p'], 'harrow-2')                          # added, in order
            self.assertNotIn('harrow-9', json.dumps(rows))
            self.assertEqual(index.country('Currituck, North Carolina'), 'america')
            self.assertEqual(index.country('Rasharkin, Antrim'), 'ireland')
            index.main(['--web', str(web)])
            self.assertIsNone(index.build(web)[0])


if __name__ == '__main__':
    unittest.main()
