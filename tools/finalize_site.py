"""Shared deterministic presentation finalizer for targeted builds and releases."""
from __future__ import annotations
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))


def write_data_versions(site_root: Path) -> None:
    """Version the public JSON mirrors consumed by the catalogue and atlas."""
    paths = {path for folder in ('data', 'assets/research', 'assets/v3')
             for path in (site_root / folder).glob('*.json')}
    versions = {'/' + p.relative_to(site_root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()[:10]
                for p in sorted(paths)}
    (site_root / 'assets/unified/data-versions.js').write_text(
        'globalThis.GlasgowDataVersions=' + json.dumps(versions, separators=(',', ':')) + ';\n')


def install_reader_scripts(site_root: Path) -> dict[str, int]:
    """Refresh shared reader assets without rebuilding research or catalogue pages."""
    from tools.site_search import install_search
    from tools.site_routes import compact_routes
    compact_routes(site_root)
    copies = {
        'people/search.js': 'catalogue_search.js',
        'people/profile-update.js': 'profile_update.js',
        'records/search.js': 'record_search.js',
        'assets/research/branches-directory.js': 'branches_directory.js',
        'assets/research/core.js': 'site_sources/performance/core.js',
        'assets/unified/site-metrics.js': 'site_metrics.js',
        'assets/unified/section-submenus.js': 'section_submenus.js',
        'assets/unified/section-submenus.css': 'section_submenus.css',
        'assets/unified/person-journey.js': 'site_sources/person_journey.js',
        'assets/repair/statistics-layout.js': 'statistics_layout.js',
    }
    for destination, source in copies.items():
        path = site_root / destination
        content = (ROOT / 'tools' / source).read_text()
        if not path.exists() or path.read_text() != content:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
    return install_search(site_root)


def optimize_dossiers(site_root: Path, *, slugs=None) -> Counter:
    """Split large collapsed sections on selected dossiers, leaving other pages untouched."""
    from tools.page_fragments import optimize_page

    selected = None if slugs is None else set(slugs)
    counts = Counter()
    # Standalone evidence readers live below people/ and must never be split again.
    for path in (site_root / "people").glob("*.html"):
        if selected is not None and path.stem not in selected:
            continue
        if path.stat().st_size < 100_000:
            continue
        before = path.read_text(encoding="utf-8")
        after, stats = optimize_page(before, path.relative_to(site_root), site_root)
        if after != before:
            path.write_text(after, encoding="utf-8")
            counts["fragment_pages"] += 1
        counts["fragments"] += stats["extracted"]
    return counts


def finalize(site_root=ROOT/'www'):
    from tools.catalogue_search_index import build as build_search
    from tools.site_payloads import build as build_atlas
    from tools.site_assets import deduplicate_assets
    from tools.stamp_asset_versions import stamp
    from tools.catalogue_search_markup import apply_layout, PAGES
    from tools.catalogue_theme import write_catalogue_css
    from tools.repair_person_hierarchy import CSS as person_css
    from tools.site_analytics import with_analytics
    from tools.repair_release_readiness import snapshot, about_dates
    from datetime import date, datetime
    from tools.publish_reviewed_collections import publish as publish_collections
    from tools.ingest_canonical_records import publish_reviewed
    from tools.repair_unified_site import repair_connections_overlay
    counts=Counter()
    counts["connections_overlay"] = repair_connections_overlay(site_root)
    # The opt-in records use the project root's maintained www. Never route
    # an alternate export tree into its sibling production directory.
    if site_root.name == 'www':
        counts.update({'canonical_' + key: value for key, value in publish_reviewed(site_root.parent).items()})
    counts.update(publish_collections(site_root))
    from tools.build_source_collections import repair as repair_source_collections, ready as source_collections_ready
    if source_collections_ready(site_root):
        counts.update(repair_source_collections(site_root))
    from tools.build_source_copy_queue import build as build_source_copy_queue
    if (site_root / "sources/index.html").is_file():
        counts.update(build_source_copy_queue(site_root))
    from tools.build_record_details import publish as publish_records, repair_legacy_lookups
    if (site_root / 'data/records-index.json').is_file():
        counts.update(publish_records(site_root))
    counts.update(repair_legacy_lookups(site_root))
    # The download manifest fingerprints the exact public dossier and export bytes.
    from tools.public_archive_links import repair_public_archive_links
    counts['archive_links_sanitized'] = len(repair_public_archive_links(site_root))
    if site_root.name == 'www':
        from tools.publish_research_access import WEB as access_root, repair as publish_research_access
        if Path(site_root).resolve() == access_root.resolve():
            counts.update(publish_research_access())
    health_path=site_root/'health.json'
    generated=date.fromisoformat(json.loads(health_path.read_text())['generated']) if health_path.exists() else None
    built=datetime.now().replace(second=0,microsecond=0)  # one stamp for every page in this build
    atlas_path=site_root/'assets/research/atlas-model.json'
    atlas_stamp=json.loads(atlas_path.read_text()).get('meta', {}).get('catalogueGenerated') if atlas_path.exists() else None
    atlas_generated=date.fromisoformat(atlas_stamp[:10]) if atlas_stamp else None
    manifest_path=site_root/'data/manifest.json'
    manifest=json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    counts.update(build_search(site_root))
    build_atlas(site_root)
    write_catalogue_css(site_root/'people/catalogue.css')
    (site_root/'assets/repair/person-hierarchy.css').write_text(person_css)
    (site_root/'assets/unified/performance.css').write_text((ROOT/'tools/site_sources/performance/site.css').read_text())
    for relative in PAGES:
        path=site_root/relative
        if not path.exists():continue
        before=path.read_text();after=apply_layout(before)
        if after!=before:path.write_text(after)
    counts.update(install_reader_scripts(site_root))
    if Path(site_root).resolve() == (ROOT / 'www').resolve():
        from tools.repair_atlas_destinations import repair as repair_atlas_destinations
        counts['atlas_destinations_repaired'] = len(repair_atlas_destinations())
    write_data_versions(site_root)
    counts.update(optimize_dossiers(site_root))
    for path in site_root.rglob('*.html'):
        before=path.read_text()
        if not re.search(r'<head(?:\s|>)',before,re.I):continue
        after=before
        # Supplied reference editions have exact publication approval; their
        # original presentation is preserved apart from existing cache versions.
        reference = path.relative_to(site_root).parts[0]=='reference'
        if generated and not reference:
            relative = path.relative_to(site_root)
            tree_section = relative.parts[0] in {'onetree', 'branches', 'ydna'}
            after=snapshot(after,generated,built,atlas_generated=atlas_generated if tree_section else None)
            if relative.as_posix()=='about/index.html':
                after=about_dates(after,generated,manifest)
        tree = 'g-kind-tree' in after
        if reference or not tree:
            after=re.sub(r'<link\b[^>]*href="/assets/unified/performance\.css[^>]*>', '', after)
        if reference:
            after=re.sub(r'<script\b[^>]*src="/assets/unified/site-metrics\.js[^>]*>\s*</script>', '', after)
        if not reference and tree and '/assets/unified/performance.css' not in after:
            after=after.replace('</head>','<link rel="stylesheet" href="/assets/unified/performance.css?v=1"></head>',1)
        if 'src="/assets/research/core.js' in after and 'src="/assets/unified/data-versions.js' not in after:
            after=re.sub(r'(<script\b[^>]*src="/assets/research/core\.js[^>]*>)',r'<script src="/assets/unified/data-versions.js?v=1"></script>\1',after,count=1)
        if not reference and 'src="/assets/v3/ui.js' in after and 'src="/assets/unified/site-metrics.js' not in after:
            after=after.replace('</body>','<script src="/assets/unified/site-metrics.js?v=1" defer></script></body>',1)
        after,duplicates=deduplicate_assets(after,base_url='https://glasgow.phenotype.dev/'+path.relative_to(site_root).as_posix())
        after=with_analytics(after)
        counts['duplicate_asset_tags_removed']+=len(duplicates)
        if after!=before:path.write_text(after);counts['asset_pages']+=1
    # Pages written late in a release also get the one site name, breadcrumb and footer.
    if Path(site_root).resolve()==(ROOT/'www').resolve():
        from tools.repair_primary_navigation import repair_site_identity
        counts.update({'identity_'+str(k):v for k,v in repair_site_identity().items()})
    # The Atlas and the HTML normalizers above can change the tree counts or
    # reserialize its navigation. Site checks compare the final visible row.
    from tools.profile_tree_links import apply as refresh_tree_links
    counts['final_profile_tree_links'] = refresh_tree_links(site_root)['changed']
    # Dependencies are stamped before their consumers, iterating to a fixed point.
    for _ in range(6):
        _,stale=stamp(site_root,write=True)
        if not stale:break
    if stamp(site_root,write=False)[1]:raise ValueError('Asset versions did not settle')
    write_cache_rules(site_root)
    from tools.site_sitemap import build_sitemap
    counts.update(build_sitemap(site_root, refresh_metadata=True))
    return dict(counts)


def write_cache_rules(site_root):
    (site_root/'.htaccess').write_text((ROOT/'tools/site_sources/performance/htaccess.txt').read_text()+'''# Managed public static release caching. Versioned resources are immutable.
<IfModule mod_headers.c>
  Header set Cache-Control "public, max-age=0, must-revalidate"
  <If "%{QUERY_STRING} =~ /(?:^|&)v=[a-f0-9]{10}(?:&|$)/">
    Header set Cache-Control "public, max-age=31536000, immutable"
  </If>
  <FilesMatch "[a-f0-9]{16}\\.(json|html)$">
    Header set Cache-Control "public, max-age=31536000, immutable"
  </FilesMatch>
</IfModule>
''')
    # Static-host path globs cannot distinguish hashed and mutable fragments.
    (site_root / '_headers').write_text((ROOT / 'tools/site_sources/performance/headers.txt').read_text())


if __name__=='__main__':print(finalize())
