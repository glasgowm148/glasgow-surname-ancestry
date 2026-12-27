"""Clean deployment routes must not break direct local HTML use."""

import tempfile
import unittest
from pathlib import Path

from tools.publish_clean_urls import publish_clean_urls


class PublishCleanUrlsTest(unittest.TestCase):
    def test_catalogue_refresh_keeps_the_shared_rail_and_current_search(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            (web / 'resources').mkdir()
            (web / 'resources/index.html').write_text(
                '<html><head><title>Resources</title></head><body><aside id="g-navigation">'
                '<nav class="g-nav"></nav></aside><main>Resources</main></body></html>')
            (web / 'catalogue.html').write_text(
                '<html><head></head><body><main><a href="people/example.html">Ada</a></main>'
                '<script defer src="people/search.js?v=abc"></script></body></html>')
            (web / 'status.html').write_text(
                '<html><head></head><body><main><h1>Catalogue status</h1><p>Current totals</p></main></body></html>')
            for route in ("changes", "feedback"):
                (web / f'{route}.html').write_text(
                    f'<html><head></head><body><main>{route}</main><script id="{route}-context"></script></body></html>')
            publish_clean_urls(web)
            for route in ("changes", "feedback"):
                shell = (web / route / 'index.html').read_text()
                self.assertIn('href="/about/" aria-current="page"', shell)
                self.assertEqual(shell.count(f'id="{route}-context"'), 1)
            status = (web / 'status/index.html').read_text()
            self.assertIn('data-g-path="/status/index.html"', status)
            self.assertIn('Current totals', status)
            self.assertEqual(status.count('id="g-navigation"'), 1)
            page = web / 'catalogue/index.html'
            first = page.read_text()
            self.assertIn('href="/catalogue/" aria-current="page"', first)
            self.assertIn('href="/people/example.html"', first)
            self.assertIn('src="/people/search.js?v=abc"', first)
            self.assertEqual(first.count('id="g-navigation"'), 1)
            publish_clean_urls(web)
            self.assertEqual(first, page.read_text())


    def test_normalized_redirect_is_replaced_and_existing_readers_keep_their_route(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            inherited = '<script data-clean-index-redirect="">location.replace("/")</script>'
            (web / 'catalogue.html').write_text('<html><head>' + inherited + '</head></html>')
            reader = web / 'people/research-material/person-123/index.html'
            reader.parent.mkdir(parents=True)
            reader.write_text('<html><head>' + inherited + '</head><main>Complete evidence</main></html>')
            publish_clean_urls(web)
            page = (web / 'catalogue/index.html').read_text()
            self.assertIn('location.replace("/catalogue"+location.search+location.hash)', page)
            self.assertEqual(page.count('data-clean-index-redirect'), 1)
            self.assertNotIn('data-clean-index-redirect', reader.read_text())
            self.assertIn('Complete evidence', reader.read_text())

    def test_legacy_html_remains_portable(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            source = web / "catalogue.html"
            original = '<html><head></head><body><a href="index.html">Home</a></body></html>'
            source.write_text(original, encoding="utf-8")

            publish_clean_urls(web)

            # The legacy copy keeps its portable links and gains only a
            # canonical link to the clean route (site audit S1-06).
            canonical = '<link rel="canonical" href="https://glasgow.phenotype.dev/catalogue/">'
            self.assertEqual(source.read_text(encoding="utf-8"), original.replace("</head>", canonical + "</head>"))
            publish_clean_urls(web)
            self.assertEqual(source.read_text(encoding="utf-8").count('rel="canonical"'), 1)
            clean = (web / "catalogue" / "index.html").read_text(encoding="utf-8")
            self.assertEqual(clean.count(canonical), 1)
            self.assertIn('<base href="../">', clean)
            self.assertIn('location.protocol!=="file:"', clean)
            self.assertIn('data-local-file-links', clean)
            self.assertIn('href="index.html"', clean)
            self.assertIn("/catalogue.html  /catalogue  301", (web / "_redirects").read_text(encoding="utf-8"))

    def test_clean_timeline_keeps_anchor_and_skip_links_on_the_same_document(self):
        from tools.publish_clean_urls import _with_base
        source = ('<head><base href="../"/><script data-local-file-links="">obsolete()</script></head>'
                  '<a href="#main">Skip</a><a href="#R-U106">Timeline</a>')
        first = _with_base(source, '/timeline')
        self.assertEqual(first, _with_base(first, '/timeline'))
        self.assertEqual(first.count('data-local-file-links'), 1)
        self.assertNotIn('obsolete', first)
        self.assertIn('location.href.split("#")[0]+h', first)
        self.assertIn('href="#R-U106"', first)
        self.assertIn('href="#main"', first)

    def test_root_index_stays_open_and_keeps_local_links_under_file_scheme(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            home = web / "index.html"
            home.write_text(
                '<html><head><script data-clean-index-redirect>location.replace("/")</script></head>'
                '<body><a href="catalogue.html">Catalogue</a></body></html>',
                encoding="utf-8",
            )

            publish_clean_urls(web)

            output = home.read_text(encoding="utf-8")
            self.assertIn('location.protocol!=="file:"', output)
            self.assertIn('href="catalogue.html"', output)

    def test_comparison_rebuild_refreshes_content_inside_shared_navigation(self):
        with tempfile.TemporaryDirectory() as directory:
            web = Path(directory)
            (web / "compare").mkdir()
            (web / "compare" / "advanced.html").write_text(
                '<html><head><title>Old comparison</title></head>'
                '<body data-g-path="/compare/advanced.html"><aside class="g-rail">'
                '<nav class="g-nav">Old navigation</nav></aside>'
                '<main>Old comparison controls</main>'
                '<script src="/data/compare-index.js?v=old"></script>'
                '<script src="/people/compare.js?v=old" defer></script></body></html>',
                encoding="utf-8",
            )
            source = web / "compare.html"
            for generation in ("first", "updated"):
                source.write_text(
                    '<html><head><title>Compare people</title></head><body>'
                    f'<main><input id="compare-a"><input id="compare-b">{generation}'
                    '<div id="compare-results"></div></main>'
                    '<footer><p>Shared places do not prove kinship.</p></footer>'
                    f'<script src="data/compare-index.js?v={generation}"></script>'
                    f'<script src="people/compare.js?v={generation}" defer></script>'
                    '</body></html>', encoding="utf-8",
                )
                publish_clean_urls(web)
                output = (web / "compare" / "index.html").read_text(encoding="utf-8")
                self.assertEqual(output.count('class="g-rail"'), 1)
                self.assertEqual(output.count('class="g-nav"'), 1)
                self.assertIn('href="/research/" aria-current="page"', output)
                self.assertIn('data-g-path="/compare/"', output)
                self.assertIn('<title>Compare people</title>', output)
                self.assertIn(f'id="compare-b">{generation}', output)
                self.assertIn('id="compare-results"', output)
                self.assertIn('Shared places do not prove kinship.', output)
                self.assertIn(f'src="/data/compare-index.js?v={generation}"', output)
                self.assertIn(f'src="/people/compare.js?v={generation}" defer', output)
                self.assertIn('<base href="../">', output)
                self.assertNotIn('Old comparison', output)
                publish_clean_urls(web)
                self.assertEqual(
                    (web / "compare" / "index.html").read_text(encoding="utf-8"), output
                )


if __name__ == "__main__":
    unittest.main()
