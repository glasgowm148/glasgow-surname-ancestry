PYTHON ?= .venv/bin/python
RUFF ?= $(if $(wildcard $(dir $(PYTHON))ruff),$(dir $(PYTHON))ruff,ruff)

RESEARCH_BASELINE ?= data/site/research-publication-baseline.json
LINK_BASELINE ?= data/site/internal-link-baseline.json

GENEALOGY ?= $(dir $(PYTHON))genealogy
WORKBENCH_DB ?= data/private/workbench/glasgow.sqlite
# The checkout whose research files the migration reads (never written).
WORKBENCH_SOURCE ?= .
WORKBENCH_TOOLS ?= vendor/genealogy-research-workbench/tools
WORKBENCH_SITE ?= build/workbench-site
WORKBENCH_COMPARISON ?= build/workbench-comparison.json

.PHONY: test test-js validate validate-strict lint check check-browser check-accessibility check-research check-links build rebuild-local build-notables build-ancestry-progress migrate-workbench research-views check-workbench check-workbench-views check-workbench-reader compare-workbench-reader build-workbench-site backup-workbench

# Recompute branch connectivity from the resolved public person dossiers.
build-ancestry-progress:
	$(PYTHON) tools/build_ancestry_progress.py

# Rebuild the public Notables route from the maintained Glasgow Name Study section.
build-notables:
	$(PYTHON) tools/build_notables.py

test:
	$(PYTHON) -m unittest discover -s tests -q

test-js:
	node --test tests/*.cjs tests/record_search_context.js tests/test_catalogue_map_model.js

validate:
	$(PYTHON) tools/validate_data.py

validate-strict:
	$(PYTHON) tools/validate_data.py --strict

lint:
	$(RUFF) check src tools tests

check: lint validate test test-js check-research check-links check-workbench-views check-workbench-reader

# --- Research database (genealogy-research-workbench) ---------------------------
# Load or catch up the research database from the legacy files (repeatable; never
# writes the inputs). Inventory first so the coverage ledger can account for every input.
migrate-workbench:
	$(PYTHON) tools/workbench_inventory.py inventory --source-root $(WORKBENCH_SOURCE)
	$(PYTHON) tools/workbench_migrate.py --source-root $(WORKBENCH_SOURCE)
	$(PYTHON) tools/workbench_ledger.py

# Regenerate the two relationship registries the existing builders read.
research-views:
	$(PYTHON) tools/workbench_legacy_views.py --write

# Full private-data verification: fails (does not skip) without the database.
check-workbench:
	@test -f $(WORKBENCH_DB) || { echo "check-workbench FAILED: $(WORKBENCH_DB) is absent. Run 'make migrate-workbench' on a checkout with the private research inputs; nothing was verified."; exit 1; }
	$(GENEALOGY) --project . validate
	$(PYTHON) tools/workbench_legacy_views.py --check
	$(PYTHON) tools/workbench_ledger.py
	$(PYTHON) -m unittest tests.test_workbench_private_data -v

# Part of 'make check': the relationship registries must equal the database's views.
check-workbench-views:
	@if [ -f $(WORKBENCH_DB) ]; then \
		$(PYTHON) tools/workbench_legacy_views.py --check; \
	else \
		echo "check-workbench-views SKIPPED (not a pass): $(WORKBENCH_DB) is absent, so the registries were not compared with the research database."; \
	fi

# Only tracked paths and Git object IDs are needed, including in public CI.
check-workbench-reader:
	$(PYTHON) "$(WORKBENCH_TOOLS)/reader_contract.py" --glasgow .

# Use two existing builds. Keep the comparison outside both published roots.
compare-workbench-reader:
	$(PYTHON) "$(WORKBENCH_TOOLS)/compare_reader.py" --reference www --site "$(WORKBENCH_SITE)" --output "$(WORKBENCH_COMPARISON)"

# The public projection through the shared workbench compiler (build/workbench-site).
build-workbench-site:
	$(GENEALOGY) --project . build

# A verified private backup of the database and its own files; research files under the
# repository root are recorded by hash and preserved by Git and the baseline archive.
backup-workbench:
	$(GENEALOGY) --project . backup create --exclude-root repository

# Research written in findings.md, the WikiTree register and the queue must
# reach the site. Fails on any problem not already listed in the baseline.
# Skipped where the private research data is absent (CI).
check-research:
	@if [ -f data/wikitree/research-catalogue-cases.json ]; then \
		$(PYTHON) tools/check_research_publication.py --baseline $(RESEARCH_BASELINE); \
	else \
		echo "check-research skipped: data/wikitree/research-catalogue-cases.json is not here (no research data)."; \
	fi

# Internal links of the built site (tools/check_internal_links.py, lane I2).
check-links:
	@if [ -f tools/check_internal_links.py ] && [ -f $(LINK_BASELINE) ] && [ -f www/data/people.json ]; then \
		$(PYTHON) tools/check_internal_links.py --site www --baseline $(LINK_BASELINE); \
	else \
		echo "check-links skipped: link checker, baseline or generated www/data/people.json is not there yet."; \
	fi

check-browser:
	$(PYTHON) tools/check_site_quality.py

# WCAG 2.1 A/AA audit of the built www/ site (needs Playwright's Chromium or Chrome).
check-accessibility:
	GLASGOW_ACCESSIBILITY_TESTS=1 $(PYTHON) -m unittest tests.test_accessibility -v

# This is intentionally separate from `check`: it regenerates thousands of
# static pages and should only be run when source data changes.
build:
	$(PYTHON) tools/workbench_legacy_views.py --write
	$(PYTHON) tools/site_declared_inputs.py --install
	$(PYTHON) tools/sync_onetree_ireland_uk_to_1900.py
	$(PYTHON) tools/build_family_map.py

# Rebuild the local site in place after a change to the builders or to many
# research files, then run the release checks. About an hour; local only: it
# never deploys. Not the full catalogue build above. See the script's header.
rebuild-local:
	tools/rebuild_local_site.sh
