#!/usr/bin/env python3
"""Publish clean routes for the catalogue's primary public pages."""

from __future__ import annotations

from html import escape
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "www"
SITE_URL = "https://glasgow.phenotype.dev"
REDIRECT_MARKER = "data-clean-route-redirect"
LOCAL_FILE_LINKS = (
    '<script data-local-file-links>addEventListener("DOMContentLoaded",()=>{'
    'document.querySelectorAll(\'a[href^="#"]\').forEach(a=>{const h=a.getAttribute("href");'
    'if(h&&h!=="#")a.href=location.href.split("#")[0]+h});if(location.protocol!=="file:")return;'
    'document.querySelectorAll(\'a[href^="/"]\').forEach(a=>{const h=a.getAttribute("href"),'
    'm=h.match(/^([^?#]*)(.*)$/),p=m[1];a.href=(p==="/"?"index.html":p.endsWith("/")?'
    'p.slice(1)+"index.html":/\\.[^/]+$/.test(p)?p.slice(1):p.slice(1)+"/index.html")+m[2]})});</script>'
)

LOCAL_LINK_SCRIPT_RE = re.compile(
    r'<script\b[^>]*\bdata-local-file-links(?:\s*=\s*["\'][^"\']*["\'])?[^>]*>.*?</script>',
    re.I | re.S,
)

PAGE_ROUTES = {
    "candidate-matches.html": "/candidate-matches",
    "catalogue.html": "/catalogue",
    "changes.html": "/changes",
    "compare.html": "/compare",
    "feedback.html": "/feedback",
    "status.html": "/status",
    "timeline.html": "/timeline",
    "ydna.html": "/ydna",
    "people/early-bearers.html": "/people/early-bearers",
}

INDEX_ROUTES = {
    "index.html": "/",
    "data/index.html": "/data",
    "map/index.html": "/map",
    "places/index.html": "/places",
    "records/index.html": "/records",
}


def _rewrite_routes(text: str) -> str:
    routes = {**PAGE_ROUTES, **INDEX_ROUTES}
    routes.pop("index.html")
    for legacy, clean in routes.items():
        legacy_path = f"/{legacy}"
        text = text.replace(f"{SITE_URL}{legacy_path}", f"{SITE_URL}{clean}")
        text = text.replace(legacy_path, clean)
    text = text.replace(f"{SITE_URL}/index.html", f"{SITE_URL}/")
    text = text.replace('href="/index.html"', 'href="/"')
    return text


def _with_base(text: str, clean: str) -> str:
    depth = len([part for part in clean.strip("/").split("/") if part])
    base = f'<base href="{"../" * depth or "./"}">{LOCAL_FILE_LINKS}'
    # A base at the site root sends bare fragments to the home page. Install
    # the same fragment handler as the final repair, even for a targeted build.
    existing = re.compile(r'<base\b[^>]*\bhref\s*=[^>]*>', re.I)
    if not existing.search(text) and '<head>' not in text:
        return text
    text = LOCAL_LINK_SCRIPT_RE.sub('', text)
    if existing.search(text):
        return existing.sub(lambda _: base, text, count=1)
    return text.replace("<head>", f"<head>\n  {base}", 1)


def _with_index_redirect(text: str, clean: str) -> str:
    marker = "data-clean-index-redirect"
    script = (
        f'<script {marker}>if(location.protocol!=="file:"&&location.pathname.endsWith("/index.html"))'
        f'location.replace("{clean}"+location.search+location.hash);</script>'
    )
    if marker in text:
        return re.sub(
            rf'<script\b(?=[^>]*\b{marker}(?:\s|=|>))[^>]*>.*?</script>', script, text, count=1, flags=re.I | re.S
        )
    return text.replace("<head>", f"<head>\n  {script}", 1)


CANONICAL = re.compile(r'<link\b(?=[^>]*\brel=["\']canonical["\'])[^>]*>', re.I)


def _with_canonical(text: str, clean: str) -> str:
    """Point a page (the clean copy or its legacy x.html twin) at the clean URL.

    Legacy x.html pages stay full pages because later build steps still read
    them; the canonical link tells search engines and the sitemap which copy
    is the real one (site audit S1-06).
    """
    route = clean if clean.endswith('.html') else clean.rstrip('/') + '/'
    tag = f'<link rel="canonical" href="{SITE_URL}{escape(route, quote=True)}">'
    if CANONICAL.search(text):
        return CANONICAL.sub(lambda _: tag, text, count=1)
    return text.replace("</head>", tag + "</head>", 1)


def with_page_metadata(text: str, clean: str, description: str) -> str:
    """A reused reader shell must not advertise the original page to search engines."""
    text = _with_canonical(text, clean)
    tag = f'<meta name="description" content="{escape(description, quote=True)}">'
    pattern = r"""<meta\b(?=[^>]*\bname=["']description["'])[^>]*>"""
    text, count = re.subn(pattern, lambda _: tag, text, count=1, flags=re.I)
    return text if count else text.replace('</head>', tag + '</head>', 1)


def _with_compare_shell(source: str, web_dir: Path) -> str:
    """Keep the freshly generated comparison inside its shared site shell."""
    shell_path = web_dir / "compare" / "advanced.html"
    if not shell_path.exists():
        return source
    shell = shell_path.read_text(encoding="utf-8")
    if 'class="g-nav"' not in shell:
        return source
    main_pattern = re.compile(r"<main\b[^>]*>(.*?)</main>", re.I | re.S)
    main = main_pattern.search(source)
    if not main or not main_pattern.search(shell):
        raise ValueError("Comparison source or shared shell has no main container")

    # Preserve the generator's cautions and links as well as all controls/results.
    footer = re.search(r"<footer\b[^>]*>(.*?)</footer>", source, re.I | re.S)
    notes = (
        '<aside class="compare-panel" aria-label="About this comparison">'
        + footer[1] + '</aside>'
        if footer else ""
    )
    content = '<main id="main" class="r-main v3-compare">' + main[1] + notes + '</main>'
    shell = main_pattern.sub(lambda _: content, shell, count=1)
    shell = re.sub(r'data-g-path="[^"]*"', 'data-g-path="/compare/"', shell, count=1)
    # The catalogue's generic details/button rules must not recolour the rail.
    shell = shell.replace(
        '</head>',
        '<style id="compare-shell-overrides">'
        '.g-rail :is(.g-mobile-more-links,.g-mobile-section-links)'
        '{margin:0;border:0;border-radius:0;background:transparent}'
        '.v3-compare #compare-submit{color:#fff}'
        '</style></head>', 1,
    )
    for pattern in (r"<title>.*?</title>", r'<meta\b[^>]*name="description"[^>]*>'):
        fresh = re.search(pattern, source, re.I | re.S)
        if fresh:
            shell = re.sub(pattern, lambda _: fresh[0], shell, count=1, flags=re.I | re.S)

    # The source owns comparison data/scripts; the template owns shared UI assets.
    for asset in ("people/external-links.js", "data/compare-index.js", "people/compare.js"):
        pattern = rf'<script\b[^>]*src="/?{re.escape(asset)}(?:\?[^\"]*)?"[^>]*>\s*</script>'
        fresh = re.search(pattern, source, re.I)
        if fresh:
            script = fresh[0].replace(f'src="{asset}', f'src="/{asset}')
            shell = re.sub(pattern, lambda _: script, shell, count=1, flags=re.I)

    try:
        from tools.repair_primary_navigation import NAV, render_primary_navigation
    except ImportError:
        from repair_primary_navigation import NAV, render_primary_navigation
    return NAV.sub(lambda _: render_primary_navigation(Path("compare/index.html")), shell)


def _with_reader_shell(source: str, web_dir: Path, legacy: str, relative: Path) -> str:
    """Use the shared navigation even when the input is a standalone export."""
    template = web_dir / "resources/index.html"
    if not template.is_file() or 'id="g-navigation"' in source:
        return source
    try:
        from tools.repair_primary_navigation import repair_reader_shell_page, repair_nav_only_page, repair_site_identity_page
    except ImportError:
        from repair_primary_navigation import repair_reader_shell_page, repair_nav_only_page, repair_site_identity_page
    # Resolve portable links relative to the original top-level file before adding the base.
    shell = repair_reader_shell_page(source, Path(legacy), template.read_text(encoding="utf-8"))
    if 'id="g-navigation"' not in shell:
        return source
    shell = shell.replace(f'data-g-path="/{legacy}"', f'data-g-path="/{relative.as_posix()}"')
    return repair_site_identity_page(repair_nav_only_page(shell, relative), relative)


def publish_clean_urls(web_dir: Path = WEB_DIR) -> None:
    # Standalone research readers inherit a dossier shell, never its redirect.
    for reader in (web_dir / 'people/research-material').glob('*/index.html'):
        original = reader.read_text(encoding='utf-8')
        repaired = re.sub(r'<script\b(?=[^>]*\bdata-clean-index-redirect(?:\s|=|>))[^>]*>.*?</script>', '', original, flags=re.I | re.S)
        if repaired != original:
            reader.write_text(repaired, encoding='utf-8')
    for legacy, clean in PAGE_ROUTES.items():
        source = web_dir / legacy
        if not source.exists():
            continue
        target = web_dir / clean.lstrip("/") / "index.html"
        source_text = source.read_text(encoding="utf-8")
        if REDIRECT_MARKER in source_text:
            continue
        if clean == "/compare":
            source_text = _with_compare_shell(source_text, web_dir)
        elif clean in {"/catalogue", "/status", "/changes", "/feedback"}:
            source_text = _with_reader_shell(_with_canonical(source_text, clean), web_dir, legacy, target.relative_to(web_dir))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            _with_canonical(_with_index_redirect(_with_base(_rewrite_routes(source_text), clean), clean), clean),
            encoding="utf-8",
        )
        legacy_text = source.read_text(encoding="utf-8")
        with_canonical = _with_canonical(legacy_text, clean)
        if with_canonical != legacy_text:
            source.write_text(with_canonical, encoding="utf-8")

    for filename, clean in INDEX_ROUTES.items():
        path = web_dir / filename
        if not path.exists():
            continue
        path.write_text(
            _with_index_redirect(_rewrite_routes(path.read_text(encoding="utf-8")), clean),
            encoding="utf-8",
        )

    for filename in ("sitemap.xml", "llms.txt"):
        path = web_dir / filename
        if path.exists():
            path.write_text(_rewrite_routes(path.read_text(encoding="utf-8")), encoding="utf-8")

    rules = [f"/{legacy}  {clean}  301" for legacy, clean in PAGE_ROUTES.items()]
    rules += [f"/{legacy}  {clean}  301" for legacy, clean in INDEX_ROUTES.items()]
    (web_dir / "_redirects").write_text("\n".join(rules) + "\n", encoding="utf-8")


if __name__ == "__main__":
    publish_clean_urls()
    # /changes/ is rebuilt above from changes.html, which does not carry the
    # "Latest research" feed or the link to Latest findings: put them back, so
    # running this tool on its own never leaves the change log without them.
    import runpy
    print(dict(runpy.run_path(str(ROOT / "tools/build_latest_research.py"))["repair"]()))
