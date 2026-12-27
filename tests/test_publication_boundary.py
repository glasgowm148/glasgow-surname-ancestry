import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.check_publication_boundary import audit
from tools.public_privacy import PublicPrivacy
from tools.repair_public_mirrors import project_html


class PublicationBoundaryTests(unittest.TestCase):
    def test_single_pass_checks_full_pages_and_leaves_fragments_alone(self):
        from tools.site_analytics import with_analytics
        with tempfile.TemporaryDirectory() as directory, patch('tools.check_publication_boundary.audit_approved_research', return_value=[]):
            web = Path(directory)
            (web / 'fragment.html').write_text('<article>Text</article>')
            (web / 'complete.html').write_text(with_analytics('<head></head>'))
            (web / 'missing.html').write_text('<head></head>')
            self.assertEqual(audit(web, PublicPrivacy({})), ['Missing or duplicate analytics tag: missing.html'])

    def test_approval_checks_are_limited_to_candidates_and_never_exempt_a_private_profile(self):
        from tools.public_privacy import tester_identifier_pattern
        policy = PublicPrivacy({})
        policy.tester_ids = {'EXAMPLE123'}
        policy.tester_pattern = tester_identifier_pattern(policy.tester_ids)
        policy.blocked.add('example-10')
        with (tempfile.TemporaryDirectory() as directory,
              patch('tools.check_publication_boundary.audit_approved_research', return_value=[]),
              patch('tools.check_publication_boundary.approved_document') as approved):
            web = Path(directory)
            (web / 'ordinary.txt').write_text('A historical entry.')
            (web / 'study.txt').write_text('EXAMPLE123')
            (web / 'account.txt').write_text('Example-10 EXAMPLE123')
            (web / 'panel.html').write_text('<article class="repair-tester-row"></article>')
            approved.return_value = True
            self.assertEqual(audit(web, policy), ['Withheld identifier remains: account.txt'])
            self.assertNotIn('ordinary.txt', [call.args[0] for call in approved.call_args_list])
            approved.return_value = False
            self.assertCountEqual(audit(web, policy), [
                'Withheld identifier remains: account.txt', 'Withheld identifier remains: study.txt',
                'Individual DNA panel remains: panel.html'])

    def test_rechecking_the_same_text_uses_the_current_policy(self):
        policy = PublicPrivacy({})
        for prefix in ('', 'Public narrative. ' * 500):
            text = prefix + 'A reference to Example-101.'
            policy.blocked.clear()
            policy.blocked.add('example-100')
            self.assertFalse(policy.contains_private_id(text))
            policy.blocked.remove('example-100')
            policy.blocked.add('example-101')
            self.assertTrue(policy.contains_private_id(text))

    def test_restricted_capture_cannot_bypass_release_using_a_historical_id(self):
        policy = PublicPrivacy({})
        capture = {"profile_id": "Example-100", "privacy": 35,
                   "profile_fields": {"LongName": "Restricted subject"}, "sources": [{"citation": "Restricted citation"}]}
        with tempfile.TemporaryDirectory() as directory, patch('tools.check_publication_boundary.audit_approved_research', return_value=[]):
            root = Path(directory)
            mirror = root / "mirror.json"
            page = root / "mirror.html"
            mirror.write_text(json.dumps(capture))
            page.write_text('<script type="application/json">' + json.dumps(capture) + '</script>')
            self.assertEqual(len(audit(root, policy)), 2)
            mirror.write_text(json.dumps(policy.project(capture)))
            page.write_text(project_html(page.read_text(), policy))
            self.assertEqual(audit(root, policy), [])


    def test_empty_or_opaque_files_cannot_publish_a_withheld_id_in_their_path(self):
        policy = PublicPrivacy({"Example-100": {"IsLiving": True}})
        with tempfile.TemporaryDirectory() as directory, patch('tools.check_publication_boundary.audit_approved_research', return_value=[]):
            root = Path(directory)
            for name, content in (("example-100.json", b"[]"), ("example-100.png", b"fixture")):
                (root / name).write_bytes(content)
            self.assertCountEqual(audit(root, policy), [
                "Withheld identifier remains in path: example-100.json",
                "Withheld identifier remains in path: example-100.png",
            ])


if __name__ == "__main__":
    unittest.main()
