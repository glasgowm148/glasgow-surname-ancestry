"""Materialize reviewed historical research cases omitted from mapped people.

The inclusion manifest supplies canonical destinations, never inferred identity
matches. Public profile metadata and the normal privacy filter remain required.
"""
import argparse
import json
import re
from copy import deepcopy
from html import escape

from bs4 import BeautifulSoup

try:
    import build_family_map as family
    import build_research_catalog as catalogue
    import evidence_labels
    from site_identity import page_title
    from catalogue_machine_data import build_machine_models, build_network
    from sync_catalogue_research import ROOT, WEB, read_json, write_json, refresh_person
    from queue_profile_amendments import reviewed_amendments
    import repair_person_hierarchy as hierarchy
    from public_privacy import likely_living
    from project_paths import WIKITREE_LIVE_OVERRIDES, normalized_profile_redirects
except ModuleNotFoundError:  # Package imports used by focused checks.
    from tools import build_family_map as family, build_research_catalog as catalogue, evidence_labels
    from tools.site_identity import page_title
    from tools.catalogue_machine_data import build_machine_models, build_network
    from tools.sync_catalogue_research import ROOT, WEB, read_json, write_json, refresh_person
    from tools.queue_profile_amendments import reviewed_amendments
    from tools import repair_person_hierarchy as hierarchy
    from tools.public_privacy import likely_living
    from tools.project_paths import WIKITREE_LIVE_OVERRIDES, normalized_profile_redirects

MANIFEST = ROOT / "data/wikitree/research-catalogue-cases.json"


def case_update(dossier):
    """Use the same checked capture and draft fallback as a full dossier build."""
    update = dossier.get("wikitree_update") or {}
    if update.get("new_profile"):
        return update
    if update or dossier.get("wikitree_comparison"):
        return hierarchy._profile_update_data(dossier["id"], dossier)
    return None


def observed_merge_family(profile_id, redirects, capture):
    """Return public captured spouse/child IDs for a verified merge survivor."""
    if profile_id not in redirects.values():
        return {}
    relations = capture.get("relations") or {}
    return {field: {row["id"]: row for row in relations.get(field, []) if row.get("id")}
            for field in ("spouses", "children")}


def add_observed_family(result, fresh, observed):
    """Carry new observed edges without overwriting earlier rows or assessments."""
    for field, allowed in (observed or {}).items():
        existing = result.get(field, [])
        recorded = {row.get("id") for row in existing}
        additions = []
        for row in fresh.get(field, []):
            ident = row.get("id")
            if ident in allowed and ident not in recorded and not row.get("withheld"):
                additions.append(deepcopy(row))
                recorded.add(ident)
        if additions:
            result[field] = existing + additions
        if field == "spouses":
            # Some dossier projections omit the marriage event on observed
            # spouse rows. Fill only missing fields from the same public capture.
            for row in result.get(field, []):
                capture = allowed.get(row.get("id"), {})
                if not row.get("withheld"):
                    for detail in ("marriage_date", "marriage_location"):
                        if capture.get(detail) and not row.get(detail):
                            row[detail] = capture[detail]


def refresh_unknown_name(result, fresh, observed_family):
    """Replace a missing forename only for a refreshed merge with the same surname."""
    old = (result.get("name") or "").split(maxsplit=1)
    new = (fresh.get("name") or "").split(maxsplit=1)
    if (observed_family and len(old) == len(new) == 2 and old[0].casefold() == "unknown"
            and old[1].casefold() == new[1].casefold() and new[0].casefold() != "unknown"):
        result["name"] = fresh["name"]
        if fresh.get("first_names"):
            result["first_names"] = deepcopy(fresh["first_names"])


def retain_case_context(fresh, previous, *, observed_family=None):
    """Refresh evidence without discarding an existing reviewed family account.

    A small inclusion build lacks the full mapped family context. Relationship
    assessments are applied afterwards by the normal dossier resolver.
    """
    result = deepcopy(previous)
    refresh_unknown_name(result, fresh, observed_family)
    if observed_family:
        add_observed_family(result.setdefault("relationships", {}), fresh.get("relationships", {}), observed_family)
        # The resolver reapplies reviews from this baseline. Keep its earlier
        # rows and add just the newly observed links, so existing reviews win.
        if "imported" in result:
            sections = result["imported"].setdefault("sections", {})
            add_observed_family(sections.setdefault("relationships", {}), fresh.get("relationships", {}), observed_family)
    for field in ("evidence", "claims"):
        rows = {item["id"]: deepcopy(item) for item in previous.get(field, [])}
        rows.update({item["id"]: deepcopy(item) for item in fresh.get(field, [])})
        result[field] = list(rows.values())
    summaries = {(item.get("title"), item.get("url")): deepcopy(item)
                 for item in previous.get("source_summary", [])}
    summaries.update({(item.get("title"), item.get("url")): deepcopy(item)
                      for item in fresh.get("source_summary", [])})
    result["source_summary"] = list(summaries.values())
    return result


def retain_catalogue_context(fresh, previous, *, observed_family=None):
    """Keep mapped roots, locations and family fields during a case refresh."""
    result = {**fresh, **deepcopy(previous)}
    refresh_unknown_name(result, fresh, observed_family)
    for field in (observed_family or {}):
        result[field] = deepcopy(previous.get(field, []))
    add_observed_family(result, fresh, observed_family)
    for field in ("source_qualities", "claim_statuses"):
        result[field] = catalogue._unique([
            *previous.get(field, []), *fresh.get(field, []),
        ])
    return result



def reviewed_inclusion_cases(cases, amendments, evidence, metadata):
    """Add reviewed canonical profile IDs without overriding exclusions/aliases.

    A prepared amendment establishes review scope, not a public identity. Both
    the actual profile capture and normal family metadata must support inclusion.
    The source manifest remains untouched; this union is rebuilt each run.
    """
    included = deepcopy(cases)
    for ident in amendments:
        previous = cases.get(ident, {})
        if previous.get("status") in {"internal", "withheld"}:
            continue
        if previous.get("status") == "covered" and previous.get("profile_id") != ident:
            continue
        if not catalogue.WIKITREE_ID.fullmatch(ident):
            continue
        capture = evidence.get("profiles", {}).get(ident) or {}
        fields = capture.get("profile_fields") or {}
        try:
            is_public = int(capture.get("privacy") or fields.get("Privacy") or 0) >= 50
        except (TypeError, ValueError):
            is_public = False
        meta = metadata.get(ident) or {}
        if (not capture or not is_public or not meta.get("full_name")
                or likely_living(capture, meta)
                or (fields.get("Name") and fields["Name"] != ident)):
            continue
        if previous.get("status") == "include":
            continue
        included[ident] = {
            **previous, "status": "include", "profile_id": ident,
            "reason": "Reviewed complete profile amendment with a public historical capture and family metadata.",
            "review_manifest": "research/queue-review-2026-10-17/catalogue-integration.json",
        }
    return included


def resolve_relative_urls(dossier, links):
    """Use published accounts for relatives outside the local person index."""
    accounts = None
    for relatives in dossier.get('relationships', {}).values():
        for relative in relatives:
            ident, href = relative.get('id', ''), relative.get('url') or ''
            if ident in links or not href.startswith('/people/') or (WEB / href.lstrip('/')).is_file():
                continue
            if ident.startswith('record-'):
                if accounts is None:
                    from tools.documentary_ancestry import load_people
                    accounts = {p['id']: p['url'] for p in load_people(
                        ROOT / 'research/ancestry-connections/documentary-people.json')}
                target = accounts.get(ident)
                if target:
                    path = WEB / target.split('#')[0].lstrip('/')
                    if (path / 'index.html' if target.split('#')[0].endswith('/') else path).is_file():
                        relative['url'] = target
            elif re.fullmatch(r"[A-Z][A-Za-z'_-]*-\d+", ident):
                target = 'https://www.wikitree.com/wiki/' + ident
                if relative.get('wikitree_url') == target:
                    relative['url'] = target
    return dossier


def page_shell(person, dossier, findings, links, *, resolved=False):
    # A fresh record account starts without captured relatives. Render the same
    # approved relationships that the subsequent machine-data resolver applies.
    try:
        from publish_resolved_dossiers import resolve
    except ModuleNotFoundError:
        from tools.publish_resolved_dossiers import resolve
    shared = ROOT / "research/relationship_assessments.json"
    registry = WEB / "assets/research/assessments.json"
    if not resolved:
        dossier = resolve(dossier,
                          read_json(registry).get("assessments", []) if registry.exists() else [],
                          read_json(shared) if shared.exists() else [])
    resolve_relative_urls(dossier, links)
    # Reuse only the current site's shared shell, removing all subject content.
    soup = BeautifulSoup((WEB / "people/glasgow-1521.html").read_text(), "html.parser")
    ident, slug, name = dossier["id"], person["catalogue_id"], person["name"]
    destination = catalogue.WIKITREE_URL + ident if person["profile_ids"] else person["records"][0]["source_url"]
    destination_label = "View on WikiTree" if person["profile_ids"] else "View the baptism source"
    soup.body["data-g-path"] = f"/people/{slug}.html"
    soup.body["data-r-person"] = ident
    soup.body["data-g-person"] = json.dumps({"id":ident, "name":name, "life":f"{person['birth']} – {person['death']}", "url":f"/people/{slug}.html", "tree":False})
    soup.title.string = page_title(name)
    description = soup.select_one('meta[name="description"]')
    if description is None:
        description = soup.new_tag("meta", attrs={"name": "description"})
        soup.head.append(description)
    description["content"] = "Sources, conclusions and unresolved questions for " + name + "."
    for node in soup.select('link[rel="canonical"], link[rel="alternate"]'):
        suffix = ".json" if node.get("type") == "application/json" else ".html"
        node["href"] = f"{catalogue.SITE_URL}/people/{slug}{suffix}"
    for node in soup.select('script[type="application/ld+json"]'):
        node.string = json.dumps({"@context":"https://schema.org", "@type":"Person", "name":name,
                                  "url":f"{catalogue.SITE_URL}/people/{slug}.html", "sameAs":destination})
    main = soup.select_one("main.v3-dossier") or soup.find("main")
    if main is None:
        raise ValueError('The public person-page template has no main content element')
    main['class'] = list(dict.fromkeys([*main.get('class', []), 'v3-dossier']))
    main.clear()
    for crumb in soup.select(".g-breadcrumb"):
        for child in crumb.find_all(["span", "strong"]):
            if "William Glasgow" in child.get_text():
                child.string = name
    family_rows = []
    for label, key in (("Parents", "parents"), ("Spouses", "spouses"), ("Children", "children"), ("Siblings", "siblings")):
        relatives = dossier["relationships"].get(key, [])
        if not relatives:
            continue
        values = []
        for relative in relatives:
            rid = relative.get("id", "")
            if not rid:
                continue
            href = relative.get("url") or (f'/people/{links[rid]}.html' if rid in links else catalogue.WIKITREE_URL + rid)
            state = relative.get("status") or relative.get("tree_status") or "unmarked"
            shown = relative.get("tree_status_label") or relative.get("status_label")
            status = evidence_labels.normalise_status_label(state, shown) if shown else evidence_labels.label(state)
            rating = relative.get('probability') or {}
            if key == 'spouses' and rating.get('value') is not None:
                status += f" · {round(rating['value'] * 100)}%"
            values.append(f'<li><a href="{escape(href, quote=True)}">{escape(relative.get("name") or rid)}</a> · {escape(status)}</li>')
        if values:
            family_rows.append(f'<h3>{label}</h3><ul>{"".join(values)}</ul>')
    family_html = "".join(family_rows) or "<p>No family attachments are available in this public capture. See the case findings for documentary relationships and candidates.</p>"
    family_html += f'<p class="evidence-guide-link"><a href="{evidence_labels.GUIDE_URL}">{evidence_labels.GUIDE_LABEL}</a></p>'
    content = f'''<header class="v3-person-header"><span class="r-kicker">Person dossier · {ident}</span>
<div class="v3-title-line"><div><h1>{escape(name)}</h1><p>{escape(person['birth'] or 'Birth unrecorded')} – {escape(person['death'] or 'Death unrecorded')}</p>
<div class="profile-wikitree-actions"><span>{'WikiTree destination' if person['profile_ids'] else 'WikiTree identity unresolved'}</span><a href="{escape(destination, quote=True)}">{destination_label} <small>{ident} ↗</small></a></div></div></div></header>
<div class="v3-person-opening"><div id="person-summary"><section class="v3-person-understanding" id="overview"><span class="r-kicker">The research account</span>
<dl class="v3-vitals"><div><dt>Birth</dt><dd>{escape(person['birth'] or 'Not recorded')}<span>{escape(person['birth_location'] or 'Place not recorded')}</span></dd></div><div><dt>Death</dt><dd>{escape(person['death'] or 'Not recorded')}<span>{escape(person['death_location'] or 'Place not recorded')}</span></dd></div></dl>
<div class="v3-inline-links"><a href="#research">Read the full research →</a></div></section></div>
<section class="v3-person-family" id="family"><h2>The family</h2>{family_html}<p class="v3-family-note">Recorded attachments are distinguished from documentary proof in the research assessment.</p></section></div>
<section class="r-section" id="research"><span id="research-stack"></span><h2>The research behind the story</h2></section>
<section class="r-section" id="research-tools"><h2>Research tools and original material</h2><div class="r-actions"><a href="/people/{slug}.json">Structured person data</a><a href="{escape(destination, quote=True)}">{destination_label}</a></div></section>'''
    main.append(BeautifulSoup(content, "html.parser"))
    # Remove the template's subject-specific breadcrumb text outside the main.
    for node in soup.find_all(string=lambda text: text and "William Glasgow" in text):
        if node.find_parent("main") is None and node.find_parent("script") is None:
            node.replace_with(str(node).replace("William Glasgow", name))
    update = case_update(dossier)
    if update:
        update = {**update, "profile_url": update.get("profile_url") or catalogue.WIKITREE_URL + ident}
    try:
        from profile_tree_links import add_familysearch_link
    except ModuleNotFoundError:
        from tools.profile_tree_links import add_familysearch_link
    return add_familysearch_link(
        refresh_person(soup, findings, update, links), {"id": ident})


def _upsert_selected(rows, supplied, key):
    """Replace selected identities in place; retain unrelated rows and order."""
    replacements = {key(row): row for row in supplied}
    result, seen = [], set()
    for row in rows:
        ident = key(row)
        if ident not in replacements:
            result.append(row)
        elif ident not in seen:
            result.append(replacements[ident])
            seen.add(ident)
    result.extend(row for ident, row in replacements.items() if ident not in seen)
    return result


def covered_aliases(cases, redirects, survivors):
    """Omit a second search result only for a verified redirect to a refreshed case."""
    return {old.casefold() for old, target in redirects.items()
            if target in survivors and old != target
            and cases.get(old, {}).get("status") == "covered"
            and cases[old].get("profile_id") == target}


def include_record_place(row, ident, record):
    """A named participant can be indexed by a record without assigning a birthplace."""
    role = record.get("profiles", {}).get(ident, {})
    if (role.get("assessment") != "proved" or not record.get("publish_to_record_index")
            or not record.get("reviewed_on") or not record.get("source_url")
            or record.get("private") or record.get("living") or record.get("likely_living")
            or not record.get("place") or not record.get("country")):
        raise ValueError(f"Missing reviewed public record location for {ident}")
    for field, source in (("regions", "country"), ("recorded_in", "place"), ("locations", "place")):
        if field in row and record[source] not in row[field]:
            row[field].append(record[source])


def reviewed_record_aliases(root, survivors, entries):
    """Retire only complete record matches with a corresponding case review."""
    retired = set()
    for slug, link in entries.items():
        target = link.get("profile_id")
        if (target not in survivors or not re.fullmatch(r"record-[a-z0-9-]+", slug)
                or link.get("record_profiles") or link.get("record_splits")):
            continue
        path = root / "research" / target / "catalogue-profile-link.json"
        if not path.is_file():
            continue
        review = read_json(path)
        if (review.get("catalogue_id") == slug and review.get("wikitree_id") == target
                and all(link.get(k) and link[k] == review.get(k)
                        for k in ("matched_at", "evidence_note"))):
            retired.add(slug)
    return retired


def publish_context(people, dossiers, retired=frozenset()):
    """Expose the same cases to the site's shared person context and search."""
    registry_path = WEB / "assets/research/registry.json"
    registry = read_json(registry_path)
    supplied = {p["catalogue_id"] for p in people}
    registry = [r for r in registry if r["slug"] not in supplied and r["slug"] not in retired]
    searches = []
    for person in people:
        slug = person["catalogue_id"]
        d = dossiers[slug]; ident = d["id"]
        years = [int(y) for y in re.findall(r"\b\d{4}\b", person["birth"]+" "+person["death"])]
        life = f"{person['birth'] or 'Not recorded'} – {person['death'] or 'Not recorded'}"
        registry.append({"id":ident,"selection_id":ident,"slug":slug,"name":person["name"],"url":f"/people/{slug}.html","life":life,
                         "birth":person["birth"] or None,"death":person["death"] or None,"birthPlace":person["birth_location"],"deathPlace":person["death_location"],
                         "country":"other","deathCountry":"other","reviewed":None,"override":False,"atlas":False,"branches":[],
                         "spouses":[r["name"] for r in d["relationships"]["spouses"]],"parentNames":[r["name"] for r in d["relationships"]["parents"]],
                         "childNames":[r["name"] for r in d["relationships"]["children"]],"gender":person["gender"],"from":min(years) if years else None,"to":max(years) if years else None,"records":0,"composite":False})
        model = {"schema_version":"3.0","build":"research-case-sync","id":ident,"catalogue_id":slug,"name":person["name"],"url":f"/people/{slug}.html",
                 "source_json":f"/people/{slug}.json","vitals":deepcopy(d["vitals"]),"original_vitals":deepcopy(d["vitals"]),"relationships":d["relationships"],
                 "identity":d["identity"],"review":None,"override":None,"open_questions":d["open_questions"],"events":[],"research_events":[],"dna":[],"record_ids":[],
                 "atlas":False,"branches":[],"evidence_count":len(d["evidence"]),"claims_count":len(d["claims"]),"selection_id":ident,"composite_entry":False,
                 "mentions":[],"family_events":[],"unresolved_events":[],"evidence_documents":[],"source_documents":[]}
        for value in model["vitals"].values():
            value.update(display_date=value.get("date"),country="other",basis="imported_vital")
        write_json(WEB / f"assets/research/people/{slug}.json", model)
        searches.append({"id":ident,"name":person["name"],"url":f"/people/{slug}.html","kind":"person","icon":"person","life":life,
                         "place":person["birth_location"] or person["death_location"],"meta":f"{life} · {ident}","tree":False,
                         "search":" ".join([person["name"],ident,person["birth_location"],person["death_location"]])})
    write_json(registry_path, registry)
    packed_path = WEB / "assets/v3/registry-packed.json"
    packed = read_json(packed_path)
    packed["rows"] = [[r.get(key) for key in packed["fields"]] for r in registry]
    write_json(packed_path, packed)
    for relative in ("assets/research/search-people.json", "assets/research/search-index.json"):
        path = WEB / relative
        rows = read_json(path)
        if isinstance(rows, list):
            rows = [r for r in rows if str(r.get("id")).casefold() not in retired]
            rows = _upsert_selected(rows, searches, lambda row: row.get("id"))
            write_json(path, rows)
    for relative in ("assets/v3/search-people.json", "assets/v3/people-quick.json"):
        path = WEB / relative
        rows = read_json(path)
        supplied = [[row["id"], row["name"], row["url"], row["meta"], row["search"]]
                    if "search-people" in relative else
                    [row["id"], row["name"], row["life"], row["place"], row["url"].split("/")[-1][:-5]]
                    for row in searches]
        rows = [r for r in rows if str(r[0]).casefold() not in retired]
        rows = _upsert_selected(rows, supplied, lambda row: row[0])
        write_json(path, rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Refresh explicitly requested reviewed cases, preserving their prepared amendments")
    parser.add_argument("profiles", nargs="*", help="Limit materialization and shared context updates to these reviewed profile IDs")
    parser.add_argument("--profiles", dest="requested_profiles", nargs="+", help="Reviewed canonical profile IDs to materialize")
    args = parser.parse_args()
    args.profiles.extend(args.requested_profiles or [])
    if args.refresh and not args.profiles:
        raise ValueError("--refresh requires explicit reviewed profile IDs")
    manifest = read_json(MANIFEST)
    cases = manifest["cases"]
    amendments = reviewed_amendments(ROOT)
    evidence = catalogue._load_wikitree_evidence()
    redirects = (normalized_profile_redirects(read_json(WIKITREE_LIVE_OVERRIDES).get("redirects", {}))
                 if args.refresh and WIKITREE_LIVE_OVERRIDES.exists() else {})
    seed_ids = {c["profile_id"] for c in cases.values() if c["status"] == "include"}
    seed_ids.update(amendments)
    if args.profiles:
        requested = set(args.profiles)
        seed_ids = {ident for ident in seed_ids if ident in requested}
        seed_ids.update(c["profile_id"] for key, c in cases.items()
                        if key in requested and c["status"] == "include")
    mapped_records = family.load_records() if args.refresh else []
    if mapped_records:
        family.apply_catalogue_profile_links(mapped_records)
    metadata = family.profile_metadata(mapped_records, seed_ids)
    cases = reviewed_inclusion_cases(cases, amendments, evidence, metadata)
    if args.profiles:
        requested = set(args.profiles)
        cases = {key: case for key, case in cases.items()
                 if key in requested or case.get("profile_id") in requested}
        eligible = {case.get("profile_id", key) for key, case in cases.items()
                    if case.get("status") in {"include", "include_record"}}
        if requested - eligible:
            raise ValueError("Profiles require reviewed inclusion: " + ", ".join(sorted(requested - eligible)))
    wanted = {c["profile_id"] for c in cases.values() if c["status"] == "include"}
    place_ids = {c["profile_id"]: c["record_location_from"] for c in cases.values()
                 if c["status"] == "include" and c.get("record_location_from")}
    place_records = {}
    if place_ids:
        place_records = {r["record_id"]: r for r in read_json(ROOT / "research/canonical_records.json")
                         if r["record_id"] in place_ids.values()}
    documentary = [c["record"] for c in cases.values() if c["status"] == "include_record"]
    selected_records = [row for row in mapped_records
                        if wanted.intersection(catalogue._ids(row.get("profile_id", "")))]
    edges = family.relationship_edges(mapped_records) if mapped_records else []
    _, descendant_counts, _ = family.root_metadata(mapped_records, edges)
    people = catalogue._build_people(selected_records + documentary, metadata, edges,
                                     descendant_counts, evidence, profile_seed_ids=wanted)
    people = [p for p in people if not p["likely_living"]]
    available = {p["profile_ids"][0] for p in people if p["profile_ids"]}
    if wanted - available:
        raise ValueError("Missing public historical metadata: " + ", ".join(sorted(wanted - available)))
    for person in people:
        profile_ids = person.get("profile_ids") or []
        if profile_ids:
            ident = profile_ids[0]
            if ident in place_ids:
                include_record_place(person, ident, place_records[place_ids[ident]])
            observed = observed_merge_family(ident, redirects, evidence["profiles"].get(ident, {}))
            add_observed_family(person, person, observed)
    dossiers, index = build_machine_models(people)
    public_index = read_json(WEB / "data/people-index.json")
    search = read_json(WEB / "data/catalogue-search-index.json")
    existing = {r["id"] for r in search}
    links = {p["id"]: p.get("slug", p["id"].lower()) for p in public_index}
    links.update({p["id"]: p["catalogue_id"] for p in index})
    created = []
    created_people = []
    for person in people:
        slug = person["catalogue_id"]
        ident = person["profile_ids"][0] if person["profile_ids"] else slug
        if slug in existing and not args.refresh:
            continue
        capture = evidence["profiles"].get(ident, {})
        if person["profile_ids"] and int(capture.get("privacy") or capture.get("profile_fields", {}).get("Privacy") or 0) < 50:
            raise ValueError("No public capture for " + ident)
        observed_family = observed_merge_family(ident, redirects, capture)
        dossier = dossiers[slug]
        previous_row = next((row for row in search if row["id"] == slug), {})
        previous_dossier_path = WEB / f"people/{slug}.json"
        if args.refresh and previous_dossier_path.exists():
            previous_dossier = read_json(previous_dossier_path)
            dossier = retain_case_context(dossier, previous_dossier, observed_family=observed_family)
            dossiers[slug] = dossier
            person["name"] = dossier["name"]
            next(item for item in index if item["id"] == ident)["name"] = dossier["name"]
        source_ids = [key for key, value in cases.items() if value.get("profile_id") == ident and value["status"] in {"include", "include_record"}]
        findings = catalogue._load_research_findings(list(dict.fromkeys([ident, *source_ids])))
        dossier["research_findings"] = findings
        dossier["similar_people"] = []
        dossier["potential_parentage"] = {}
        dossier["provenance"]["research_findings"] = (
            "Maintained research case files; inclusion reviewed in research-catalogue-cases.json "
            "or the durable catalogue-integration.json profile amendment review."
        )
        write_json(WEB / f"people/{slug}.json", dossier)
        write_json(WEB / f"people/{slug}.network.json", build_network(dossier, {d["id"]:d for d in dossiers.values()}))
        (WEB / f"people/{slug}.html").write_text(page_shell(person, dossier, findings, links), encoding="utf-8")
        public_index = [row for row in public_index
                        if row.get("catalogue_id") != slug and row.get("id") != ident]
        public_index.append(next(p for p in index if p["id"] == ident))
        row = {key: deepcopy(person[key]) for key in ("map_key", "name", "profile_ids", "first_names", "last_names_at_birth", "last_names_current", "suffixes", "has_suffix", "gender", "birth", "birth_note", "birth_location", "birth_location_note", "death", "death_location", "spouses", "father", "mother", "children", "cluster", "clusters", "descendants", "evidence", "recorded_in", "regions")}
        row.update(id=slug, locations=catalogue._unique([person["birth_location"], person["death_location"]]), location_aliases=[], location_groups=[], family_root=None, family_roots=[],
                   date_years=[int(y) for y in re.findall(r"\b\d{4}\b", person["birth"] + " " + person["death"])],
                   birth_year=None, death_year=None, missing_father=not person["father"], missing_mother=not person["mother"],
                   missing_vital_location=not person["birth_location"] or not person["death_location"], estimated_location=bool(person["birth_location_note"]),
                   has_profile=True, wikitree_free_space_url="", profile_disposition="", has_wikitree_destination=True, missing_profile=False,
                   profile_work_status="existing_profile", profile_work_candidate_count=0, needs_wikitree_update=False, wikitree_update_significance=0, wikitree_update_summary="",
                   has_original_record=any(e.get("source_quality")=="original" for e in dossier["evidence"]), has_open_questions=bool(dossier["open_questions"]),
                   uncertain_identity=False, source_qualities=catalogue._unique(e.get("source_quality") for e in dossier["evidence"]),
                   claim_statuses=catalogue._unique(c.get("status") for c in dossier["claims"]), record_types=[], record_count=0, woman_married_glasgow=False, evidence_terms=[])
        for kind in ("birth", "death"):
            match = re.search(r"\b(\d{4})\b", person[kind])
            row[kind + "_year"] = int(match.group(1)) if match else None
        if not person["profile_ids"]:
            row.update(has_profile=False, has_wikitree_destination=False, missing_profile=True,
                       profile_work_status="identity_hold", uncertain_identity=True,
                       evidence=["Historical baptism; WikiTree identity unresolved"], record_count=len(person["records"]))
        if previous_row:
            row = retain_catalogue_context(row, previous_row, observed_family=observed_family)
            search = [value for value in search if value["id"] != slug]
        if ident in place_ids:
            include_record_place(row, ident, place_records[place_ids[ident]])
        search.append(row)
        created.append(ident)
        created_people.append(person)
    retired = covered_aliases(manifest["cases"], redirects, set(created))
    if args.refresh and family.WIKITREE_CATALOGUE_PROFILE_LINKS.exists():
        reviewed = read_json(family.WIKITREE_CATALOGUE_PROFILE_LINKS).get("entries", {})
        retired.update(reviewed_record_aliases(ROOT, set(created), reviewed))
    if retired:
        public_index = [row for row in public_index if row.get("catalogue_id") not in retired]
        search = [row for row in search if row["id"] not in retired]
    write_json(WEB / "data/people-index.json", public_index)
    write_json(WEB / "data/catalogue-search-index.json", search)
    (WEB / "data/people-index.js").write_text("window.glasgowPeopleIndex=" + json.dumps(search, ensure_ascii=False, separators=(",", ":")) + ";\n")
    combined = read_json(WEB / "data/people.json")
    if args.refresh:
        replaced = {p["catalogue_id"] for p in created_people} | retired
        combined["people"] = [p for p in combined["people"] if p["catalogue_id"] not in replaced]
    known = {p["catalogue_id"] for p in combined["people"]}
    combined["people"].extend(p for p in people if p["catalogue_id"] not in known)
    combined["count"] = len(combined["people"])
    write_json(WEB / "data/people.json", combined)
    if created_people:
        publish_context(created_people, dossiers, retired)
    print(json.dumps({"created": created}, indent=2))


if __name__ == "__main__":
    main()
