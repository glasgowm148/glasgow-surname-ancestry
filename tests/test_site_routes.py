import json
import subprocess
import unittest

from tools.site_routes import PREFIX, read_routes, render_routes


class ProfileRoutesTests(unittest.TestCase):
    def test_legacy_and_packed_scripts_have_identical_lookups_and_icons(self):
        routes = {"example-1": "example-1", "record-abc": "example-1", "smith-2": "smith-2"}
        suffix = ';\nwindow.GlasgowIcons={"home":"icon"};\n'
        legacy = PREFIX + json.dumps(routes) + suffix
        packed = render_routes(*read_routes(legacy))
        self.assertEqual(read_routes(packed), (routes, suffix))
        self.assertEqual(render_routes(*read_routes(packed)), packed)
        program = 'const window={};' + packed + 'console.log(JSON.stringify(window))'
        browser = json.loads(subprocess.check_output(['node', '-e', program]))
        self.assertEqual(browser, {'GlasgowRoutes': routes, 'GlasgowIcons': {'home': 'icon'}})

    def test_damaged_or_conflicting_data_is_rejected(self):
        good = render_routes({'example-1': 'example-1', 'alias': 'example-1'}, ';')
        for bad in (good.replace('["example-1"]', '["alias"]'), good.replace('for(', 'if('),
                    good.replace('{"alias":"example-1"}', 'null'), 'unknown'):
            with self.assertRaises(ValueError):
                read_routes(bad)
