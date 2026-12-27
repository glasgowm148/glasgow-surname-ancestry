import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from tools import build_research_catalog as catalogue
from tools.publish_research_access import refresh_people_csv


class CatalogueCsvExportsTests(unittest.TestCase):
    def test_case_refresh_preserves_reviewed_places_and_fails_before_replacing_a_good_download(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            data = web / "data"
            data.mkdir()
            (web / "health.json").write_text(json.dumps({"generated": "2026-12-17", "source_export": "review"}))
            people = [{"catalogue_id": "earlier"}, {"catalogue_id": "new-case"}]
            fields = ("profile_ids", "first_names", "last_names_at_birth", "last_names_current", "suffixes",
                      "clusters", "evidence", "recorded_in", "regions", "spouses", "father", "mother", "children",
                      "records", "relationship_warnings", "profile_information", "wikitree_evidence")
            rows = [{**row, **{key: [] for key in fields}} for row in people]
            rows[0]["name"] = "Reviewed name"
            rows[1]["death"] = "1887-11-05"
            claims = {"earlier": [{"claim_id": "a1", "place": "Dundee", "region": "Scotland",
                                   "status": "uncertain", "basis_kind": "kin"}]}

            def refresh(inputs):
                (data / "people.json").write_text(json.dumps({"people": inputs}))
                with patch("tools.catalogue_location_assessments.load_associations", return_value=claims) as load:
                    count = refresh_people_csv(web, people)
                load.assert_called_once_with(web.parent, eligible_catalogue_ids={"earlier", "new-case"})
                return count

            self.assertEqual(2, refresh(rows))
            download, mirror = data / "people.csv", data / "people.csv.txt"
            before = download.read_bytes()
            with download.open(encoding="utf-8-sig", newline="") as handle:
                earlier, added = csv.DictReader(handle)
            self.assertEqual("Reviewed name", earlier["name"])
            self.assertEqual("Dundee", earlier["recorded_in"])
            self.assertEqual(claims["earlier"], json.loads(earlier["location_associations"]))
            self.assertEqual("1887-11-05", added["death"])
            for inputs in (rows[:1], [rows[0], rows[0]], [rows[0], {**rows[1], "likely_living": True}]):
                with self.assertRaises(ValueError):
                    refresh(inputs)
                self.assertEqual(before, download.read_bytes())
                self.assertEqual(before, mirror.read_bytes())

    def test_refresh_preserves_quoted_evidence_family_ids_and_mirrors(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            person={'catalogue_id':'fictional-person','name':'Example, "One"',
                    'records':[], 'profile_information':[], 'wikitree_evidence':[],
                    'relationship_warnings':[]}
            for field in ('profile_ids','first_names','last_names_at_birth','last_names_current',
                          'suffixes','clusters','evidence','recorded_in','regions','spouses','father','mother','children'):
                person[field]=[]
            person['father']=[{'name':'Parent, Two','id':'Example-2'}]
            record={'record_id':'record-one','note':'Quoted, evidence\nsecond line',
                    'source_type':'explicit','supporting_source_status':'unresolved'}
            with patch.object(catalogue,'DATA_DIR',root):
                catalogue.write_csv_exports([person],[record],'2026-11-11','test-export')
                person['name']='Updated example'
                catalogue.write_csv_exports([person],[record],'2026-11-11','test-export')
            def rows(name):
                with (root/name).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
            self.assertEqual('Updated example',rows('people.csv')[0]['name'])
            self.assertEqual('Parent, Two [Example-2]',rows('people.csv')[0]['father'])
            self.assertEqual(record['note'],rows('records.csv')[0]['note'])
            self.assertEqual([],rows('source-gaps.csv'))
            self.assertEqual('record-one',rows('source-review.csv')[0]['record_id'])
            for name in ('people.csv','records.csv','source-gaps.csv','source-review.csv'):
                self.assertEqual((root/name).read_bytes(),(root/(name+'.txt')).read_bytes())
