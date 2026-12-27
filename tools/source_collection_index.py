"""Build a bounded, public source collection index without writing files."""

from __future__ import annotations

import json
from hashlib import sha256
import re
from pathlib import Path
from urllib.parse import urlparse

try:
    from tools.catalogue_location_regions import vital_region
except ModuleNotFoundError:
    from catalogue_location_regions import vital_region

_YEAR = re.compile(r"(?<!\d)(1[0-9]{3}|20[0-9]{2})(?!\d|['’]?s\b)")
_URL = re.compile(r"^https?://", re.I)
_SIGNED = re.compile(r"(?:token|signature|sig|expires|secur|download|auth|credential|jwt)=", re.I)

_CATEGORIES = {
    "newspapers": r"\bnewspaper\b|\bgazette\b|\bsentinel\b|\bherald\b|\bchronicle\b|\badvertiser\b|\bjournal\b|\btimes\b",
    "census": r"\bcensus\b|enumeration",
    "births": r"birth|baptis|christen",
    "marriages": r"marriage|married|banns|wedding",
    "deaths": r"death|burial|obituar|grave|cemeter|memorial|monumental\s+inscription",
    "wills-probate": r"\bwill\b|testament|probate|dative",
    "land-tax": r"\bland\b|\bdeed\b|\bestate\b|\bvaluation\b|\btax\b|rent roll",
    "church": r"parish|church|register",
    "military": r"military|army|navy|regiment|service record|war",
    "directories": r"directory|directories",
    "education": r"school|college|university|student",
    "histories": r"\bhistory\b|\bhistorical\b|\bbiograph(?:y|ies)\b",
    "pedigrees": r"wikitree|profile export|family tree|\bgenealog(?:y|ical)\b|\bpedigree\b",
}
_COUNTRIES = {
    "Scotland": r"\bscotland\b|\bscottish\b|\blanarkshire\b|\bedinburgh\b|\bayrshire\b|\bwest lothian\b|\bmidlothian\b|\bscotland['’]?s people\b|\bnrs\b",
    "Ireland": r"\bireland\b|\birish\b|\bantrim\b|\btyrone\b|\blondonderry\b|\bderry\b|\bcork\b|\bdublin\b",
    "England": r"\bengland\b|\benglish\b|\blondon\b|\byorkshire\b|\blancashire\b",
    "United States": r"\bunited states\b|\bu\.s\.?a?\.?\b|\bpennsylvania\b|\bohio\b|\bvirginia\b|\balabama\b|\btennessee\b|\btexas\b|\bnorth carolina\b|\bnew york\b",
    "Canada": r"\bcanada\b|\bontario\b|\bnova scotia\b|\bnew brunswick\b",
    "New Zealand": r"\bnew zealand\b",
    "Australia": r"\baustralia\b|\bnew south wales\b",
}


def _text(doc: dict) -> str:
    bits = [str(doc.get("title") or ""), str(doc.get("url") or "")]
    for key in ("citations", "records", "events"):
        rows = doc.get(key) or []
        if not isinstance(rows, list):
            continue
        for row in rows:
            bits.append(" ".join(str(row.get(k) or "") for k in ("type", "source", "reference", "title", "label", "association", "place", "date")))
    return " ".join(bits)


def _classification_text(doc: dict) -> str:
    """Text naming the source, excluding facts merely recorded in events."""
    bits = [str(doc.get("title") or ""), str(doc.get("url") or "")]
    for key in ("citations", "records"):
        rows = doc.get(key) or []
        if not isinstance(rows, list):
            continue
        for row in rows:
            bits.append(" ".join(str(row.get(k) or "") for k in ("source", "reference", "title", "label")))
    return " ".join(bits)


def _has_text(value: object) -> bool:
    """A transcription is present only when it holds text; "[]" is the empty placeholder."""
    if isinstance(value, str):
        value = value.strip()
        if value.startswith('['):
            try:
                value = json.loads(value)
            except ValueError:
                return bool(value)
        else:
            return bool(value)
    if isinstance(value, list):
        return any(_has_text(v) if not isinstance(v, dict) else any(_has_text(x) for x in v.values() if isinstance(x, str)) for v in value)
    return bool(value)


def _safe_url(value: object) -> str | None:
    url = str(value or "")
    parsed = urlparse(url)
    if not _URL.match(url) or parsed.username or parsed.password or _SIGNED.search(parsed.query):
        return None
    return url


_DATE_TYPES = {
    "census": r"census|enumeration",
    "births": r"birth|baptis|christen",
    "marriages": r"marriage|married|banns|wedding",
    "deaths": r"death|burial|obituar|grave|cemeter|memorial|monumental\s+inscription",
    "wills-probate": r"will|testament|probate|dative",
}


def _census_metadata(doc: dict) -> tuple[list[int], list[str]]:
    """Use enumeration titles/URLs, never access dates, roll numbers or birthplaces."""
    title = re.sub(r"\b[A-Za-z][A-Za-z'-]*-\d+\b", "", str(doc.get("title") or ""))
    title = re.sub(r"\b(?:accessed|reviewed|retrieved)\b\s*:?\s*(?:\d{4}-\d{2}-\d{2}|\d{1,2}\s+[a-z]+\s+\d{4}|[a-z]+\s+\d{1,2},?\s+\d{4}|\d{4})", "", title, flags=re.I)
    years = set()
    for pattern in (
        r"(?<!\d)(1\d{3}|20\d{2})\s+(?:[A-Za-z’'-]+\s+){0,6}(?:census|enumeration)\b",
        r"\b(?:census|enumeration)(?:\s+of)?(?:\s+(?:Ireland|Scotland|England|Wales|United|States|Federal|Canada|Australia|New|Zealand|Irish|Scottish|and))*[, :“\"]+(1\d{3}|20\d{2})(?!\d)",
        r"\bYear:\s*(1\d{3}|20\d{2});\s*Census Place\b",
        r"\bRecensement\s+du\s+Canada\s+de\s+(1\d{3}|20\d{2})(?!\d)",
    ):
        years.update(int(y) for y in re.findall(pattern, title, re.I))
    url = str(doc.get("url") or "")
    if re.search(r"census|nationalarchives\.ie|downtheroad\.dev", url, re.I):
        years.update(int(y) for y in re.findall(r"(?:/pages/|[?&#](?:census_year|year)=)(1\d{3}|20\d{2})(?!\d)", url, re.I))
    names = {
        "Ireland": r"Ireland|Irish", "Scotland": r"Scotland|Scottish",
        "England": r"England(?: and Wales)?|English|England & Wales",
        "United States": r"United States(?: Federal)?|U\.?S\.?A?\.?",
        "Canada": r"Canada|Canadian", "Australia": r"Australia|Australian",
        "New Zealand": r"New Zealand",
    }
    countries = []
    for country, pattern in names.items():
        if re.search(rf"\b(?:{pattern})(?:[\s,]+[A-Za-z’'-]+){{0,3}}[\s,]+census\b|\bcensus(?:\s+of)?[\s,:“\"]+(?:{pattern})\b", title, re.I):
            countries.append(country)
    if not countries and re.search(r"(?:census\.)?nationalarchives\.ie", url):
        countries = ["Ireland"]
    return sorted(years), countries


# Numbers in citation titles that are not years: profile and record IDs,
# URLs, archive references (OP/A/1018, T71/1266), GEDCOM objects (@M1059@),
# Ancestry APIDs, source numbers (S142) and labelled page, roll or box numbers.
_NOT_YEAR = [
    r"\b(?:ADM|RG|HO|WO|PROB|IR|PIN|BT|MH|ASSI)\s+\d+(?:/[A-Za-z0-9]+)+\b",
    r"https?://\S+|\bwww\.\S+",
    r"\S+\.(?:json|html?|php|dll|pdf|jpe?g|ged)\b",
    r"\b[A-Za-z][A-Za-z'-]*-\d+\b",
    r"@[A-Za-z]*\d+@",
    r"\bAPID:?\s*[\d,:]+",
    r"(?<![\d/])\d{1,3}(?:,\d{3})+(?![\d/])",
    r"\b(?:[A-Z]{1,4}\d*/)+[A-Z]?\d{1,4}\b(?!/)",
    r"\b(?:accessed|reviewed|retrieved|downloaded|viewed)\b\s*:?\s*(?:\d{4}-\d{2}-\d{2}|\d{1,2}\s+[a-z]+\s+\d{4}|[a-z]+\s+\d{1,2},?\s+\d{4}|\d{4})",
    r"\b(?:DOB|born|b\.?)\s*:?\s*(?:\d{1,2}\s+[a-z]+\.?\s+\d{4}|[a-z]+\.?\s+\d{1,2},?\s+\d{4}|\d{4})",
    r"\b(?:roll|draft board|board|page|pages|p|pp|no|nos|number|object|entry|item|folio|fol|film|microfilm|piece|box|vol|volume|lot|id|grave|plot|section|book|image|frame|line|reel|protocol)\.?\s*(?:no\.?\s*)?[:#]?\s*\d+[a-z]?\b(?!/)",
    r"\b[A-Z]{1,4}\d{3,}[A-Z]?\b",
]


def _title_year_text(title: str) -> str:
    """Citation title with numbers that are not record years removed.

    Registration numbers such as 1975/36269 stay: their year is real, and a
    second year in the same title still leaves the item unresolved.
    """
    # File and path names can carry the record year itself (births_1867,
    # 1927_00009043, cavers_1694_transcription); keep those, not archive
    # codes such as AB1612-Af1. Strip URLs before filename fragments so a
    # parenthesized index.php URL cannot leave a trailing numeric page ID.
    kept = re.findall(r"(?<![A-Za-z\d])(1[5-9]\d{2}|20[0-2]\d)(?=[_-][A-Za-z0-9])|(?<=[A-Za-z]_)(1[5-9]\d{2}|20[0-2]\d)(?!\d)", title)
    for pattern in _NOT_YEAR:
        title = re.sub(pattern, " ", title, flags=re.I)
    return title + " " + " ".join(a or b for a, b in kept)


def _years(doc: dict, text: str, categories: list[str]) -> tuple[int | None, str]:
    if re.search(r"\bwikitree\b|profile export|tree-only|family tree", _classification_text(doc), re.I):
        return None, "unknown"
    # A reviewed canonical record with no event year must not inherit a year
    # from a collection title, register span, or citation review date.
    if str(doc.get('date_basis') or '').startswith('reviewed '):
        recorded = _recorded_years(doc)
        if recorded:
            return (recorded[0], 'record year') if len(recorded) == 1 else (None, 'multiple record years')
        return None, 'reviewed undated'
    if "census" in categories:
        census_years, _ = _census_metadata(doc)
        if census_years:
            return (census_years[0], "source title") if len(census_years) == 1 else (None, "multiple census years")
    # Reviewed record rows carry the event year explicitly. Collection spans
    # in a provider title describe coverage, not this record's event date.
    if "census" not in categories:
        recorded = _recorded_years(doc)
        if recorded:
            return (recorded[0], "record year") if len(recorded) == 1 else (None, "multiple record years")
    # ADM references contain piece numbers, not medieval dates. These
    # individual Navy register citations hold a birth date, not a service year.
    if re.search(r"\bADM\s+188/", str(doc.get("title") or ""), re.I):
        birth_years = set()
        for citation in doc.get("citations") or []:
            assertion = str(citation.get("assertion") or "")
            match = re.search(r"\bborn\s+\d{1,2}\s+[A-Za-z]+\s+(\d{4})\b", assertion, re.I)
            if match and str(citation.get("date")) == match[1]:
                birth_years.add(int(match[1]))
        if len(birth_years) == 1:
            return birth_years.pop(), "recorded birth year"
    title = re.sub(r"\b[A-Za-z][A-Za-z'-]*-\d+\b", "", str(doc.get("title") or ""))
    title_years = [] if "census" in categories else [int(x) for x in _YEAR.findall(title)]
    # A lone title number that is really an ID, page, reference or URL part
    # (OP/A/1018, @M1059@, collection/1030) is not a record year. This only
    # withdraws such a year; it never resolves a title that has several.
    if len(set(title_years)) == 1 and title_years[0] not in {int(x) for x in _YEAR.findall(_title_year_text(title))}:
        return None, "unknown"
    if len(set(title_years)) == 1:
        return title_years[0], "source title"
    if title_years:
        return None, "unknown"
    dated = []
    patterns = [re.compile(_DATE_TYPES[category], re.I) for category in categories if category in _DATE_TYPES]
    if not patterns:
        return None, "unknown"
    for key in ("records", "citations", "events"):
        rows = doc.get(key) or []
        if not isinstance(rows, list):
            continue
        for row in rows:
            row_text = " ".join(str(row.get(k) or "") for k in ("type", "source", "reference", "title", "label", "association"))
            if any(pattern.search(row_text) for pattern in patterns):
                dated.extend(int(x) for x in _YEAR.findall(str(row.get("date") or "")))
    if len(set(dated)) == 1:
        return dated[0], "record dates"
    return None, "unknown"


def _recorded_years(doc: dict) -> list[int]:
    return sorted({row['year'] for row in doc.get('records', [])
                   if isinstance(row, dict) and isinstance(row.get('year'), int)
                   and not isinstance(row['year'], bool) and 1 <= row['year'] <= 2100})


def _classify(doc: dict) -> list[str]:
    text = _classification_text(doc).lower()
    profile = bool(re.search(r"\bwikitree\b|profile export|tree-only|family tree", text))
    found = [name for name, pattern in _CATEGORIES.items() if re.search(pattern, text, re.I)]
    # Biography mentions of BMD facts must not turn a profile wrapper into a BMD source.
    if profile:
        found = [x for x in found if x == "pedigrees"]
        if "pedigrees" not in found:
            found.append("pedigrees")
    return found or ["other"]


def _values(doc: dict, field: str) -> list[str]:
    out = []
    for key in ("citations", "records", "events"):
        rows = doc.get(key) or []
        if not isinstance(rows, list):
            continue
        for row in rows:
            value = row.get(field)
            if value and str(value) not in out:
                out.append(str(value))
    return out


def build_index(web: Path, *, source_ids: set[str] | None = None) -> list[dict]:
    """Return normalized public sources, optionally restricted to selected IDs.

    A selected result is partial: callers must merge it into the full index.
    Unselected source details are not read.
    """
    root = Path(web)
    override_path = Path(__file__).resolve().parents[1] / 'research/source-library/census-reference-overrides.json'
    overrides = {r['id']: r for r in json.loads(override_path.read_text())['sources']} if override_path.exists() else {}
    rows = json.loads((root / "assets/v3/source-index.json").read_text(encoding="utf-8"))
    result = []
    for row in rows:
        if source_ids is not None and row["id"] not in source_ids:
            continue
        detail = root / "assets/v3/sources" / (row["id"] + ".json")
        doc = json.loads(detail.read_text(encoding="utf-8")) if detail.exists() else dict(row)
        text = _text(doc)
        original_url = _safe_url(doc.get("url"))
        categories = _classify(doc)
        profile = "pedigrees" in categories and len(categories) == 1
        places = _values(doc, "place")[:8]
        jurisdiction_text = " ".join([str(doc.get("title") or ""), *places, *_values(doc, "source"), *_values(doc, "reference"), str(doc.get("url") or "")])
        countries = [name for name, pattern in _COUNTRIES.items() if re.search(pattern, jurisdiction_text, re.I)]
        # A locality can share a name with a country, county or city abroad.
        # Use the actual places when every one has a clear jurisdiction.
        jurisdictions = [vital_region(place) for place in places]
        if jurisdictions and all(region in _COUNTRIES for region in jurisdictions):
            countries = sorted(set(jurisdictions))
        elif any(place.casefold().strip() == 'glasgow' for place in places) and "Scotland" not in countries:
            countries.append("Scotland")
        year, year_basis = _years(doc, text, categories)
        recorded_years = _recorded_years(doc) if year_basis in {'record year', 'multiple record years'} else []
        if recorded_years:
            recorded_countries = sorted({row['country'] for row in doc.get('records', [])
                                         if isinstance(row, dict) and row.get('country') in _COUNTRIES})
            if recorded_countries:
                countries = recorded_countries
        reviewed_undated = 'undated' in str(doc.get('date_basis') or '')
        census_years, census_countries = _census_metadata(doc) if "census" in categories and not reviewed_undated else ([], [])
        if row['id'] in overrides and not reviewed_undated:
            override = overrides[row['id']]
            if sha256(str(doc.get('title') or '').encode()).hexdigest() != override['title_sha256']:
                raise ValueError('Source citation override needs review: ' + row['id'])
            census_years, census_countries = override['years'], override['countries']
            year = census_years[0] if len(census_years) == 1 else None
            year_basis = override.get('year_basis', 'reviewed citation title')
            recorded_years = []
            countries = list(census_countries)
        if census_countries:
            countries = census_countries
        people = {}
        for key in ("citations", "records", "events"):
            entries = doc.get(key) or []
            for entry in entries if isinstance(entries, list) else []:
                if isinstance(entry, dict) and entry.get("person") and entry.get("name"):
                    people[str(entry["person"]).lower()] = str(entry["name"])
        identified = (overrides.get(row['id']) or {}).get('identified') if not reviewed_undated else None
        date_label = (overrides.get(row['id']) or {}).get('date_label') if not reviewed_undated else None
        members = list(row.get("members") or [])
        if identified:
            for ident, info in (identified.get('profiles') or {}).items():
                if ident.lower() not in [m.lower() for m in members]:
                    members.append(ident.lower())
                people.setdefault(ident.lower(), str((info or {}).get('name') or ident))
        result.append({
            "id": row["id"], "title": row.get("title") or doc.get("title") or "",
            "categories": categories, "year": year, "year_basis": year_basis,
            "years": census_years or recorded_years or ([year] if year else []),
            **({"date_label": date_label} if date_label else {}),
            "countries": countries, "places": places, "members": members,
            "people": [{"id": ident, "name": people.get(ident.lower(), ident)} for ident in members],
            "records": row.get("records") or 0, "citations": row.get("citations") or 0,
            "image": bool(row.get("image") or doc.get("image")),
            # The source-index flag counts the "[]" placeholder; read the document itself.
            "transcription": _has_text(doc.get("transcription")) or bool((doc.get("annotations") or {}).get("lines")),
            "original_url": original_url,
            "original_kind": "profile" if profile else ("record or provider" if original_url else "none"),
            **({"identified": identified} if identified else {}),
        })
    return result
