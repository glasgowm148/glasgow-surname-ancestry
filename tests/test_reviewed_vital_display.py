import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from tools.reviewed_vital_display import apply, refresh_family_summaries


class ReviewedVitalDisplayTests(unittest.TestCase):
    def test_last_sighting_respects_explicitly_unset_death_year(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'assets/research').mkdir(parents=True)
            (root / 'people').mkdir()
            vital = dict(date='after 1900-06-15', display_date='After 15 June 1900',
                         status='uncertain', place=None, place_status='unknown')
            review = dict(status='approved', subject='Example-1', project_tree_vitals=True,
                          vitals={'death': vital}, catalogue_projection={'death_year': None})
            (root / 'assets/research/assessments.json').write_text(json.dumps({'assessments': [review]}))
            (root / 'people/example-1.json').write_text(json.dumps(
                dict(vitals=review['vitals'], research_assessments=[review])))
            person = dict(id='Example-1', died=1878, deathplace='Earlier assignment')
            model = dict(people=[person], meta={})
            apply(model, root, lambda _: 'other', {})
            self.assertIsNone(person['died'])
            self.assertEqual('After 15 June 1900', person['deathDisplay'])
            self.assertEqual('', person['deathplace'])
            self.assertIsNone(model['meta']['reviewedVitalDisplay']['Example-1']['died'])

    def test_explicit_withdrawal_clears_death_without_imputing_a_year(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'assets/research').mkdir(parents=True)
            (root / 'people').mkdir()
            vital = dict(date=None, status='unknown', place=None, place_status='unknown')
            review = dict(status='approved', subject='Example-1', project_tree_vitals=True,
                          vitals={'death': vital})
            (root / 'assets/research/assessments.json').write_text(json.dumps({'assessments': [review]}))
            path = root / 'people/example-1.json'
            dossier = dict(vitals=review['vitals'], research_assessments=[review])
            path.write_text(json.dumps(dossier))
            person = dict(id='Example-1', born=1729, died=1768,
                          deathDisplay='27 June 1768', deathplace='Ayr')
            model = dict(people=[person], meta={})
            display = apply(model, root, lambda place: 'other', {})['Example-1']
            self.assertIsNone(person['died'])
            self.assertEqual(1729, person['born'])
            self.assertEqual(('Death unknown', ''), (display['deathDisplay'], display['deathplace']))
            vital.pop('status')
            path.write_text(json.dumps(dossier))
            with self.assertRaisesRegex(ValueError, 'requires a dated'):
                apply(model, root, lambda place: 'other', {})

    def test_reviewed_death_boundary_removes_stale_exact_metadata(self):
        from bs4 import BeautifulSoup
        from tools import repair_person_hierarchy as renderer
        with TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'people').mkdir()
            dossier=dict(research_assessments=[dict(status='approved',vitals={'death':{}})],
                         vitals=dict(death=dict(date='after 1805-10-14',status='after',place='Death parish')))
            (root/'people/example-1.json').write_text(json.dumps(dossier))
            html='<html><head><script type="application/ld+json">{"@type":"Person","birthDate":"1757-11-28","deathDate":"1805-08-14","deathPlace":"Old parish"}</script></head><body><main>Old account</main></body></html>'
            with patch.object(renderer,'WEB',root), patch.object(renderer,'render_person_dossier',return_value='<h1>Example Person</h1>'), patch.object(renderer,'_set_top_bar_crumbs'), patch.object(renderer,'_ensure_unified_person_shell',side_effect=lambda soup,ident:soup):
                result=BeautifulSoup(renderer._replace_main(html,'Example-1'),'html.parser')
            data=json.loads(result.select_one('script[type="application/ld+json"]').string)
            self.assertNotIn('deathDate',data)
            self.assertEqual('Death parish',data['deathPlace'])
            self.assertEqual('1757-11-28',data['birthDate'])

    def test_death_review_reaches_family_registry_without_changing_birth(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            def write(path, value):
                path=root/path; path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(json.dumps(value))
            person=dict(id='Example-1',slug='example-1',name='Example Person',
                        birth='1757',birthPlace='Birth parish',country='birth',
                        death='1805-08-14',life='1757 – 14 August 1805',to=1805)
            write('assets/research/registry.json',[person])
            write('assets/v3/registry-packed.json',dict(fields=['slug','death','life'],rows=[['example-1',person['death'],person['life']]]))
            write('assets/research/branches.json',[])
            write('assets/research/palette.json',{})
            model=dict(meta={'reviewedVitalDisplay':{'Example-1':dict(died=1805,deathDisplay='After 14 October 1805',deathplace='Death parish',deathLocationRegion='death')}})
            refresh_family_summaries(model,root)
            row=json.loads((root/'assets/research/registry.json').read_text())[0]
            self.assertEqual(('1757','Birth parish','birth'),(row['birth'],row['birthPlace'],row['country']))
            self.assertEqual(('After 14 October 1805','Death parish','death',1805),(row['death'],row['deathPlace'],row['deathCountry'],row['to']))
            self.assertEqual('1757 – After 14 October 1805',row['life'])
            self.assertEqual(['example-1',row['death'],row['life']],json.loads((root/'assets/v3/registry-packed.json').read_text())['rows'][0])
            refresh_family_summaries(model,root)
            self.assertEqual(row,json.loads((root/'assets/research/registry.json').read_text())[0])

    def test_person_metadata_uses_the_rendered_current_name(self):
        from bs4 import BeautifulSoup
        from tools import repair_person_hierarchy as renderer
        html = '<html><head><title>Old label</title><meta property="og:title" content="Old label"><script type="application/ld+json">{"@type":"Person","name":"Old label","birthDate":"1700"}</script></head><body><main>Old account</main></body></html>'
        with patch.object(renderer, 'render_person_dossier', return_value='<h1>Recorded Person</h1>'), patch.object(renderer, '_set_top_bar_crumbs'), patch.object(renderer, '_ensure_unified_person_shell', side_effect=lambda soup, ident:soup):
            result = BeautifulSoup(renderer._replace_main(html, 'Example-1'), 'html.parser')
        self.assertTrue(result.title.string.startswith('Recorded Person'))
        self.assertEqual(result.title.string, result.select_one('meta[property="og:title"]')['content'])
        data = json.loads(result.select_one('script[type="application/ld+json"]').string)
        self.assertEqual('Recorded Person', data['name'])
        self.assertEqual('1700', data['birthDate'])

    def test_explicit_name_review_preserves_dates_and_parents(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'assets/research').mkdir(parents=True); (root/'people').mkdir()
            a = dict(subject='Example-1', status='approved', project_tree_display=True,
                     tree_projection=dict(name='Recorded Person', first='Recorded', surname='Person'))
            (root/'assets/research/assessments.json').write_text(json.dumps({'assessments': [a]}))
            (root/'people/example-1.json').write_text(json.dumps(dict(name='Recorded Person', research_assessments=[a])))
            person = dict(id='Example-1', name='Wrong label', born=1700, parents=[{'id':'Example-2'}], birthLocationRegion='birth', locationRegion='approved')
            apply(dict(people=[person], meta={}), root, lambda place:'other', {'birth':dict(label='Birth region', color='red')})
            self.assertEqual('Recorded Person', person['name'])
            self.assertEqual(1700, person['born'])
            self.assertEqual([{'id':'Example-2'}], person['parents'])
            self.assertEqual('approved', person['locationRegion'])

    def test_explicit_identity_projection_reaches_retained_atlas(self):
        from tools.sync_ancestry_atlas import overlay_model
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'assets/research').mkdir(parents=True)
            (root/'people').mkdir()
            identity = dict(name='Recorded Person', first='Recorded',
                            surname='Person', currentSurname='Person')
            assessment = dict(subject='Example-1', status='approved',
                              project_tree_display=True, tree_projection=identity)
            (root/'assets/research/assessments.json').write_text(
                json.dumps({'assessments': [assessment]}))
            (root/'people/example-1.json').write_text(json.dumps(dict(
                name='Recorded Person', research_assessments=[assessment])))
            retained = dict(
                meta={}, sections=[], landmarks=[], dna=[{'approved': 'retain'}],
                people=[dict(id='Example-1', kind='person', name='Old label',
                             first='Old', surname='Label', currentSurname='Label',
                             born=1700, note='Retained account',
                             parents=[{'id': 'Example-2'}]),
                        dict(id='Example-2', kind='person')])
            fresh = deepcopy(retained)
            fresh['meta']['date'] = '2026-11-15'
            apply(fresh, root, lambda place: 'other', {})
            result = overlay_model(retained, fresh)
            person = result['people'][0]
            self.assertEqual({key: person[key] for key in identity}, identity)
            self.assertEqual(person['born'], 1700)
            self.assertEqual(person['note'], 'Retained account')
            self.assertEqual(person['parents'], retained['people'][0]['parents'])
            self.assertEqual(result['dna'], retained['dna'])
            self.assertEqual(retained['people'][0]['name'], 'Old label')
            self.assertEqual(overlay_model(result, fresh), result)

    def test_explicit_tree_name_must_match_resolved_dossier(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'assets/research').mkdir(parents=True)
            (root/'people').mkdir()
            assessment = dict(subject='Example-1', status='approved',
                              project_tree_display=True,
                              tree_projection={'name': 'Unreviewed alternative'})
            (root/'assets/research/assessments.json').write_text(
                json.dumps({'assessments': [assessment]}))
            (root/'people/example-1.json').write_text(json.dumps(dict(
                name='Recorded Person', research_assessments=[assessment])))
            model = dict(meta={}, people=[dict(id='Example-1', name='Old label')])
            before = deepcopy(model)
            with self.assertRaisesRegex(ValueError, 'must match the resolved person name'):
                apply(model, root, lambda place: 'other', {})
            self.assertEqual(model, before)

    def test_family_summary_and_packed_registry_follow_review(self):
        from tools.site_analytics import GOOGLE_TAG, with_analytics
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            def write(path,value):
                p=root/path;p.parent.mkdir(parents=True,exist_ok=True)
                p.write_text(value if isinstance(value,str) else json.dumps(value))
            person=dict(id='Example-1',slug='example-1',name='Example Person',birth='c. 1784',birthPlace='Scotland',country='scotland',life='c. 1784 – 1864')
            write('assets/research/registry.json',[person])
            write('assets/v3/registry-packed.json',dict(fields=['slug','birth','country'],rows=[['example-1','c. 1784','scotland']]))
            write('assets/research/branches.json',[dict(id='family-example-1',kind='family',root='example-1',rootId='Example-1',label='Example Person · c. 1784',members=['example-1'],count=1,record_count=1)])
            write('assets/research/palette.json',dict(ireland=dict(label='Ireland',color='green'),other=dict(label='Other',color='grey')))
            write('branches/family-example-1/index.html',with_analytics('<html><head><title>Family</title></head><body><header class="r-page-head"><h1>Example Person · c. 1784</h1><p class="r-lead">Old summary</p></header><div class="r-country-legend">Scotland 1</div><a href="/people/example-1.html"><small>c. 1784 · Scotland</small></a></body></html>'))
            model=dict(meta={'reviewedVitalDisplay':{'Example-1':dict(born=1774,birthDisplay='About 1774',birthplace='Ireland',birthLocationRegion='ireland')}})
            refresh_family_summaries(model,root)
            registry=json.loads((root/'assets/research/registry.json').read_text())
            self.assertEqual(registry[0]['life'],'About 1774 – 1864')
            self.assertEqual(json.loads((root/'assets/v3/registry-packed.json').read_text())['rows'][0],['example-1','About 1774','ireland'])
            page=(root/'branches/family-example-1/index.html').read_text()
            self.assertIn('About 1774 · Ireland',page);self.assertNotIn('Scotland',page)
            self.assertEqual(page.count(GOOGLE_TAG),1)
            self.assertEqual(page,with_analytics(page))
            refresh_family_summaries(model,root)
            self.assertEqual((root/'branches/family-example-1/index.html').read_text(),page)

    def test_explicit_review_preserves_family_and_unreviewed_death(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'assets/research').mkdir(parents=True);(root/'people').mkdir()
            assessment=dict(subject='Example-1',status='approved',project_tree_vitals=True,vitals={'birth':{}})
            (root/'assets/research/assessments.json').write_text(json.dumps({'assessments':[assessment]}))
            (root/'people/example-1.json').write_text(json.dumps(dict(research_assessments=[assessment],vitals={'birth':dict(date='1774',display_date='About 1774',place='Ireland',status='estimated')})))
            person=dict(id='Example-1',born=1784,died=1864,parents=[{'id':'Example-2'}],birthLocationRegion='scotland')
            model=dict(people=[person],meta={});regions={'ireland':{'label':'Ireland','color':'green'}}
            display=apply(model,root,lambda place:'ireland',regions)
            self.assertEqual(person['born'],1774);self.assertEqual(person['birthplace'],'Ireland')
            self.assertEqual(person['birthDisplay'],'About 1774');self.assertTrue(person['bornApprox'])
            self.assertEqual(person['parents'],[{'id':'Example-2'}]);self.assertEqual(person['died'],1864)
            self.assertEqual(display['Example-1']['locationRegion'],'ireland')

    def test_no_explicit_projection_leaves_existing_display(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'assets/research').mkdir(parents=True)
            (root/'assets/research/assessments.json').write_text(json.dumps({'assessments':[dict(subject='Example-1',status='approved')]}))
            model=dict(people=[dict(id='Example-1',born=1784)],meta={})
            self.assertEqual(apply(model,root,lambda place:'other',{}),{})
            self.assertEqual(model['people'][0]['born'],1784)

    def test_explicit_unknown_death_place_clears_stale_tree_location(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'assets/research').mkdir(parents=True)
            (root/'people').mkdir()
            assessment = dict(subject='Example-1', status='approved', project_tree_vitals=True,
                              vitals={'death': {}})
            (root/'assets/research/assessments.json').write_text(json.dumps({'assessments': [assessment]}))
            (root/'people/example-1.json').write_text(json.dumps(dict(
                research_assessments=[assessment],
                vitals={'death': dict(date='1774-07-20', place=None, place_status='unknown')})))
            person = dict(id='Example-1', deathplace='Unsupported parish', deathLocationRegion='scotland')
            apply(dict(people=[person], meta={}), root, lambda place: self.fail('Unknown place must not be located'), {})
            self.assertEqual((1774, '1774-07-20', '', 'other'),
                             (person['died'], person['deathDisplay'], person['deathplace'], person['deathLocationRegion']))

    def test_incomplete_replacement_is_rejected(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'assets/research').mkdir(parents=True);(root/'people').mkdir()
            a=dict(subject='Example-1',status='approved',project_tree_vitals=True,vitals={'birth':{}})
            (root/'assets/research/assessments.json').write_text(json.dumps({'assessments':[a]}))
            (root/'people/example-1.json').write_text(json.dumps(dict(research_assessments=[a],vitals={'birth':dict(date='1774',place='')})))
            with self.assertRaises(ValueError):apply(dict(people=[dict(id='Example-1')],meta={}),root,lambda place:'other',{})
