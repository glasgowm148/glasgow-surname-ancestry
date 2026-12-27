import json,tempfile,unittest
from tests._generated_data import requires_generated_data
from pathlib import Path
from unittest.mock import patch
from bs4 import BeautifulSoup
from tools import build_free_space_site, free_space_edition as edition
from tools.public_privacy import PublicPrivacy
from tools.sync_free_space_edition import assessment, compare

class FreeSpaceEditionTests(unittest.TestCase):
    def test_study_refresh_preserves_local_text_and_comparison(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'edited.wiki'
            source.write_text('[[Glasgow-123|A member]]')
            index = root / 'edition.json'
            index.write_text(json.dumps({'pages': {'A': {'url': '/free-space/a/', 'editionFile': source.name,
                                                         'publicHash': edition.digest(source.read_text())}}}))
            page = root / 'www/free-space/a/index.html'
            page.parent.mkdir(parents=True)
            preserved = '</header>\r\n<article>Local edits<textarea>Original</textarea></article></main>'
            page.write_bytes(('<main class="fsp-main"><header>Study' + preserved).encode())
            branches = root / 'www/assets/research/branches.json'
            branches.parent.mkdir(parents=True)
            branches.write_text(json.dumps([{'id': 'county', 'kind': 'research', 'members': ['glasgow-123']}]))
            with patch.object(edition, 'ROOT', root), patch.object(edition, 'EDITION', index):
                self.assertEqual(edition.refresh_study_links(['A']), 1)
                self.assertEqual(edition.refresh_study_links(['A']), 0)
                self.assertIn('href="/branches/county/"', page.read_text())
                self.assertTrue(page.read_bytes().endswith(preserved.encode()))
                source.write_text('Unreviewed change')
                with self.assertRaises(ValueError):
                    edition.refresh_study_links(['A'])

    def test_local_heading_owns_its_slug_and_obsolete_jump_finds_the_section(self):
        text = ('<span id="people_index"></span>\n== People index ==\n'
                '[[#robert_records|Compare entries]]\n== Comparing the early Robert records ==')
        page = BeautifulSoup(edition.Renderer([]).render(text), 'html.parser')
        self.assertEqual([tag.name for tag in page.select('#people-index')], ['h2'])
        self.assertEqual(page.a['href'], '#comparing-the-early-robert-records')

    def test_use_local_fragments_only_if_the_edition_has_a_target(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(edition, 'ROOT', Path(directory)):
            web = Path(directory) / 'www'
            (web / 'study').mkdir(parents=True)
            (web / 'study/index.html').write_text('<h2 id="surname-story">Origins</h2>')
            (web / 'people').mkdir()
            (web / 'people/glasgow-99.html').write_text('<h2 id="overview">Overview</h2>')
            renderer = edition.Renderer([dict(wikitreeId='Space:Glasgow Name Study', url='/study/')])
            self.assertEqual(renderer.href('Space:Glasgow Name Study#Origins .281258 x 1479.29'),
                             '/study/#surname-story')
            self.assertEqual(renderer.href('Glasgow-99#overview'), '/people/glasgow-99.html#overview')
            for link in ['Glasgow-99#comments', 'Space:Glasgow_Name_Study#Missing']:
                self.assertEqual(renderer.href(link), 'https://www.wikitree.com/wiki/' + link)

    def test_rich_reading_preserves_tables_links_named_refs_and_escapes_scripts(self):
        pages=[{'wikitreeId':'Space:Second study','url':'/free-space/second/'}]
        text="== Evidence ==\nA '''proved''' occurrence [[Space:Second study|follow-up]]<ref name=record>[https://example.org/record Original register], p. 4.</ref>\n\n{| class=wikitable\n! Person !! Year\n|-\n| John || 1400<ref name=record/>\n|}\n\n* Item\n** Nested item\n<script>alert(1)</script>"
        html=edition.Renderer(pages).render(text);s=BeautifulSoup(html,'html.parser')
        self.assertEqual(s.h2.get_text(),'Evidence');self.assertEqual(s.find('a',href='/free-space/second/').get_text(),'follow-up')
        self.assertEqual([c.get_text(strip=True) for c in s.select('table td')],['John','1400[1]'])
        self.assertEqual(len(s.select('.fsp-citations li')),1);self.assertEqual(len(s.select('sup a[href="#citation-1"]')),2)
        self.assertIsNotNone(s.select_one('ul ul li'));self.assertNotIn('alert(1)',html)
    def test_overview_keeps_incoming_section_links_and_one_source_list(self):
        text = ('<span id="current_conclusion"></span>\n== Origins ==\n'
                'A record<ref>Charter</ref>\n== Sources ==\n<references />\n')
        renderer = edition.Renderer([])
        page = BeautifulSoup(renderer.render(text), 'html.parser')
        self.assertIsNotNone(page.select_one(renderer.href('#current_conclusion')))
        self.assertIsNotNone(page.select_one('#sources'))
        self.assertEqual([h.text for h in page.select('h2')], ['Origins', 'Source references'])
        self.assertEqual(page.select_one('.fsp-citations li').text, 'Charter')

    def test_study_photo_and_maps_keep_their_own_links_and_labels(self):
        text = ('{{Image|file=Glasgow_Name_Study-1.jpg|caption=Kilwinning Abbey}}\n\n'
                '{{Image|file=The_Ayrshire_Crossroads-1.png|label=Ayrshire parishes}}')
        page = BeautifulSoup(edition.Renderer([]).render(text), 'html.parser')
        photo, map_image = page.select('figure a')
        self.assertTrue(photo['href'].endswith('/photo/jpg/Glasgow_Name_Study-1'))
        self.assertEqual(photo.img['alt'], 'Kilwinning Abbey')
        self.assertTrue(map_image['href'].endswith('/photo/png/The_Ayrshire_Crossroads-1'))
        self.assertEqual(map_image.img['alt'], 'Ayrshire parishes')

    def test_study_welcome_preserves_project_emblem_and_join_link(self):
        text = ('<div class="glasgow-welcome" style="display:none">\n'
                '<div>{{Image|file=One_Name_Studies_Project_Images.png}}</div>\n'
                '<div>[[#Join the study|Join the study]]</div>\n</div>\n\n== Join the study ==')
        page = BeautifulSoup(edition.Renderer([]).render(text), 'html.parser')
        panel = page.select_one('.fsp-welcome')
        self.assertIsNone(panel.find_parent('p'))
        self.assertFalse(panel.has_attr('style'))
        self.assertEqual(panel.img.parent['href'], 'https://www.wikitree.com/wiki/Project:One_Name_Studies')
        self.assertEqual(panel.select_one('a[href^="#"]')['href'], '#' + page.h2['id'])

    def test_study_directory_and_panels_use_reader_styles_only(self):
        text = ('<div class="glasgow-tartan">{{Image|file=Glasgow_Name_Study-1.png}}</div>\n\n'
                '<div class="glasgow-stats" style="display:none"><div><b>170</b><br>Family groups</div></div>\n'
                '<div class="glasgow-credit">Family atlas</div>\n\n'
                '<div class="glasgow-invitation"><div><span id="Join_the_study"></span>Join the study</div></div>\n\n'
                '{| class="glasgow-directory"\n! scope="row" | Start here\n| [[#Join the study|Join the study]]\n'
                '|-\n! scope="row" | Origins\n| Medieval register\n|}\n\n'
                '<div class="glasgow-unrecognised">Plain text</div>')
        page = BeautifulSoup(edition.Renderer([]).render(text), 'html.parser')
        self.assertTrue(page.select_one('.fsp-tartan a')['href'].endswith('/photo/png/Glasgow_Name_Study-1'))
        self.assertEqual(page.select_one('.fsp-stats b').text, '170')
        self.assertEqual(page.select_one('.fsp-credit').text, 'Family atlas')
        self.assertIsNotNone(page.select_one('.fsp-invitation #join-the-study'))
        self.assertEqual([h.text.strip() for h in page.select('.fsp-directory th[scope="row"]')], ['Start here', 'Origins'])
        self.assertEqual(page.select_one('.fsp-directory tr:first-child a')['href'], '#join-the-study')
        self.assertFalse(page.select('p .fsp-stats, [style], .fsp-unrecognised, .glasgow-unrecognised'))

    def test_whole_tree_preview_links_to_image_and_interactive_tree(self):
        text = ('{{Image|file=Glasgow_Name_Study-5.png|size=670|label=Mapped Glasgow births}}\n\n'
                '{{Image|file=Glasgow_Name_Study-6.png|align=c|size=620|label=Glasgow family branches'
                '|caption=[https://glasgow.phenotype.dev/onetree/#view=all Explore the interactive family tree]}}')
        page = BeautifulSoup(edition.Renderer([]).render(text), 'html.parser')
        birth_map = page.select_one('figure.fsp-birth-map')
        self.assertTrue(birth_map.img['src'].endswith('/5/51/Glasgow_Name_Study-5.png'))
        self.assertEqual(birth_map.img['alt'], 'Mapped Glasgow births')
        figure = page.select_one('figure.fsp-tree-preview')
        self.assertTrue(figure.a['href'].endswith('/photo/png/Glasgow_Name_Study-6'))
        self.assertTrue(figure.img['src'].endswith('/8/86/Glasgow_Name_Study-6.png'))
        self.assertEqual(figure.img['alt'], 'Glasgow family branches')
        self.assertEqual(figure.figcaption.a['href'], '/onetree/#view=all')
        self.assertEqual(figure.figcaption.text, 'Explore the interactive family tree')

    def test_sensitive_matches_are_withheld_without_losing_historical_account(self):
        policy=PublicPrivacy([('Living-1',{'IsLiving':1,'withheld':True})])
        text='== Historical research ==\n[[Glasgow-951|Alexander]] appears in 1851.\n\n== My Matches ==\nA named match with kit_num=SECRET and [[Living-1|Someone]].'
        public,removed=edition.public_text(text,policy,'Space:Personal genetic exploration')
        self.assertIn('1851',public);self.assertNotIn('SECRET',public);self.assertNotIn('Living-1',public);self.assertGreater(removed,0)
    def test_protocol_notebook_redacts_private_rows_and_shared_copy_urls(self):
        record = "    - A sensitive undated household row"
        evidence = "An original 1630 protocol gives the historical holding."
        text = f"{evidence}\n\n{record}\nhttps://checkvist.com/p/example-guide\n"
        page = "Space:Glasgow Surname Protocol Books"
        with tempfile.TemporaryDirectory() as d:
            rules = Path(d) / "rules.json"
            rules.write_text(json.dumps([edition.digest(record.strip())]))
            with patch.object(edition, "PROTOCOL_PRIVACY_RULES", rules):
                policy = PublicPrivacy({})
                clean, removed = edition.public_text(text, policy, page)
                self.assertIn(evidence, clean)
                self.assertNotIn(record.strip(), clean)
                self.assertNotIn("checkvist.com", clean)
                self.assertEqual(2, removed)
                self.assertEqual((clean, 0), edition.public_text(clean, policy, page))
                self.assertEqual((text, 0), edition.public_text(text, policy, "Space:Other"))

    def test_local_edits_survive_source_refresh_and_repeated_builds(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);source_file=root/'source.wiki';source_file.write_text('Original source')
            meta={'wikitreeId':'Space:Study','title':'Study','category':'Families and case studies','localFile':'source.wiki'}
            source={'pages':[meta],'capturedAt':'2026-08-29'}
            with patch.object(edition,'from_sources',return_value=PublicPrivacy({})),patch.object(edition,'ROOT',root),patch.object(edition,'EDITION',root/'edition.json'):
                page=edition.prepare([meta],source,{'studies':[]})[0];local=root/page['editionFile'];local.write_text('Local correction')
                source_file.write_text('Remote/source refresh')
                for _ in range(2):edition.prepare([meta],source,{'studies':[]});self.assertEqual(local.read_text(),'Local correction')
    def test_reader_guide_keeps_jump_links_without_wikitree_contents_markup(self):
        source = '__NOTOC__\n[[#The_farm|Ohio]]\n<span id="The_farm"></span>\n=== The letter ===\nJohn'
        page = BeautifulSoup(edition.Renderer([]).render(source), 'html.parser')
        self.assertNotIn('__NOTOC__', page.get_text())
        self.assertEqual(page.select_one(page.a['href']).find_next_sibling().name, 'h3')
        self.assertEqual(len(page.select('#the-farm')), 1)

    def test_three_way_states_preserve_conflicts(self):
        self.assertEqual(assessment('a','a'),'Both editions match')
        self.assertIn('First comparison',assessment('a','b'))
        self.assertIn('WikiTree changed',assessment('base','new','base'))
        self.assertIn('Local changes',assessment('local','base','base'))
        self.assertIn('Both editions changed',assessment('local','remote','base'))
    def test_unresolved_first_comparison_stays_unresolved_on_a_repeat_pull(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'local.wiki';p.write_text('Maintained local account')
            page={'wikitreeId':'Space:Study','editionFile':str(p)}
            with patch('tools.sync_free_space_edition.from_sources',return_value=PublicPrivacy({})):
                first=compare(page,'Different remote account',{})
                second=compare(page,'Different remote account',first)
            self.assertIn('First comparison',second['status'])
            self.assertIsNone(second['basePublicText'])

    @requires_generated_data
    def test_all_public_entries_have_local_reading_pages_and_safe_drafts(self):
        root=Path(__file__).resolve().parents[1];rows=json.loads((root/'www/assets/research/free-space-index.json').read_text())
        source = json.loads(build_free_space_site.SOURCE.read_text())
        expected = build_free_space_site.unique_pages(source)
        self.assertCountEqual([r['wikitreeId'] for r in rows], [p['wikitreeId'] for p in expected])
        for row in rows:
            text=(root/'www'/row['url'].strip('/')/'index.html').read_text()
            self.assertIn('fsp-reading',text);self.assertIn('Complete local WikiTree draft',text);self.assertNotIn('kit_num=',text);self.assertNotIn('research/free-space-pages/',text)
        self.assertGreater(rows[0]['importance'],rows[-1]['importance'])
