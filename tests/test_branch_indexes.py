import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.branch_indexes import refresh
from tools.publish_retired_record_redirects import redirect_page


class BranchIndexTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.web = Path(scratch.name)
        self.branch = {'kind': 'family', 'id': 'family-test', 'label': 'Group',
                       'members': ['old', 'current', 'archive', '', 'current'], 'count': 5}
        self.public = {'current': 'Current-1', 'other': 'Other-1'}
        self.directory = self.put('assets/research/branches-directory.json', {
            'groups': [{'id': 'family-test', 'people': 5, 'records': 5, 'summary': '5 people · 1850'}],
            'regions': [{'id': 'local', 'people': 100}]
        })
        self.put('assets/research/registry.json', [{'slug': 'current', 'country': 'canada'}])
        self.put('people/old.html', redirect_page('old', 'current'))
        self.put('people/archive.html', '<main>Source account</main>')
        self.put('people/archive.json', {'id': 'archive', 'native_merge_redirect': 'other',
                                        'superseded_documentary_account': {'proof': 1},
                                        'redirect_to': '/people/other.json'})
        self.put('data/records-index.json', [{'catalogue_id': x} for x in ('current', 'other', 'other', '')] +
                 [{'catalogue_id': 'current', 'map_only': True}])

    def put(self, name, content):
        path = self.web / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content))
        return path

    def test_download_counts_and_filters_follow_current_public_entries_once(self):
        directory = self.put('branches/index.html',
                             '<li data-group-id="family-test"><a>Group</a> · 5 people · 1850</li>'
                             '<a class="bd-region-card" href="/branches/local/"><strong>Here</strong>'
                             '<small>100 people</small></a>')
        family = self.put('branches/family-test/index.html',
                          '<div class="r-inline r-group-stats"><span><strong>5</strong> entries</span>'
                          '<span><strong>5</strong> associations</span><span><strong>5</strong> reviews</span></div>')
        region = self.put('branches/local/index.html',
                          '<a class="experience-topic" href="/branches/family-test/"><h3>Group</h3>'
                          '<small>5 people &middot; 5 record associations</small></a><p>Original count 5</p>')
        branches = [self.branch, {'id': 'local', 'kind': 'region', 'members': ['', 'current']}]
        output = refresh(self.web, branches, self.public, {'current'})
        self.assertEqual(output[0]['members'], ['current', 'other'])
        self.assertEqual(output[0]['countries'], {'canada': 1, 'other': 1})
        self.assertEqual(output[1]['record_count'], 1)
        self.assertEqual(self.branch['count'], 5)
        self.assertIn('2 people &middot; 3 record associations', region.read_text())
        self.assertIn('Original count 5', region.read_text())
        self.assertIn('<strong>1</strong> reviews', family.read_text())
        self.assertIn('2 people · 1850', directory.read_text())
        self.assertIn('1 catalogue entry', directory.read_text())
        self.assertEqual(json.loads(self.directory.read_text())['groups'][0]['records'], 3)
        before = directory.read_bytes(), region.read_bytes(), family.read_bytes()
        self.assertEqual(output, refresh(self.web, output, self.public, {'current'}))
        self.assertEqual(before, (directory.read_bytes(), region.read_bytes(), family.read_bytes()))

    def test_study_intro_survives_flattening_links_and_formatting(self):
        page = self.put('branches/research-group/index.html',
                        '<title>Group · Glasgow Surname Project</title>'
                        '<h1>New <em>heading</em></h1><p class="sp-standfirst">A &amp; B '
                        '<a href="/people/current.html">might be related</a>.</p>')
        original = page.read_text().split('</title>')[1]
        branch = dict(self.branch, id='research-group', kind='research', anchorIds=['Former-1'])
        result = refresh(self.web, [branch], self.public, set())[0]
        self.assertEqual(result['anchorIds'], ['Current-1', 'Other-1'])
        self.assertEqual(result['label'], 'New heading')
        self.assertEqual(result['description'], 'A & B might be related.')
        self.assertIn('<title>New heading · Glasgow Surname Project</title>', page.read_text())
        self.assertEqual(original, page.read_text().split('</title>')[1])

    def test_shared_record_counts_once_per_group_even_for_redirected_secondary_subjects(self):
        self.put('assets/unified/routes.js', 'window.GlasgowRoutes={"former":"other"};')
        self.put('data/records-index.json', [
            {'catalogue_id': 'current', 'profile_ids': ' Former |Current'},
            {'catalogue_id': '', 'profile_ids': 'Other'},
            {'catalogue_id': '', 'note': 'Other'},
            {'catalogue_id': 'current', 'profile_ids': 'Other', 'map_only': True},
        ])
        branches = [self.branch, dict(self.branch, id='other-family', members=['other']),
                    dict(self.branch, id='current-family', members=['current'])]
        result = refresh(self.web, branches, self.public, set())
        self.assertEqual([2, 2, 1], [row['record_count'] for row in result])

    def test_inconsistent_or_circular_redirects_cannot_remove_or_reassign_a_member(self):
        before = self.directory.read_bytes()
        for broken in ('<main>Same name</main>', redirect_page('old', 'old'),
                       redirect_page('old', 'current').replace('url=current', 'url=other')):
            self.put('people/old.html', broken)
            with self.assertRaises(ValueError):
                refresh(self.web, [self.branch], self.public, set())
            self.assertEqual(before, self.directory.read_bytes())
