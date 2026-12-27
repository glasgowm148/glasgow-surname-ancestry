import shutil
import subprocess
import unittest
from pathlib import Path

from tests._generated_data import requires_generated_data

from tools.approved_restorations import approved_document, documentary_renderer, entries, source, usable_tester_panel
from tools.atlas_birth_range import YEAR_JS
from tools.atlas_whole_tree import LOCATION_JS, MARKER, PATCHES, TREE_JS, _whole_tree_base, whole_tree_renderer

ROOT = Path(__file__).resolve().parents[1]


@requires_generated_data
class WholeTreeRendererTest(unittest.TestCase):
    def setUp(self):
        entry = entries().get('assets/research/atlas.js')
        if entry is None or not (ROOT / entry['source']).is_file():
            self.skipTest('approved atlas renderer source is not available')
        self.original = source(entry)

    def test_every_patch_applies_to_the_approved_source(self):
        for old, _ in PATCHES:
            self.assertEqual(self.original.count(old), 1, old[:70])
        page = _whole_tree_base(usable_tester_panel(self.original))
        for _, new in PATCHES:
            self.assertIn(new, page)
        self.assertIn(MARKER, page)

    def test_renderer_is_idempotent(self):
        page = documentary_renderer(usable_tester_panel(self.original))
        self.assertEqual(documentary_renderer(page), page)
        self.assertEqual(whole_tree_renderer(page), page)

    def test_old_generated_family_block_is_replaced_without_duplicate_javascript(self):
        page = documentary_renderer(usable_tester_panel(self.original))
        previous = page.replace(TREE_JS, TREE_JS.replace('const explicitSiblings=', 'const previousSiblings='))
        self.assertNotEqual(previous, page)
        upgraded = documentary_renderer(previous)
        self.assertEqual(upgraded, page)
        self.assertEqual(upgraded.count('const TREE='), 1)

    def test_camera_easing_cannot_run_backwards(self):
        page = whole_tree_renderer(self.original)
        self.assertIn('clamp((t-start)/280,0,1)', page)
        self.assertNotIn('Math.min(1,(t-start)/280)', page)

    def test_grandparents_filter_is_wired(self):
        page = whole_tree_renderer(self.original)
        for token in ('function setGrand(', 'id="grand-toggle"', "&filter=grandparents", 'drawGrandLabels(guard,z)'):
            self.assertIn(token, page)

    def test_birth_surname_and_sex_filters_preserve_matching_descendants(self):
        page = whole_tree_renderer(self.original)
        self.assertIn("const personFilters = {glasgow: true, male: true}", page)
        self.assertIn("person.surname || ''", page)
        self.assertIn("person.sex || ''", page)
        self.assertIn("!matchesPersonFilters(P.get(id))){for(const child of n.children)visit(child);return}", page)
        self.assertIn("visible.has(e.a)&&visible.has(e.b)", page)

    def test_family_areas_and_pins(self):
        page = whole_tree_renderer(self.original)
        self.assertIn('familyAreaHit(x,y)', page)
        self.assertIn('drawFamilyAreas(c,R)', page)
        self.assertIn(' drawCanopyRim(c,R,guard,fw);\n if(state.pins)for(const d of DNA.values()){', page)

    def test_prism_features_are_wired(self):
        page = whole_tree_renderer(self.original)
        for token in ('function setBranch(', 'id="colour-branch"', "'&colour='+(state.evidence?'evidence':'branch')", 'function drawGapMarks(', "k.id='canopy-key'",
                      'father-uncertain', 'function enterSun(', 'function drawSun(', '&sun=', "case 'sun':enterSun(id)",
                      'function setLayout(', 'id="layout-gen"', '&layout=gen', 'if(atlasGenMode)r='):
            self.assertIn(token, page)

    def test_research_layer_is_wired(self):
        page = whole_tree_renderer(self.original)
        for token in ('function setLineColour(', 'id="colour-evidence"', '&colour=', 'function evidenceColour(',
                      '/assets/research/tree-research-status.json', 'function openHunt(', 'function openYdna(',
                      'function exportMarked(', 'function markFilter(', "data-key-mode=\"all\"", "case 'hunt':openHunt()", '${rsLine(p.id)}', 'a link needs a record'):
            self.assertIn(token, page)

    def test_public_renderer_matches_the_approved_transform(self):
        path = ROOT / 'www/assets/research/atlas.js'
        if not path.exists():
            self.skipTest('local site not built')
        self.assertTrue(approved_document('assets/research/atlas.js', path.read_text()))


class WholeTreePassThroughTest(unittest.TestCase):
    def test_pages_without_the_canopy_pass_through(self):
        self.assertEqual(whole_tree_renderer('const x=1;'), 'const x=1;')

    @unittest.skipUnless(shutil.which('node'), 'requires Node.js')
    def test_birth_range_is_inclusive_and_resets_both_limits(self):
        result = subprocess.run(['node'], input=YEAR_JS + r'''
const assert = require('node:assert/strict');
const state = {maxYear:2030};
const document = {getElementById: () => null};
const $ = () => null, hideTooltip = () => {}, canopyDirty = () => {};
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
const P = new Map(Object.entries({older:1899, first:1900, last:1920, later:1921, undated:0}));
const yearNum = y => y;
const shown = () => [...P.keys()].filter(id => yearShown({id,displayYear:1920}));
assert.deepEqual(shown(), [...P.keys()]);
setMinYear(1900);
assert.deepEqual(shown(), ['first','last','later']);
setMaxYear(1920);
assert.deepEqual(shown(), ['first','last']);
assert.equal(birthRangeLabel(), 'Born 1900–1920');
setMinYear(1921);
assert.equal(state.maxYear, 1921);
assert.deepEqual(shown(), ['later']);
setMaxYear(1900);
assert.deepEqual(shown(), ['first']);
setBirthRange(null, YEAR_MAX);
assert.equal(birthRangeLabel(), 'All years');
assert.deepEqual(shown(), [...P.keys()]);
''', text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)


class BranchLocationTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'requires Node.js')
    def test_matching_place_selects_whole_component_not_locality_group(self):
        result = subprocess.run(['node'], input=LOCATION_JS + r'''
const assert = require('node:assert/strict');
const norm = value => String(value || '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
const P = new Map(Object.entries({
  founder: {birthplace: 'Belfast'}, daughter: {deathplace: 'Ayr, Ayrshire, Scotland'},
  unrelated: {birthplace: 'Lancashire'},
  small: {recordPlace: 'Kilbirnie, North Ayrshire'},
}));
const components = [{primary: 'founder', ids: ['founder', 'daughter']},
  {primary: 'unrelated', ids: ['unrelated']}, {primary: 'small', ids: ['small']}];
locationQuery = 'ayrshire';
locationResult = matchLocationBranches('  AYRSHÍRE  ', components, P);
assert.deepEqual([...locationResult.families], ['founder', 'small']);
assert.deepEqual([...locationResult.matches], ['daughter', 'small']);
assert.equal(matchLocationBranches('shire', components, P).families.size, 0);
assert.equal(matchLocationBranches('??', components, P).families.size, 0);
const state = {early: false, sun: null, maxYear: 2030, colourMode: 'journeys'};
const atlas = {nodes: components.flatMap(c => c.ids.map(id => ({id, component: c.primary, type: 'person'})))};
atlas.map = new Map(atlas.nodes.map(n => [n.id, n]));
const yearShown = () => true;
const edgePaths = predicate => [{a: 'founder', b: 'daughter'}, {a: 'daughter', b: 'unrelated'}].filter(predicate);
const view = locationCanopy();
assert.deepEqual([...view.visible], ['founder', 'daughter', 'small']);
assert.equal(view.paths.length, 1);
assert.equal(locationWedge({ids: ['unrelated', 'small']}), true);
assert.equal(locationWedge({ids: ['unrelated']}), false);
locationQuery = '';
assert.equal(locationWedge({ids: ['unrelated']}), true);
''', text=True, capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
