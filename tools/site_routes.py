"""Store direct profile routes once while preserving the public lookup and icons."""
import json
from pathlib import Path

PREFIX = 'window.GlasgowRoutes='
START = PREFIX + 'Object.assign(Object.create(null),'
MIDDLE = ');\nfor(const slug of '
END = ')window.GlasgowRoutes[slug]=slug'


def read_routes(script: str) -> tuple[dict[str, str], str]:
    """Read both the legacy literal and packed lookup. Never evaluate the script."""
    if not script.startswith(PREFIX):
        raise ValueError('Unsupported unified route schema')
    decoder = json.JSONDecoder()
    if not script.startswith(START):
        routes, offset = decoder.raw_decode(script, len(PREFIX))
    else:
        routes, offset = decoder.raw_decode(script, len(START))
        if not isinstance(routes, dict):
            raise ValueError('Invalid route aliases')
        if not script.startswith(MIDDLE, offset):
            raise ValueError('Missing direct profile routes')
        direct, offset = decoder.raw_decode(script, offset + len(MIDDLE))
        if not isinstance(direct, list) or not script.startswith(END, offset):
            raise ValueError('Malformed direct profile routes')
        offset += len(END)
        for slug in direct:
            if not isinstance(slug, str) or slug in routes:
                raise ValueError('Invalid or conflicting direct profile route')
            routes[slug] = slug
    if not isinstance(routes, dict) or any(not isinstance(v, str) for v in routes.values()):
        raise ValueError('Invalid profile lookup')
    return routes, script[offset:]


def render_routes(routes: dict[str, str], suffix: str) -> str:
    def compact(value):
        return json.dumps(value, ensure_ascii=False, separators=(',', ':'))

    direct = [key for key, value in routes.items() if key == value]
    aliases = {key: value for key, value in routes.items() if key != value}
    if '__proto__' in aliases:
        raise ValueError('Invalid route alias')
    return START + compact(aliases) + MIDDLE + compact(direct) + END + suffix


def compact_routes(web: Path) -> bool:
    path = web / 'assets/unified/routes.js'
    if not path.is_file():
        return False
    before = path.read_text()
    after = render_routes(*read_routes(before))
    if before == after:
        return False
    path.write_text(after)
    return True
