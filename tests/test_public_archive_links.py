import json
import tempfile
import unittest
from pathlib import Path

from tools.public_archive_links import repair_public_archive_links, stable_archive_links


class PublicArchiveLinksTest(unittest.TestCase):
    archive = 'https://www.scotlandspeople.gov.uk/virtual-volumes/volume-images/example'

    def test_preserves_folio_and_surrounding_markup(self):
        raw = f'<a href="{self.archive}?search_token=sample&amp;image_number=17">Register</a>'
        self.assertEqual(stable_archive_links(raw), f'<a href="{self.archive}?image_number=17">Register</a>')

    def test_keeps_other_domains_and_existing_stable_links(self):
        raw = f'{self.archive}?image_number=17 https://example.org/?search_token=unrelated'
        self.assertEqual(stable_archive_links(raw), raw)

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
