"""Fail a release containing withheld identities, raw captures or tracking."""
from pathlib import Path
from html import unescape
import json
import re

try:
    from record_exports import record_rows
    from public_privacy import from_sources, profile_tokens, public_capture
    from public_archive_links import NOTEBOOK_PATH
    from site_analytics import HEAD, analytics_current
    from repair_public_dna import WITHHELD_ASSETS, ATLAS_MODELS, DNA_INDEX
    from public_manuscript_previews import audit_approved_previews
    from public_ydna_research import audit_approved_research, approved_document
except ModuleNotFoundError:
    from tools.record_exports import record_rows
    from tools.public_privacy import from_sources, profile_tokens, public_capture
    from tools.public_archive_links import NOTEBOOK_PATH
    from tools.site_analytics import HEAD, analytics_current
    from tools.repair_public_dna import WITHHELD_ASSETS, ATLAS_MODELS, DNA_INDEX
    from tools.public_manuscript_previews import audit_approved_previews
    from tools.public_ydna_research import audit_approved_research, approved_document

ROOT = Path(__file__).resolve().parents[1]


def capture_issues(value):
    issues = set()
    if isinstance(value, dict):
        if "profile_id" in value:
            if any(key in value for key in ("biography_text", "biography_wikitext", "record_passages")):
                issues.add("Raw capture")
            if not public_capture(value):
                issues.add("Restricted capture")
        for child in value.values():
            issues.update(capture_issues(child))
    elif isinstance(value, list):
        for child in value:
            issues.update(capture_issues(child))
    return issues


def embedded_json(text):
    """Inspect JSON objects in cached HTML/data scripts without executing code."""
    decoder, end = json.JSONDecoder(), 0
    for match in re.finditer(r"[\[{]", text):
        if match.start() < end:
            continue
        try:
            value, end = decoder.raw_decode(text, match.start())
        except json.JSONDecodeError:
            continue
        yield value


def file_capture_issues(path, relative, text):
    """Scan the large public arrays one entry at a time, including envelope metadata."""
    issues = set()
    if NOTEBOOK_PATH.search(text):
        issues.add('private notebook link')
    if relative.as_posix() in {
        'data/records-index.json', 'data/catalogue-search-index.json',
        'assets/research/record-index.json', 'assets/research/canonical-records.json',
        'assets/sources/collection-index.json',
    } and text.lstrip().startswith('['):
        for value in record_rows(path):
            issues.update(capture_issues(value))
    elif relative.as_posix() == 'data/people.json' and '"people":[' in text[:4096]:
        metadata = {}
        for person in record_rows(path, people_metadata=metadata):
            issues.update(capture_issues(person))
        issues.update(capture_issues(metadata))
    elif path.suffix == '.json':
        issues.update(capture_issues(json.loads(text)))
    else:
        decoded = unescape(text) if path.suffix == ".html" and "profile_id" in text else text
        if '"profile_id"' in decoded:
            for value in embedded_json(decoded):
                issues.update(capture_issues(value))
    return issues


def audit(web=ROOT / "www", policy=None):
    policy = policy or from_sources()
    failures = []
    for relative in WITHHELD_ASSETS:
        if (web / relative).exists():
            path = web / relative
            if not approved_document(str(relative), path.read_text()):
                failures.append(f"Withheld asset remains: {relative}")
    failures.extend(audit_approved_previews(web))
    failures.extend(audit_approved_research(web))
    for relative in ATLAS_MODELS:
        path = web / relative
        if path.exists() and json.loads(path.read_text()).get("dna") and not approved_document(relative, path.read_text()):
            failures.append(f"Individual DNA annotations remain: {relative}")
    dna_index = web / DNA_INDEX
    if dna_index.exists() and json.loads(dna_index.read_text()) != [] and not approved_document(DNA_INDEX, dna_index.read_text()):
        failures.append(f"Individual DNA index remains: {DNA_INDEX}")
    for path in web.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(web)
        if not policy.blocked.isdisjoint(profile_tokens(relative.as_posix())):
            failures.append(f"Withheld identifier remains in path: {relative}")
        if path.suffix.lower() not in {".html", ".json", ".js", ".csv", ".txt", ".md"}:
            continue
        text = path.read_text(encoding="utf-8")
        identifier = policy.contains_private_id(text)
        panel = path.suffix == ".html" and bool(re.search(r'<article\b[^>]*\brepair-tester-row\b', text))
        if identifier or panel:
            # Only tester identifiers and panels can have exceptions. Checking
            # a fragment's approval may require rereading its entire dossier.
            approved = approved_document(relative.as_posix(), text)
            if identifier and (not approved or policy.contains_private_id(text, include_testers=False)):
                failures.append(f"Withheld identifier remains: {relative}")
            if panel and not approved:
                failures.append(f"Individual DNA panel remains: {relative}")
        if path.suffix == ".html" and HEAD.search(text) and not analytics_current(text):
            failures.append(f"Missing or duplicate analytics tag: {relative}")
        issues = file_capture_issues(path, relative, text)
        del text
        failures.extend(f"{issue} remains: {path.relative_to(web)}" for issue in sorted(issues))
    return failures


if __name__ == "__main__":
    failures = audit()
    print(f"Publication boundary: {len(failures)} failures")
    for failure in failures:
        print(failure)
    raise SystemExit(bool(failures))
