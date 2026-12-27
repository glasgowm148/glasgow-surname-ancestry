import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from tests._generated_data import requires_generated_data

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]


def module():
    spec = importlib.util.spec_from_file_location('build_branches_directory', ROOT / 'tools/build_branches_directory.py')
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


class BranchesDirectoryTests(unittest.TestCase):
    def test_region_grid_includes_local_place_studies_in_their_home_region_only(self):
        builder = module()
        base = dict(status='Local study', url='/branches/test/', label='Old records', place='Calder',
                    people=2, question='', region='scottish-families', regions=['scottish-families', 'early-ireland'],
                    **{'from': 1600, 'to': 1610})
        groups = [dict(base, kind=kind, id=kind) for kind in ('place', 'research', 'family')]
        soup = BeautifulSoup(builder.study_grid(groups, 'scottish-families'), 'html.parser')
        self.assertEqual({el['data-group-id'] for el in soup.select('.bd-card')}, {'place', 'research'})
        self.assertNotIn('data-group-id', builder.study_grid(groups, 'early-ireland'))

    def test_partial_refresh_restores_only_published_studies_and_complete_anchors(self):
        from tools import repair_research_groups as studies

        with tempfile.TemporaryDirectory() as tmp:
            web = Path(tmp)
            assets = web / 'assets/research'
            assets.mkdir(parents=True)
            listed, unpublished, unlisted = studies.GROUPS[:3]
            a, b = listed['members'][:2]
            (assets / 'branches-directory.json').write_text(json.dumps({
                'groups': [{'kind': 'research', 'id': group['id']} for group in (listed, unpublished)]
            }))
            for group in (listed, unlisted):
                path = web / 'branches' / group['id'] / 'index.html'
                path.parent.mkdir(parents=True)
                path.write_text('<main>Reviewed story</main>')
            (assets / 'registry.json').write_text(json.dumps([{'slug': a}, {'slug': b}]))
            (web / 'data').mkdir()
            (web / 'data/people-index.json').write_text(json.dumps([{'catalogue_id': a}, {'catalogue_id': b}]))
            (web / 'people').mkdir()
            for slug in (a, b):
                (web / 'people' / f'{slug}.html').touch()
            (web / 'people' / f'{a}.json').write_text('{}')
            (assets / 'record-index.json').write_text(json.dumps([
                {'p': a}, {'p': b}, {'p': a, 'map_only': True}
            ]))
            original = [{'id': 'original', 'kind': 'family'}]
            result = studies.restore_studies(web, original)
            self.assertEqual([row['id'] for row in result], ['original', listed['id']])
            self.assertEqual(result[-1]['members'], [a])
            self.assertEqual(result[-1]['record_count'], 1)
            self.assertEqual(result[:1], original)
            self.assertEqual(studies.restore_studies(web, result), result)
            (web / 'data/people-index.json').write_text(json.dumps([{'catalogue_id': b}]))
            self.assertEqual(studies.restore_studies(web, original)[-1]['members'], [])
            self.assertEqual((web / 'branches' / listed['id'] / 'index.html').read_text(),
                             '<main>Reviewed story</main>')

    def test_map_assets_replace_legacy_and_stamped_tags_on_repeat_builds(self):
        builder = module()
        with tempfile.TemporaryDirectory() as tmp:
            builder.WEB = Path(tmp)
            assets = builder.WEB / 'assets/research'
            assets.mkdir(parents=True)
            for ext in ('js', 'css'):
                (assets / f'branches-directory.{ext}').write_text(ext)
            page = ('<head><link rel="stylesheet" href="/assets/research/branches-directory.css?v=15">'
                    '<link href="/assets/research/branches-directory.css?v=abcde01234" rel="stylesheet">'
                    '<script defer src="/assets/research/core.js?v=ab12"></script></head><body>'
                    '<script defer src="/assets/research/branches-map.js"></script>'
                    '<script defer src="/assets/research/branches-directory.js?v=abcde01234"></script></body>')
            for directory in (True, False):
                revised = builder.directory_assets(page, after_core=directory)
                self.assertEqual(revised, builder.directory_assets(revised, after_core=directory))
                self.assertEqual(revised.count('branches-directory.css'), 1)
                self.assertEqual(revised.count('branches-directory.js'), 1)
                self.assertNotIn('branches-map.js', revised)
                self.assertEqual(revised.index('branches-directory.js') < revised.index('</head>'), directory)

    @requires_generated_data
    def test_generated_directory_contract(self):
        directory = json.loads((ROOT / 'www/assets/research/branches-directory.json').read_text())
        groups = directory['groups']
        branches = json.loads((ROOT / 'www/assets/research/branches.json').read_text())
        self.assertEqual({branch['id'] for branch in branches if branch['kind'] != 'region'},
                         {group['id'] for group in groups})
        by_id = {b['id']: b for b in branches}
        for row in groups + directory['regions']:
            branch = by_id[row['id']]
            self.assertEqual(row['people'], len(set(branch['members'])), row['id'])
            self.assertNotIn('', branch['members'], row['id'])
            if 'records' in row:
                self.assertEqual(row['records'], branch['record_count'], row['id'])
        self.assertEqual(len(groups), len({group['id'] for group in groups}))
        self.assertEqual({'family', 'research', 'place'}, {group['kind'] for group in groups})
        self.assertTrue(all(group['precision'] for group in groups))
        self.assertTrue(all((group['lat'] is None and group['lon'] is None) == (group['precision'] == 'none') for group in groups))
        self.assertEqual(6, len(directory['regions']))

    @requires_generated_data
    def test_static_page_has_unique_study_cards_and_map_assets(self):
        soup = BeautifulSoup((ROOT / 'www/branches/index.html').read_text(), 'html.parser')
        cards = soup.select('.bd-card[data-group-id]')
        self.assertEqual(len(cards), len({card['data-group-id'] for card in cards}))
        groups = json.loads((ROOT / 'www/assets/research/branches-directory.json').read_text())['groups']
        self.assertEqual({g['id'] for g in groups if g['kind'] in ('place', 'research')},
                         {card['data-group-id'] for card in cards})
        self.assertIsNone(soup.select_one('#r-branch-results'))
        self.assertIsNotNone(soup.select_one('link[href^="/assets/research/branches-directory.css?v="]'))
        self.assertIsNotNone(soup.select_one('script[src^="/assets/research/branches-directory.js?v="]'))

    @requires_generated_data
    def test_priority_map_territories_link_to_existing_studies(self):
        soup = BeautifulSoup((ROOT / 'www/branches/index.html').read_text(), 'html.parser')
        shapes = soup.select('#study-map a.bd-territory[data-territory]')
        items = soup.select('#study-map .bd-priority-item')
        self.assertTrue(5 <= len(shapes) <= 10)
        self.assertEqual([s['data-territory'] for s in shapes], [i['data-territory'] for i in items])
        self.assertEqual([str(n) for n in range(1, len(shapes) + 1)], [s.select_one('text').get_text() for s in shapes])
        for shape in shapes:
            self.assertTrue(shape.select_one('path')['d'].startswith('M'))
            href = shape['href']
            self.assertTrue(href.startswith('/branches/'))
            self.assertTrue((ROOT / 'www' / href.strip('/') / 'index.html').exists(), href)
        self.assertGreater(len(soup.select('#study-map .bd-base path')), 20)
        self.assertIn('Historic County Borders Project', soup.select_one('#study-map figcaption').get_text())

    def test_precision_ranking_prefers_record_stated_location(self):
        helper = module()
        place, lat, lon, precision, label = helper.group_location([
            {'record_location': 'County Antrim', 'record_precision': 'County-level representative point', 'latitude': '54', 'longitude': '-6', 'year': '1800'},
            {'record_location': 'Larne', 'record_precision': 'Record-stated place', 'latitude': '54.85', 'longitude': '-5.82', 'year': '1810'},
        ])
        self.assertEqual(('Larne', 54.85, -5.82, 'exact', 'Record-stated place'), (place, lat, lon, precision, label))


if __name__ == '__main__':
    unittest.main()
