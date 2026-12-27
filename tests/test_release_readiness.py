import importlib.util
from datetime import date
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests._generated_data import requires_generated_data

ROOT = Path(__file__).resolve().parents[1]


def module():
    spec = importlib.util.spec_from_file_location("release_readiness", ROOT / "tools" / "repair_release_readiness.py")
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


class ReleaseReadinessTests(unittest.TestCase):
    def test_partial_update_keeps_current_build_time_and_independent_atlas_date(self):
        helper = module()
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            (web / "health.json").write_text('{"generated":"2026-12-17"}')
            (web / "assets/research").mkdir(parents=True)
            (web / "assets/research/atlas-model.json").write_text('{"meta":{"catalogueGenerated":"2026-12-15"}}')
            (web / "ydna").mkdir()
            link = '<a class="g-snapshot-link" href="/status/">Built 8 Dec 2026, 01:51</a>'
            page = web / "index.html"
            page.write_text("Edited text\n" + link)
            dna = web / "ydna/index.html"
            dna.write_text(link.replace("Built 8 Dec 2026, 01:51", "Catalogue · 08 Sep 2026"))
            atlas = link.replace("Built 8 Dec 2026, 01:51", "Atlas · 15 Dec 2026")
            (web / "atlas.html").write_text(atlas)
            current = helper.snapshot(link, date(2026, 12, 17), helper.datetime(2026, 12, 18, 9, 45))
            (web / "current.html").write_text(current)
            self.assertEqual(helper.refresh_snapshot_badges(web), 2)
            self.assertEqual(page.read_text(), "Edited text\n" + link)
            self.assertEqual(helper.refresh_snapshot_badges(web, write=True), 2)
            self.assertEqual(page.read_text(), "Edited text\n" + helper.snapshot(link, date(2026, 12, 17)))
            self.assertIn("Atlas catalogue snapshot: 15 December 2026.", dna.read_text())
            self.assertEqual((web / "atlas.html").read_text(), atlas)
            self.assertEqual((web / "current.html").read_text(), current)
            self.assertEqual(helper.refresh_snapshot_badges(web), 0)

    def test_count_repair_also_refreshes_about_dates(self):
        helper = module()
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            for section in ("catalogue", "data", "about"):
                (web / section).mkdir()
                (web / section / "index.html").write_text("Original")
            (web / "index.html").write_text('<section class="reader-intro">Home</section>')
            about = web / "about/index.html"
            about.write_text('<table><tr><td>Research catalogue</td><td>Old</td><td>Old date</td></tr></table>Edited')
            (web / "data/index.html").write_text('<strong>people.csv</strong><span>3 historical or deceased people</span>')
            counts = {"people": 5, "records": 6, "places": 7}
            manifest = {"datasets": [{"name": "people", "count": 5}], "latest_research_update": "2026-12-24"}
            with patch.object(helper, "WEB", web):
                helper.repair_counts({"counts": counts}, manifest, date(2026, 12, 17), helper.Counter())
                result = about.read_text()
                self.assertIn("<td>17 December 2026</td>", result)
                self.assertIn("2026-12-24", result)
                self.assertTrue(result.endswith("Edited"))
                changed = helper.Counter()
                helper.repair_counts({"counts": counts}, manifest, date(2026, 12, 17), changed)
                self.assertFalse(changed)

    def test_homepage_count_preserves_the_new_introduction_and_tree_scope(self):
        helper = module()
        page = '<section class="reader-intro"><h1>Family history</h1></section><span>The family tree · 123 public profiles</span>'
        self.assertEqual(page, helper.homepage_count(page, 456))
        legacy = '<div class="v3-hero-stat"><strong>123</strong> catalogue entries</div>'
        self.assertIn('<strong>456</strong>', helper.homepage_count(legacy, 456))
        with self.assertRaises(ValueError):
            helper.homepage_count('<h1>Unrecognised layout</h1>', 456)

    @requires_generated_data
    def test_release_data_is_current_and_explicit(self):
        helper = module()
        health, manifest, generated = helper.release_data()
        datasets = {row['name']: row['count'] for row in manifest['datasets']}
        for name in ('people', 'records'):
            self.assertEqual(health['counts'][name], datasets[name], name)
        # The build date is the date of the last full build, so only its form is fixed here.
        self.assertLessEqual(generated, date.today())

    def test_snapshot_keeps_catalogue_identity_and_separate_snapshots(self):
        helper = module()
        page = '<a class="g-snapshot-link" href="/status/" title="Old">Catalogue · old</a>'
        repaired = helper.snapshot(page, date(2026, 9, 27))
        self.assertIn("Catalogue · 27 Sep 2026", repaired)
        self.assertIn("Tree and DNA have separate snapshot dates.", repaired)

    def test_snapshot_shows_build_time_when_given(self):
        from datetime import datetime
        helper = module()
        page = '<a class="g-snapshot-link" href="/status/" title="Old">Catalogue · old</a>'
        built = datetime(2026, 11, 5, 9, 7)
        repaired = helper.snapshot(page, date(2026, 10, 31), built)
        self.assertIn(">Built 5 Nov 2026, 09:07</a>", repaired)
        self.assertIn("Site built 5 November 2026 at 09:07. Catalogue snapshot: 31 October 2026.", repaired)
        self.assertEqual(helper.snapshot(repaired, date(2026, 10, 31), built), repaired)

    @requires_generated_data
    def test_changes_feed_uses_dated_native_research_updates(self):
        helper = module()
        updates = helper.research_updates()
        self.assertTrue(updates)
        first = helper.entry(*updates[0][:4], "Read the case and evidence", updates[0][4])
        self.assertIn('<time datetime=', first)
        self.assertIn('Read the case and evidence', first)

    def test_snapshot_without_title_and_about_dates(self):
        helper = module()
        generated = date(2026, 9, 27)
        page = '<a class="g-snapshot-link" href="/status/">Catalogue · old</a>'
        fixed = helper.snapshot(page, generated)
        self.assertIn('Catalogue · 27 Sep 2026', fixed)
        self.assertEqual(helper.snapshot(fixed, generated), fixed)
        about = '<table><tr><td>Research catalogue</td><td>People</td><td>Old</td></tr><tr><td>Family tree</td><td>Tree</td><td>2026-09-06</td></tr></table>'
        fixed = helper.about_dates(about, generated, {'latest_research_update':'2026-09-30'})
        self.assertIn('<td>27 September 2026</td>', fixed)
        self.assertIn('<td>2026-09-06</td>', fixed)
        self.assertIn('Latest dated person research or review: 2026-09-30', fixed)
        self.assertEqual(helper.about_dates(fixed, generated, {'latest_research_update':'2026-09-30'}), fixed)

    def test_scoped_stylesheet_insertion_is_idempotent(self):
        helper = module()
        page = "<html><head></head><body class=\"example\"></body></html>"
        first = helper.add_css(page)
        self.assertIn(helper.CSS_HREF, first)
        self.assertIn('class="example release-ready"', first)
        self.assertEqual(first, helper.add_css(first))


if __name__ == "__main__":
    unittest.main()
