"""A source refresh must not remove family context outside its small build."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.add_research_case_dossiers import (
    case_update, covered_aliases, hierarchy, observed_merge_family, retain_case_context, retain_catalogue_context,
    reviewed_record_aliases, include_record_place,
)


class ResearchCaseRefreshTests(unittest.TestCase):
    def test_stored_draft_renders_even_without_a_fresh_capture(self):
        dossier = {"id": "Fable-1", "wikitree_update": {
            "draft_wikitext": "Revised biography", "pending": True}}
        with patch.object(hierarchy, "_PROFILE_UPDATE_CACHE", {}):
            update = case_update(dossier)
        self.assertTrue(update["capture_fallback"])
        self.assertEqual(update["remote_wikitext"], "")
        self.assertIn("Revised biography", hierarchy._profile_update_panel(update))
        self.assertNotIn("remote_wikitext", dossier["wikitree_update"])

    def test_probate_place_does_not_supply_a_vital_location(self):
        row = dict(regions=[], locations=[], recorded_in=[], birth_location="", death_location="")
        record = dict(place="Rathmalton, Ireland", country="Ireland", reviewed_on="2026-12-13",
                      publish_to_record_index=True, source_url="https://example.org/abstract",
                      profiles={"Fable-1": {"assessment": "proved"}})
        for _ in range(2):
            include_record_place(row, "Fable-1", record)
        self.assertEqual(row["regions"], ["Ireland"])
        self.assertEqual(row["recorded_in"], [record["place"]])
        self.assertEqual(row["locations"], [record["place"]])
        self.assertEqual((row["birth_location"], row["death_location"]), ("", ""))
        with self.assertRaises(ValueError):
            include_record_place(row, "Fable-2", record)
        with self.assertRaises(ValueError):
            include_record_place(row, "Fable-1", dict(record, private=True))

    def test_retire_only_reviewed_whole_record_matches_for_refreshed_profiles(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target, slug = "Fable-1", "record-return-1272"
            path = root / "research" / target / "catalogue-profile-link.json"
            path.parent.mkdir(parents=True)
            evidence = dict(matched_at="2026-12-13", evidence_note="Same entry and neighbours.")
            link = dict(profile_id=target, **evidence)
            self.assertFalse(reviewed_record_aliases(root, {target}, {slug: link}))
            path.write_text(json.dumps(dict(catalogue_id=slug, wikitree_id=target, **evidence)))
            self.assertEqual(reviewed_record_aliases(root, {target}, {slug: link}), {slug})
            self.assertFalse(reviewed_record_aliases(root, {"Fable-2"}, {slug: link}))
            for extra in (dict(record_splits={"a": "b"}), dict(record_profiles={"a": target}),
                          dict(evidence_note="Superseded")):
                self.assertFalse(reviewed_record_aliases(root, {target}, {slug: {**link, **extra}}))

    def test_newer_capture_supplies_missing_first_name_in_combined_export(self):
        from tools import build_family_map as family

        ident = "Fable-1"
        original = {"Name": ident, "FirstName": "Unknown", "LastNameAtBirth": "Fable",
                    "BirthName": "Unknown Fable", "LongName": "Unknown Fable",
                    "Touched": "20261001", "Privacy": 60, "BirthDate": "1740-00-00"}
        fields = dict(original, FirstName="Adam", Touched="20261201")
        del fields["LongName"], fields["BirthName"]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "capture.json"
            path.write_text(json.dumps({"profiles": {ident: {"profile_fields": fields}}}))
            for old, expected in [(original, "Adam Fable"),
                                  (dict(original, Touched="20261202"), "Unknown Fable"),
                                  (dict(original, LongName="John Fable"), "John Fable")]:
                with patch.object(family, "merged_map_profiles", return_value=({ident: dict(old)}, [])), \
                        patch.multiple(family, WIKITREE_PROFILE_EVIDENCE=path,
                                       RESEARCH_DIR=Path(folder), SURNAME_RESEARCH_DIR=Path(folder)):
                    self.assertEqual(family.profile_metadata([], {ident})[ident]["full_name"], expected)

    def test_merge_can_replace_a_placeholder_but_preserves_a_reviewed_name(self):
        before = {"name": "Unknown Fable", "first_names": ["Unknown"]}
        fresh = {"name": "Adam Fable", "first_names": ["Adam"]}
        observed = observed_merge_family("Fable-1", {"Fable-2": "Fable-1"}, {})
        for retain in (retain_case_context, retain_catalogue_context):
            self.assertEqual(retain(fresh, before)["name"], "Unknown Fable")
            result = retain(fresh, before, observed_family=observed)
            self.assertEqual(result["name"], "Adam Fable")
            self.assertEqual(result["first_names"], ["Adam"])
            self.assertEqual(retain({"name": "James Fable"}, result, observed_family=observed)["name"], "Adam Fable")
            self.assertEqual(retain({"name": "Adam Doe"}, before, observed_family=observed)["name"], "Unknown Fable")

    def test_only_reviewed_redirects_to_refreshed_survivors_leave_the_index(self):
        decisions = {"A-1": {"status": "covered", "profile_id": "A-2"},
                     "A-3": {"status": "include", "profile_id": "A-2"}}
        redirects = {"A-1": "A-2", "A-3": "A-2", "A-4": "A-2"}
        self.assertEqual(covered_aliases(decisions, redirects, {"A-2"}), {"a-1"})
        self.assertFalse(covered_aliases(decisions, redirects, {"B-1"}))
        self.assertFalse(covered_aliases(decisions, {"A-1": "A-5"}, {"A-5"}))

    def test_new_source_retains_reviewed_person_relatives_and_comparison(self):
        previous = {
            "name": "Hugh Glasgow",
            "vitals": {"birth": {"date": "1705", "status": "possible"}},
            "relationships": {
                "children": [{"id": "Glasgow-1510", "claim_id": "C-child"}],
                "siblings": [{"id": "Glasgow-1143"}],
            },
            "imported": {"sections": {"relationships": {"parents": []}}},
            "wikitree_update": {"pending": True, "draft_wikitext": "complete draft"},
            "evidence": [{"id": "E-old", "assertion": "earlier record"}],
            "claims": [{"id": "C-child", "provenance": "reconstructed_parent_reference"}],
            "source_summary": [{"title": "Earlier record", "url": "https://example.org/old"}],
        }
        fresh = {
            "name": "Hugh Glasgow R.E", "relationships": {"children": [], "siblings": []},
            "evidence": [{"id": "E-new", "assertion": "newly catalogued mortgage"}],
            "claims": [{"id": "C-mortgage", "evidence_ids": ["E-new"]}],
            "source_summary": [{"title": "Mortgage", "url": "https://example.org/new"}],
        }
        saved = deepcopy(previous)
        result = retain_case_context(fresh, previous)
        for field in ("name", "vitals", "relationships", "imported", "wikitree_update"):
            self.assertEqual(result[field], previous[field])
        self.assertEqual({item["id"] for item in result["evidence"]}, {"E-old", "E-new"})
        self.assertEqual({item["id"] for item in result["claims"]}, {"C-child", "C-mortgage"})
        self.assertEqual(len(result["source_summary"]), 2)
        self.assertEqual(retain_case_context(fresh, result), result)
        self.assertEqual(previous, saved)

    def test_refresh_keeps_existing_root_and_location_filters(self):
        previous = {
            "name": "Hugh Glasgow", "family_root": {"id": "Glasgow-3970"},
            "family_roots": [{"id": "Glasgow-3970"}],
            "location_groups": [{"country": "Ireland", "locality": "Larne"}],
            "children": [{"id": "Glasgow-1510"}], "record_count": 4,
            "needs_wikitree_update": True, "source_qualities": ["original"],
            "claim_statuses": ["possible"],
        }
        fresh = {
            "name": "Hugh Glasgow R.E", "family_root": None, "family_roots": [],
            "location_groups": [], "children": [], "record_count": 0,
            "needs_wikitree_update": False, "source_qualities": ["derivative"],
            "claim_statuses": ["unknown"],
        }
        result = retain_catalogue_context(fresh, previous)
        for field in previous.keys() - {"source_qualities", "claim_statuses"}:
            self.assertEqual(result[field], previous[field])
        self.assertEqual(result["source_qualities"], ["original", "derivative"])
        self.assertEqual(result["claim_statuses"], ["possible", "unknown"])


    def test_only_verified_survivor_adds_captured_nonwithheld_family_edges(self):
        reviewed_parent = {"id": "Glasgow-10", "tree_status": "confident"}
        previous = {"parents": [reviewed_parent], "spouses": [{"id": "Smith-9", "marriage_status": "uncertain"}]}
        fresh = {"parents": [{"id": "Glasgow-11"}],
                 "spouses": [{"id": "Smith-9", "marriage_status": "certain"}, {"id": "Hill-2"}],
                 "children": [{"id": "Glasgow-23"}, {"id": "Glasgow-24", "withheld": True}, {"id": "Glasgow-25"}]}
        redirects = {"Glasgow-2": "Glasgow-1"}
        capture = {"relations": {"spouses": [{"id": "Hill-2", "marriage_date": "1894-11-19", "marriage_location": "Belfast, Ireland"}],
                                 "children": [{"id": "Glasgow-23"}, {"id": "Glasgow-24"}]}}
        observed = observed_merge_family("Glasgow-1", redirects, capture)
        self.assertEqual(observed_merge_family("Glasgow-3", redirects, capture), {})
        result = retain_case_context({"relationships": fresh}, {
            "relationships": previous, "imported": {"sections": {"relationships": previous}}
        }, observed_family=observed)
        expected = {**previous, "spouses": previous["spouses"] + capture["relations"]["spouses"], "children": [{"id": "Glasgow-23"}]}
        self.assertEqual(result["relationships"], expected)
        self.assertEqual(result["imported"]["sections"]["relationships"], expected)
        self.assertEqual(retain_case_context({"relationships": fresh}, result, observed_family=observed), result)
        catalogue = retain_catalogue_context(fresh, previous, observed_family=observed)
        self.assertEqual({key: catalogue[key] for key in expected}, expected)
        self.assertNotIn("children", previous)


if __name__ == "__main__":
    unittest.main()
