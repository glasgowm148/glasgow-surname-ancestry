from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests._generated_data import requires_generated_data

from tools import approved_restorations, render_testament_kinship


class PublicReferenceLinksTests(unittest.TestCase):
    def test_moved_reference_navigation_retains_fragments_and_evidence(self):
        original = ('<html><head></head><body><p>Original evidence text.</p>'
                    '<a href="timeline.html#R-FT20271">Deep timeline</a>'
                    '<a href="map/">Map</a>'
                    '<a href="https://example.org/timeline.html">External</a></body></html>')
        page = approved_restorations.reference_html(original)
        self.assertIn('href="/timeline/#R-FT20271"', page)
        self.assertIn('href="/map/"', page)
        self.assertIn('<p>Original evidence text.</p>', page)
        self.assertIn('href="https://example.org/timeline.html"', page)
        self.assertEqual(page, approved_restorations.reference_html(page))

    def test_followup_repository_citations_link_published_profile_sections(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            profile = root / 'www/people/glasgow-3078.html'
            profile.parent.mkdir(parents=True)
            profile.write_text('<section id="research"></section><section id="wikitree-update"></section>')
            findings = [dict(source_url='research/Glasgow-3078/' + filename,
                             claim='Fixture evidence', basis='A reviewed citation')
                        for filename in ('findings.md', 'Glasgow-3078.md')]
            report = dict(id='fixture', title='Fixture', question='Question', conclusion='Conclusion',
                          next_record='Next record', findings=findings)
            with (patch.object(render_testament_kinship, 'ROOT', root),
                  patch.object(render_testament_kinship, 'followup_reports', return_value=[report])):
                self.assert_followup_links(render_testament_kinship.render_followups())

    def assert_followup_links(self, page):
        for section in ('research', 'wikitree-update'):
            self.assertIn(f'href="/people/glasgow-3078.html#{section}"', page)
        self.assertNotIn('href="research/Glasgow-3078/', page)
    @requires_generated_data
    def test_real_followup_sections_exist_on_the_built_profile(self):
        self.assert_followup_links(render_testament_kinship.render_followups())
        profile = (Path(__file__).resolve().parents[1] / 'www/people/glasgow-3078.html').read_text()
        for section in ('research', 'wikitree-update'):
            self.assertIn(f'id="{section}"', profile)
