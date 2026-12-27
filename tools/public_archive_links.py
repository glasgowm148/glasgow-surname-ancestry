"""Keep stable archive references and omit notebook copies in public outputs."""

import json
import re
from html import unescape
from pathlib import Path

from tools.project_paths import atomic_write_text

SESSION_URL = re.compile(
    r'(https://(?:www\.)?scotlandspeople\.gov\.uk/[^\s<>"\x27)\]?]+)'
    r'\?search_token=[^\s<>"\x27)\]\\]+', re.I)
IMAGE = re.compile(r'(?:^|&)image_number=([0-9]+)(?:&|$)')
TEXT_EXTENSIONS = {'.html', '.json', '.js', '.txt', '.xml', '.csv'}
NOTEBOOK_PATH = re.compile(r'checkvist\.com/(?:p|checklists)/', re.I)
_COPY = r'https?://(?:www\.)?checkvist\.com/(?:p|checklists)/[^\s"<>\x27)\]\\]+'
_COPY_SENTENCE = re.compile(r' See the (?:\[' + _COPY + r' preserved copy\]|preserved copy \(' + _COPY + r'\))\.', re.I)
_READING = re.compile(r'(reported reading of the register) \(' + _COPY + r'\)', re.I)
_URLS = re.compile(r'("(?:external_)?urls"\s*:\s*)(\[\s*"[^"\\]*"(?:\s*,\s*"[^"\\]*")*\s*\])')


def stable_archive_links(text: str) -> str:
    def stable(match: re.Match) -> str:
        query = unescape(match[0]).split('?', 1)[1]
        image = IMAGE.search(query)
        return match[1] + ('?image_number=' + image[1] if image else '')

    return SESSION_URL.sub(stable, text)


def public_citations(text: str) -> str:
    """Retain the original source and qualification when omitting a notebook copy."""
    def public_urls(match: re.Match) -> str:
        if not NOTEBOOK_PATH.search(match[2]):
            return match[0]
        urls = [url for url in json.loads(match[2]) if not NOTEBOOK_PATH.search(url)]
        return match[1] + json.dumps(urls, ensure_ascii=False, separators=(',', ':'))

    text = _COPY_SENTENCE.sub('', text)
    text = _READING.sub(r'\1', text)
    return _URLS.sub(public_urls, text)


def repair_public_archive_links(root: Path) -> list[str]:
    changed = []
    for path in root.rglob('*'):
        if path.suffix not in TEXT_EXTENSIONS or path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(root)
        if relative.parts[0] == 'reference':
            continue  # Published reference editions require exact-byte approval.
        raw = path.read_bytes()
        notebook = re.search(rb'checkvist\.com/', raw, re.I)
        if not notebook and b'?search_token=' not in raw:
            continue
        text = raw.decode('utf-8')
        repaired = stable_archive_links(text) if b'?search_token=' in raw else text
        if notebook:
            repaired = public_citations(repaired)
        if repaired != text:
            atomic_write_text(path, repaired)
            changed.append(relative.as_posix())
    return sorted(changed)
