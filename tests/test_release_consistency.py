from contextlib import redirect_stdout
import importlib.util
from io import StringIO
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_release_consistency", ROOT / "tools/check_release_consistency.py")
consistency = importlib.util.module_from_spec(spec)
spec.loader.exec_module(consistency)


class ReleaseConsistencyTests(unittest.TestCase):
    def test_dossier_counts_follow_active_notes_and_deduplicate_pairs(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            data, people = web / "data", web / "people"
            data.mkdir()
            people.mkdir()
            (data / "catalogue-search-index.json").write_text('[{"id":"a"},{"id":"b"}]')
            (data / "people-index.json").write_text('[{"catalogue_id":"a"},{"catalogue_id":"b"}]')
            (data / "people.json").write_text('{"people":[{},{}]}')
            health = web / "health.json"
            health.write_text('{"counts":{"people":2,"substantive_findings_files":0}}')
            for key, other in (("a", "b"), ("b", "a")):
                (people / f"{key}.json").write_text(json.dumps({
                    "id": key.upper(), "catalogue_id": key,
                    "research_findings": [{"sections": [{}]}] * 2 if key == "a" else [],
                    "evidence": [{"source_quality": "original"}, {}],
                    "similar_people": [{"id": other.upper(), "classification": "possible duplicate"}],
                }))
            (people / "retired.json").write_text('{"research_findings":[{}]}')
            with patch.object(consistency, "WEB", web):
                self.assertEqual(len(consistency.check(False)), 3)
                consistency.check(True)
                self.assertEqual(consistency.check(False), [])
                result = json.loads(health.read_text())
                self.assertEqual(result["counts"]["substantive_findings_files"], 1)
                self.assertEqual(result["counts"]["possible_duplicate_comparisons"], 1)
                self.assertEqual(result["evidence_quality"], {"original": 2, "unknown": 2})
                (people / "a.json").unlink()
                self.assertTrue(any("Cannot verify published dossier totals" in p for p in consistency.check(True)))
                self.assertEqual(json.loads(health.read_text()), result)

    def test_equal_counts_cannot_hide_retired_catalogue_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            data = web / 'data'
            data.mkdir()
            (data / 'catalogue-search-index.json').write_text('[{"id":"current"}]')
            (data / 'people.json').write_text('{"people":[{}]}')
            (data / 'people-index.json').write_text('[{"id":"Profile-1","catalogue_id":"current"}]')
            (data / 'people.csv').write_text('catalogue_id\nretired\n')
            (data / 'records-index.json').write_text('[{"record_id":"a","catalogue_id":"retired"}]')
            with patch.object(consistency, 'WEB', web):
                self.assertEqual(consistency.check(True), [
                    'people.csv catalogue IDs differ from people search',
                    'Records referring to absent catalogue IDs: 1'])
                (data / 'people.csv').write_text('catalogue_id\ncurrent\n')
                (data / 'records-index.json').write_text('[{"record_id":"a","catalogue_id":"current"}]')
                self.assertEqual(consistency.check(False), [])

    def test_machine_readable_summary_updates_both_counts_and_explains_granularity(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            (web / 'data').mkdir()
            (web / 'data/catalogue-search-index.json').write_text('[{},{}]')
            (web / 'data/people.json').write_text('{"people": [{},{}]}')
            (web / 'data/records-index.json').write_text('[{},{},{}]')
            text = web / 'llms.txt'
            text.write_text('The public static catalogue contains 2 historical or deceased individuals and '
                            '9,762 mapped record associations. 0 likely-living profiles are withheld.\n'
                            '[People CSV](/data/people.csv): one row per individual\nKeep this note.')
            with patch.object(consistency, 'WEB', web):
                self.assertEqual(len(consistency.check(True)), 1)
                self.assertEqual(consistency.check(False), [])
            self.assertIn('2 people index entries and 3 record entries', text.read_text())
            self.assertIn('one row per catalogue entry', text.read_text())
            self.assertNotIn('9,762', text.read_text())
            self.assertTrue(text.read_text().endswith('Keep this note.'))

    def test_compact_records_must_agree_even_when_the_totals_match(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            (web / 'data').mkdir()
            (web / 'data/catalogue-search-index.json').write_text('[]')
            (web / 'data/people.json').write_text('{"people": []}')
            (web / 'data/records-index.json').write_text(json.dumps([
                {'record_id': 'a', 'catalogue_id': 'one', 'filter_year': 1668},
                {'record_id': 'b'}]))
            compact = web / 'assets/research/record-index.json'
            compact.parent.mkdir(parents=True)
            compact.write_text(json.dumps([{'id': 'a', 'p': 'two', 'y': 1668}, {'id': 'c'}]))
            with patch.object(consistency, 'WEB', web):
                self.assertEqual(consistency.check(True),
                                 ['Compact record index: 1 missing, 1 extra, 1 person/year mismatches'])
                compact.write_text(json.dumps([{'id': 'a', 'p': 'one', 'y': 1668}, {'id': 'b'},
                                               {'id': 'lead', 'map_only': True}]))
                self.assertEqual(consistency.check(False), [])

    def test_stale_manifest_remains_a_blocker_after_repairing_headline_totals(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            data = web / 'data'
            data.mkdir()
            (data / 'catalogue-search-index.json').write_text('[{}]')
            (data / 'people.json').write_text('{"people": [{}]}')
            (data / 'records-index.json').write_text('[{}, {}]')
            manifest = data / 'manifest.json'
            original = '{"datasets": [{"name": "people", "count": 1}, {"name": "records", "count": 1}]}'
            manifest.write_text(original)
            (web / 'health.json').write_text('{"counts": {"people": 1, "records": 1}}')

            with patch.object(consistency, 'WEB', web):
                self.assertEqual(['manifest.json records: 1 != 2'], consistency.repair_totals())

            self.assertEqual(original, manifest.read_text())
            self.assertEqual(2, json.loads((web / 'health.json').read_text())['counts']['records'])

    def test_record_and_place_totals_follow_the_published_indexes(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            (web / "data").mkdir()
            for filename, value in {
                'catalogue-search-index.json': [], 'people.json': {'people': []},
                'records-index.json': [{}, {}], 'places-index.json': [{}],
            }.items():
                (web / 'data' / filename).write_text(json.dumps(value))
            (web / 'health.json').write_text(json.dumps({'counts': {'people': 0, 'records': 1, 'places': 2}}))
            (web / 'status.html').write_text('<strong>1</strong><span>Mapped records</span><strong>2</strong><span>Research places</span>')
            original, consistency.WEB = consistency.WEB, web
            try:
                problems = consistency.check(fix=False)
                self.assertEqual(5, len(problems))
                self.assertTrue(any('source_links' in issue for issue in problems))
                consistency.check(fix=True)
                self.assertEqual([], consistency.check(fix=False))
                self.assertEqual({'people': 0, 'records': 2, 'places': 1},
                                 json.loads((web / 'health.json').read_text())['counts'])
            finally:
                consistency.WEB = original

    def test_detects_and_fixes_stale_totals(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            (web / "data").mkdir()
            people = [{"id": "a", "family_root": {"id": "R"}, "has_original_record": True}, {"id": "b"}, {"id": "c"}]
            (web / "data/catalogue-search-index.json").write_text(json.dumps(people))
            (web / "data/people.json").write_text(json.dumps({"people": people, "count": 3}))
            (web / "health.json").write_text(json.dumps({"counts": {"people": 2}}))
            (web / "catalogue.html").write_text(
                '<p class="lede">Search 2 historical people connected</p><strong id="catalogue-total">2</strong>'
                '<div><strong>2</strong><span>Historical people</span></div>'
                '<div><strong>1</strong><span>People linked to a root</span></div>'
            )
            original, consistency.WEB = consistency.WEB, web
            try:
                problems = consistency.check(fix=False)
                self.assertEqual(4, len(problems), problems)  # health, stat, lede, header; root count is right
                consistency.check(fix=True)
                self.assertEqual([], consistency.check(fix=False))
                page = (web / "catalogue.html").read_text()
                self.assertIn("Search 3 historical people", page)
                self.assertIn('<strong id="catalogue-total">3</strong>', page)
                self.assertEqual(3, json.loads((web / "health.json").read_text())["counts"]["people"])
            finally:
                consistency.WEB = original

    def test_home_coverage_and_records_share_index_totals(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            (web / "data").mkdir()
            (web / "coverage").mkdir()
            (web / "records").mkdir()
            (web / "data/catalogue-search-index.json").write_text('[{}]')
            (web / "data/people.json").write_text('{"people": [{}]}')
            (web / "data/records-index.json").write_text('[{}, {}]')
            (web / "index.html").write_text("Search 3 people by name")
            (web / "coverage/index.html").write_text('<strong class="r-coverage-number">5</strong><p>People in the index</p>')
            (web / "records/index.html").write_text('<strong>4</strong><span>record entries</span>')
            with patch.object(consistency, 'WEB', web):
                self.assertEqual(len(consistency.check(fix=True)), 3)
                self.assertEqual(consistency.check(fix=False), [])
            self.assertIn('Search 1 people', (web / "index.html").read_text())
            self.assertIn('>2<', (web / "records/index.html").read_text())

            strip = '<div class="records-status-strip"><div><strong>1</strong><span>Source cited</span></div></div><p id="records-scope">'
            (web / "records/index.html").write_text(strip)
            with patch.object(consistency, 'WEB', web):
                self.assertEqual(consistency.check(fix=False), ['records/index.html citation-status counts: 1 != 2'])

    def test_fix_exits_unsuccessfully_when_people_data_disagrees(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            (web / "data").mkdir()
            (web / "data/catalogue-search-index.json").write_text('[{}]')
            (web / "data/people.json").write_text('{"people": [], "count": 0}')
            (web / "health.json").write_text('{"counts": {"people": 0}}')
            output = StringIO()
            with patch.object(consistency, "WEB", web), patch(
                "sys.argv", ["check_release_consistency", "--fix", "--no-research"],
            ), redirect_stdout(output):
                with self.assertRaises(SystemExit) as failure:
                    consistency.main()

            self.assertEqual(1, failure.exception.code)
            self.assertIn("fixed: health.json people: 0 != 1", output.getvalue())
            self.assertIn("MISMATCH: people.json people: 0 != search index 1", output.getvalue())
            self.assertNotIn("fixed: people.json", output.getvalue())


if __name__ == "__main__":
    unittest.main()
