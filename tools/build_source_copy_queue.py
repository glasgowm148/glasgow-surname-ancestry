"""Build the Records page for outstanding historical source copies."""
from collections import defaultdict
from html import escape
import json
from pathlib import Path
import re

from tools.publish_clean_urls import _with_base
from tools.repair_primary_navigation import CRUMBS, NAV, render_breadcrumbs, render_primary_navigation
from tools.site_analytics import with_analytics
from tools.site_identity import SITE_URL, page_title

ROOT = Path(__file__).resolve().parents[1]
ROUTE = "/records/source-copies/"
TITLE = "Source copies to obtain"
DESCRIPTION = "Archive references and access routes for historical documents the project still needs to obtain."
WILLS = "https://www.scotlandspeople.gov.uk/search-records/legal-records/wills"
METHODS = {
    "archive": "Archive enquiries and reading rooms",
    "indexed": "Indexed records and image downloads",
}


def read_queue(root=ROOT):
    source = root / "research/source-library/source-copy-queue.json"
    queue = json.loads(source.read_text(encoding="utf-8"))
    items = {}
    for item in queue["items"]:
        key = item["id"]
        if key in items:
            raise ValueError(f"Duplicate source copy request: {key}")
        if item["status"] not in {"open", "requested", "obtained"} or item["method"] not in METHODS:
            raise ValueError(f"Unrecognised source copy status or route: {key}")
        items[key] = item

    transcriptions = root / "research/transcriptions"
    held = set()
    for path in (transcriptions / "index.json").parent.glob("originals-*/*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("source_files"):
            held.add(record["id"])
    for record in json.loads((transcriptions / "index.json").read_text(encoding="utf-8"))["attempts"]:
        key = record["id"]
        index = record.get("index_confirmation") or {}
        if key in items or key in held or record.get("source_files") or record.get("status") or not index:
            continue
        items[key] = {
            "id": key,
            "title": record["title"],
            "reference": f'{index["reference"]}, confirmed {index["date"]}',
            "archive": index["court"],
            "status": "open",
            "method": "indexed",
            "record_url": WILLS,
            "access_url": WILLS,
            "how": f'Search by indexed name {index["indexed_name"]} and confirmation date. Obtain the complete entry and any additional inventory.',
        }
    return queue["reviewed_on"], [row for row in items.values() if row["status"] != "obtained"]


def link(url, label):
    return f'<a href="{escape(url, quote=True)}">{escape(label)}</a>'


def render(rows, reviewed):
    groups = defaultdict(list)
    for row in rows:
        groups[row["method"]].append(row)
    header = (
        '<main class="r-main" id="main"><header class="r-page-head">'
        '<p><a href="/records/">Records</a></p>'
        f'<h1>{TITLE}</h1><p>{len(rows)} outstanding records · reviewed {escape(reviewed)}</p>'
        '<p>Use the archive reference to request a scan, PDF or reading-room copy. Entries include originals still needed when an index or transcription is already held.</p></header>'
    )
    sections = []
    for method, heading in METHODS.items():
        if not groups[method]:
            continue
        cards = []
        for row in groups[method]:
            label = "Open catalogue entry" if row["record_url"] != row["access_url"] else "Find or order the image"
            links = [link(row["record_url"], label)]
            if row["record_url"] != row["access_url"]:
                links.append(link(row["access_url"], "Copy and access options"))
            if row.get("subject_url"):
                links.append(link(row["subject_url"], "Related research"))
            status = '<p><strong>Copy requested</strong></p>' if row["status"] == "requested" else ''
            cards.append(
                f'<li id="{escape(row["id"], quote=True)}"><h3>{escape(row["title"])}</h3>'
                f'<p><strong>{escape(row["reference"])}</strong><br>{escape(row["archive"])}</p>'
                f'{status}<p>{escape(row["how"])}</p><p>{" · ".join(links)}</p></li>'
            )
        sections.append(f'<section aria-labelledby="{method}"><h2 id="{method}">{heading}</h2><ul>{"".join(cards)}</ul></section>')
    return header + (''.join(sections) or '<p>The queue is empty.</p>') + '</main>'


def build(site_root=ROOT / "www", root=ROOT):
    reviewed, rows = read_queue(root)
    relative = Path(ROUTE.lstrip("/")) / "index.html"
    shell = (site_root / "sources/index.html").read_text(encoding="utf-8")
    page, replaced = re.subn(r"<main\b[^>]*>[\s\S]*?</main>", lambda _: render(rows, reviewed), shell, count=1)
    if not replaced:
        raise ValueError("Records shell has no main element")
    page = re.sub(r"<title>.*?</title>", lambda _: f"<title>{escape(page_title(TITLE))}</title>", page, count=1)
    canonical = f'<link rel="canonical" href="{SITE_URL}{ROUTE}">'
    description = f'<meta name="description" content="{escape(DESCRIPTION, quote=True)}">'
    for pattern, tag in (
        (r'<link\b(?=[^>]*\brel=["\']canonical["\'])[^>]*>', canonical),
        (r'<meta\b(?=[^>]*\bname=["\']description["\'])[^>]*>', description),
    ):
        page, replaced = re.subn(pattern, lambda _: tag, page, count=1, flags=re.I)
        if not replaced:
            page = page.replace("</head>", f"{tag}</head>", 1)
    page = re.sub(r'data-g-path="[^"]+"', f'data-g-path="/{relative.as_posix()}"', page, count=1)
    page = CRUMBS.sub(lambda _: render_breadcrumbs(relative, escape(TITLE)), page, count=1)
    page = re.sub(r'<script\b[^>]*\bsrc="[^"]*/(?:sources|collections)\.js(?:\?[^"]*)?"[^>]*>\s*</script>', '', page, flags=re.I)
    page = re.sub(r'<link\b[^>]*\bhref="/assets/(?:v3/source-library|sources/collections)\.css[^"]*"[^>]*>', '', page, flags=re.I)
    page = NAV.sub(lambda _: render_primary_navigation(relative), page, count=1)
    page = with_analytics(_with_base(page, ROUTE.rstrip("/")))
    path = site_root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_text(encoding="utf-8") != page:
        path.write_text(page, encoding="utf-8")
    return {"outstanding_source_copies": len(rows)}


if __name__ == "__main__":
    print(build())
