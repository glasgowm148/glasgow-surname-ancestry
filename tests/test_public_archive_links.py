import json
import tempfile
import unittest
from pathlib import Path

from tools.public_archive_links import repair_public_archive_links, stable_archive_links
from tools.check_publication_boundary import file_capture_issues


class PublicArchiveLinksTest(unittest.TestCase):
    archive = 'https://www.scotlandspeople.gov.uk/virtual-volumes/volume-images/example'

    def test_preserves_folio_and_surrounding_markup(self):
        raw = f'<a href="{self.archive}?search_token=sample&amp;image_number=17">Register</a>'
        self.assertEqual(stable_archive_links(raw), f'<a href="{self.archive}?image_number=17">Register</a>')

    def test_keeps_other_domains_and_existing_stable_links(self):
        raw = f'{self.archive}?image_number=17 https://example.org/?search_token=unrelated'
        self.assertEqual(stable_archive_links(raw), raw)

    def test_notebook_copies_omitted_without_losing_original_sources_or_qualifications(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            notebook = 'https://checkvist.com/' + 'p/example'
            data = {'citation': f'Forum. See the preserved copy ({notebook}).',
                    'other': f'Archive; reported reading of the register ({notebook}).',
                    'urls': [self.archive, notebook, 'https://example.org/'],
                    'external_urls': [notebook, self.archive]}
            source = root / 'sources.json'
            source.write_text(json.dumps(data))
            page = root / 'entry.html'
            page.write_text(f'<p>Forum. See the [{notebook} preserved copy].</p>')
            self.assertEqual(repair_public_archive_links(root), ['entry.html', 'sources.json'])
            self.assertEqual(page.read_text(), '<p>Forum.</p>')
            self.assertEqual(json.loads(source.read_text()), {
                'citation': 'Forum.', 'other': 'Archive; reported reading of the register.',
                'urls': [self.archive, 'https://example.org/'], 'external_urls': [self.archive]})
            self.assertEqual(repair_public_archive_links(root), [])

    def test_unhandled_notebook_link_blocks_publication(self):
        path = Path('other.html')
        raw = '<a href="https://checkvist.com/' + 'checklists/example">Private</a>'
        self.assertIn('private notebook link', file_capture_issues(path, path, raw))

    def test_repairs_only_public_generated_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw = json.dumps({'citation': self.archive + '?search_token=sample&row=1'})
            generated = root / 'citation.json'
            generated.write_text(raw)
            edition = root / 'reference' / 'citation.json'
            edition.parent.mkdir()
            edition.write_text(raw)
            self.assertEqual(repair_public_archive_links(root), ['citation.json'])
            self.assertEqual(json.loads(generated.read_text()), {'citation': self.archive})
            self.assertEqual(edition.read_text(), raw)
            self.assertEqual(repair_public_archive_links(root), [])
