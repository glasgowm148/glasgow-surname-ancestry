import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from tools.page_fragments import optimize_page

class PageFragmentsTests(unittest.TestCase):
    def test_targeted_build_preserves_other_pages_and_exposes_complete_evidence(self):
        from tools.finalize_site import optimize_dossiers
        from tools.site_html import read_html
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            selected = root / "people" / "updated.html"
            selected.parent.mkdir()
            other = selected.with_name("existing.html")
            evidence = "A citation with an original transcription. " * 3000
            body = f'<main><details><summary>Evidence</summary><p>{evidence}</p></details></main>'
            selected.write_text(body)
            other.write_text(body)
            self.assertEqual(optimize_dossiers(root, slugs=["updated"]), {"fragment_pages": 1, "fragments": 1})
            self.assertEqual(other.read_text(), body)
            self.assertIn(evidence, read_html(selected, root))
            reader = next((root / "people/research-material").glob("*/index.html"))
            self.assertIn(evidence, reader.read_text())
            self.assertFalse(optimize_dossiers(root, slugs=["updated"]))

    def test_standalone_reader_does_not_inherit_homepage_redirect(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            html = '<html><head><script data-clean-index-redirect="">location.replace("/")</script></head><body><main><details><summary>Evidence</summary><p>' + 'x' * 60000 + '</p></details></main></body></html>'
            _, stats = optimize_page(html, 'people/test.html', root)
            self.assertEqual(stats['extracted'], 1)
            reader = next((root / 'people/research-material').glob('*/index.html')).read_text()
            self.assertNotIn('data-clean-index-redirect', reader)
            self.assertIn('Back to original page', reader)

    def test_large_details_and_idempotence(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp); html = '<details id="research-note-a"><summary>Sources</summary><p>' + "e" * 60000 + "</p></details>"
            out, stats = optimize_page(html, "people/test.html", root)
            self.assertEqual(stats["extracted"], 1); self.assertIn("data-r-fragment=", out)
            reader = next((root / "people/research-material").glob("*/index.html")); self.assertIn("e" * 60000, reader.read_text())
            again, second = optimize_page(out, "people/test.html", root); self.assertEqual(second["extracted"], 0); self.assertEqual(again, out)

    def test_nested_and_anchors(self):
        with TemporaryDirectory() as tmp:
            inner = '<details id="inner"><summary>Inner</summary><p>' + "x" * 30000 + "</p></details>"
            html = '<details id="outer"><summary>Outer</summary><a id="target"></a>' + inner + "y" * 30000 + "</details>"
            out, stats = optimize_page(html, "x.html", Path(tmp)); self.assertEqual(stats["extracted"], 1); self.assertIn('data-r-fragment-anchors="target inner"', out)

    def test_profile_update_preserves_textarea(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp); value = "complete revised profile " + "z" * 55000
            html = '<section id="wikitree-update" class="profile-update-panel"><textarea>' + value + "</textarea></section>"
            out, stats = optimize_page(html, "people/p.html", root); self.assertEqual(stats["extracted"], 1); self.assertIn('id="wikitree-update"', out)
            fragment = next((root / "assets/research/fragments").glob("*.html")).read_text(); self.assertIn(value, fragment); self.assertNotIn('id="wikitree-update"', fragment)

    def test_duplicate_notes_and_unsafe_path(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp); out, stats = optimize_page('<p id="research-note-a">one</p><p id="research-note-a">two</p>', "x.html", root)
            self.assertEqual(stats["extracted"], 0); self.assertEqual(out.count('id="research-note-a"'), 1)
            with self.assertRaises(ValueError): optimize_page("<p>x</p>", "../outside.html", root)

if __name__ == "__main__": unittest.main()
