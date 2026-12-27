import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import build_research_catalog as catalogue
from tools import repair_profile_wikitree_links as links


class SupportingPageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.slug = 'record-court-file'
        self.url = 'https://www.wikitree.com/wiki/Space:Study'
        self.receipt = dict(catalogue_id=self.slug, matched_at='2026-12-14', wikitree_page_id='123',
                            free_space_url=self.url, profile_disposition='free_space_only',
                            evidence_note='The court index gives no occupation.', free_space_draft_path='study.wiki')
        self.manifest = self.root / 'links.json'
        self.path = self.root / 'research' / self.slug / 'catalogue-profile-link.json'
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps(self.receipt))
        self.enterContext(patch.object(catalogue, 'PROJECT_ROOT', self.root))
        self.enterContext(patch.object(catalogue, 'WIKITREE_CATALOGUE_PROFILE_LINKS', self.manifest))

    def test_receipt_survives_rebuild_and_respects_later_person_link(self):
        self.assertEqual(catalogue._load_catalogue_profile_links()[self.slug], self.receipt)
        person = {'profile_id': 'Glasgow-1'}
        self.manifest.write_text(json.dumps({'entries': {self.slug: person}}))
        self.assertEqual(catalogue._load_catalogue_profile_links()[self.slug], person)

    def test_misdirected_receipt_is_rejected(self):
        for field, value in [('catalogue_id', 'record-other'), ('free_space_url', 'https://example.org/Space:Study')]:
            self.path.write_text(json.dumps({**self.receipt, field: value}))
            with self.assertRaises(ValueError):
                catalogue._load_catalogue_profile_links()

    def test_supporting_link_preserves_identity_and_is_idempotent(self):
        web = self.root / 'www'
        data = web / 'data'
        pages = web / 'people'
        data.mkdir(parents=True)
        pages.mkdir()
        (data / 'people.json').write_text(json.dumps({'people': [{'catalogue_id': self.slug, 'profile_ids': []}]}))
        search = data / 'catalogue-search-index.json'
        search.write_text(json.dumps([dict(id=self.slug, missing_profile=True, has_profile=False)]))
        fields = 'catalogue_id,wikitree_free_space_url,profile_disposition,has_wikitree_destination,profile_work_status,wikitree_urls'
        (data / 'people.csv').write_text(fields + '\n' + self.slug + ',,,,,\n')
        html = pages / (self.slug + '.html')
        html.write_text('<head></head><h1>George</h1>')
        dossier = pages / (self.slug + '.json')
        dossier.write_text(json.dumps({'profile_creation': {'status': 'do_not_create'}}))
        with patch.object(links, 'WEB', web), patch('tools.catalogue_search_index.refresh'), \
                patch('tools.queue_catalogue_creations.refresh_creation_statistics'):
            for _ in range(2):
                links.publish_supporting_pages([self.slug])
            self.assertEqual(html.read_text().count(self.url), 1)
            result = json.loads(search.read_text())[0]
            self.assertFalse(result['missing_profile'])
            self.assertFalse(result['has_profile'])
            self.assertEqual(result['profile_work_status'], 'linked_free_space')
            with (data / 'people.csv').open(encoding='utf-8-sig') as stream:
                self.assertEqual(next(csv.DictReader(stream))['wikitree_urls'], self.url)
            dossier.write_text(json.dumps({'profile_creation': {'status': 'hold'}}))
            with self.assertRaises(ValueError):
                links.publish_supporting_pages([self.slug])
