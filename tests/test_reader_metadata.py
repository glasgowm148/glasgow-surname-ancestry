"""Check the rendered destinations, including the no-script indexes and their bookmarks."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from bs4 import BeautifulSoup

from tools import reader_metadata as metadata
from tools.ingest_canonical_records import source_browse_pages
from tools.publish_research_access import merged_labels, page
from tools.site_sitemap import build_sitemap

SHELL = ('<html lang="en"><head><title>Source index · Page 1</title>'
         '<link href="https://glasgow.phenotype.dev/data" rel="canonical"/>'
         '<meta name="description" content="Downloads"></head>'
         '<body data-g-path="/data"><nav class="g-nav"></nav><div class="g-crumbs">Downloads</div>'
         '<main><header>References</header></main></body></html>')


class BrowseTests(unittest.TestCase):
    def test_list_labels_a_merged_entry_only_when_the_survivor_is_public(self):
        with TemporaryDirectory() as work:
            web = Path(work)
            (web / 'people').mkdir()
            people = [dict(id=f'Test-{n}', catalogue_id=f'test-{n}', name='Jane Test') for n in (2, 4)]
            redirects = {'Test-2': 'Test-3', 'Test-3': 'Test-4'}
            self.assertEqual(merged_labels(people, redirects, web), {})
            (web / 'people/test-4.html').write_text('Published')
            self.assertEqual(merged_labels(people, redirects, web), {'test-2': 'Merged into Jane Test (Test-4)'})
            self.assertEqual(merged_labels(people[:1], redirects, web), {})

    def test_nested_browse_does_not_inherit_data_route_or_navigation(self):
        route = '/catalogue/browse/page-6.html'
        result = page(SHELL, 'Browse people', '<p>Content</p>', route)
        soup = BeautifulSoup(result, 'html.parser')
        self.assertEqual(soup.body['data-g-path'], route)
        self.assertIn('Page 6', soup.title.string)
        self.assertEqual(soup.select_one('nav.g-nav a[aria-current]')['href'], '/catalogue/')
        self.assertEqual(soup.select_one('.g-crumbs strong').string, 'Browse people, page 6')
        self.assertIn('page 6', soup.select_one('meta[name=description]')['content'])
        self.assertEqual([t['href'] for t in soup.select('link[rel=canonical]')],
                         ['https://glasgow.phenotype.dev' + route])
        self.assertEqual(metadata.browse_page(result, route), result)

    def test_a_shrinking_and_regrowing_index_keeps_bookmarks_without_duplicate_rows(self):
        with TemporaryDirectory() as work:
            web = Path(work)
            folder = web / 'sources/browse'
            folder.mkdir(parents=True)
            (folder / 'index.html').write_text(SHELL)
            second = folder / 'page-2.html'
            second.write_text(SHELL)
            (folder / 'page-9.html').write_text('Hand-written')
            rows = [dict(id=f's-{n:016x}', title=f'Item {n}', records=1, citations=0) for n in range(101)]
            def render(items):
                for path, text in source_browse_pages(web, items).items():
                    path.write_text(text)
                return second.read_text()
            expected = render(rows)
            self.assertIn('Source index · Page 2', expected)
            self.assertIn('Page 2 of 2', expected)
            reduced = render(rows[:5])
            self.assertIn('noindex', reduced)
            self.assertIn('href="/sources/browse/"', reduced)
            self.assertNotIn('Page 2 of 2', reduced)
            self.assertEqual((folder / 'page-9.html').read_text(), 'Hand-written')
            self.assertEqual(render(rows), expected)

    def test_browse_years_qualify_each_event(self):
        self.assertEqual(metadata.vital_years(dict(birth_year=1830, birth_status='estimated',
                                                  death_year=1900, death_status='after')),
                         'born about 1830, died after 1900')
        self.assertEqual(metadata.vital_years(dict(birth_year=1800, birth_status='uncertain')), '')
        self.assertEqual(metadata.vital_years(dict(birth_year=1801, death_year=0, death_status='exact')), '')

    def test_year_used_for_search_must_not_become_a_birth_after_death(self):
        person = dict(birth_year=1845, birth_status='uncertain', death_year=1844, death_status='uncertain')
        vitals = {'birth': {'date': 'before 1845', 'status': 'uncertain'},
                  'death': {'date': '25 Sep 1844', 'status': 'uncertain'}}
        self.assertEqual(metadata.vital_years(person, vitals), 'born before 1845, possibly died 1844')
        vitals['birth']['date'] = 'before 1844-06-12'
        self.assertIn('born before 1844-06-12', metadata.vital_years(person, vitals))
        vitals['birth']['date'] = 'Unknown, married by 1825'
        self.assertNotIn('1825', metadata.vital_years(person, vitals))

    def test_a_surname_only_entry_keeps_its_identity_and_qualification(self):
        head = '<html><head><title>Glasgow Surname Project</title></head>'
        label = ('Glasgow', 'Glasgow (born before 1845) · Glasgow Surname Project', 'A record lead.')
        self.assertIn(label[1], metadata.reader_head(head, '/people/record-a.html', {}, label))


class ReaderTests(unittest.TestCase):
    def test_only_approved_entries_get_metadata_and_namesakes_remain_distinct(self):
        with TemporaryDirectory() as work:
            web = Path(work)
            (web / 'people').mkdir()
            (web / 'data').mkdir()
            head = ('<html><head><title>James Glasgow · Glasgow Surname Project</title>'
                    '<meta name="description" content="Genealogical record for James Glasgow."></head>')
            body = '<body><main>Kept verbatim</main></body></html>'
            rows = []
            for n in range(4):
                slug = f'glasgow-{n}'
                route = f'/people/{slug}.html'
                rows.append(dict(name='James Glasgow', id=f'Glasgow-{n}', catalogue_id=slug, html_url=route,
                                 birth_year=1700, birth_status='estimated', likely_living=n == 2, IsLiving=n == 3))
                (web / route[1:]).write_text(head + body)
            (web / 'data/people-index.json').write_text(json.dumps(rows))
            result = build_sitemap(web, refresh_metadata=True)
            self.assertEqual(result['reader_metadata'], 2)
            for n in range(4):
                path = web / f'people/glasgow-{n}.html'
                if n >= 2:
                    self.assertEqual(path.read_text(), head + body)
                    self.assertNotIn(path.name, (web / 'sitemap.xml').read_text())
                    continue
                self.assertTrue(path.read_text().endswith(body))
                page = BeautifulSoup(path.read_text(), 'html.parser')
                self.assertIn('born about 1700', page.title.text)
                self.assertIn(f'Glasgow-{n}', page.title.text)
                self.assertTrue(page.link['href'].endswith('/' + path.name))
            self.assertEqual(build_sitemap(web, refresh_metadata=True)['reader_metadata'], 0)

    def test_title_and_description_are_escaped_and_authored_text_survives(self):
        head = '<html><head><title>Written by hand</title><meta content="Original" name="description"></head>'
        label = ('Unknown', 'Replace', 'Replace')
        updated = metadata.reader_head(head, '/people/x.html', {}, label)
        self.assertIn('Written by hand', updated)
        self.assertIn('content="Original"', updated)
        head = ('<html><head><title>A &amp; B &lt;script&gt; · Source library · Glasgow Surname Project</title>'
                '<meta name="description" content="The Glasgow Surname Project: people, places, documentary records."></head>')
        result = metadata.reader_head(head, '/sources/s-0123456789abcdef/', {})
        self.assertIn('A &amp; B', result)
        self.assertNotIn('<script>', result)
        self.assertEqual(metadata.reader_head(result, '/sources/s-0123456789abcdef/', {}), result)
