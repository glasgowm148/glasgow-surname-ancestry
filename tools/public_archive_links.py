"""Keep stable Scotland's People archive references in public site outputs."""

import re
from html import unescape
from pathlib import Path

from tools.project_paths import atomic_write_text

SESSION_URL = re.compile(
    r'(https://(?:www\.)?scotlandspeople\.gov\.uk/[^\s<>"\x27)\]?]+)'
    r'\?search_token=[^\s<>"\x27)\]\\]+', re.I)
IMAGE = re.compile(r'(?:^|&)image_number=([0-9]+)(?:&|$)')
TEXT_EXTENSIONS = {'.html', '.json', '.js', '.txt', '.xml', '.csv'}


def stable_archive_links(text: str) -> str:
    def stable(match: re.Match) -> str:
        query = unescape(match[0]).split('?', 1)[1]
        image = IMAGE.search(query)
        return match[1] + ('?image_number=' + image[1] if image else '')

    return SESSION_URL.sub(stable, text)


def repair_public_archive_links(root: Path) -> list[str]:
    changed = []
    for path in root.rglob('*'):
        if path.suffix not in TEXT_EXTENSIONS or path.is_symlink() or not path.is_file():
            continue
        relative = path.relative_to(root)
        if relative.parts[0] == 'reference':
            continue  # Published reference editions require exact-byte approval.
        raw = path.read_bytes()
        if b'?search_token=' not in raw:
            continue
        text = raw.decode('utf-8')
        repaired = stable_archive_links(text)
        if repaired != text:
            atomic_write_text(path, repaired)
            changed.append(relative.as_posix())
    return sorted(changed)
