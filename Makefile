PYTHON ?= .venv/bin/python
PIP ?= .venv/bin/pip
PYTEST ?= .venv/bin/pytest
RUFF ?= .venv/bin/ruff

.PHONY: setup test lint web-test web-build scan sbom bench serve clean

setup:
	python3.11 -m venv .venv
	$(PIP) install -e ".[ocr,dev]"
	cd apps/web && npm ci

test:
	$(PYTEST) -v

lint:
	$(RUFF) check core cli fixtures tests benchmarks server scripts

web-test:
	cd apps/web && npm test && npm run lint

web-build:
	cd apps/web && npm run build

scan:
	$(PYTHON) scripts/secret_scan.py

sbom:
	$(PYTHON) scripts/generate_sbom.py --out work/sbom.cdx.json

bench:
	$(PYTHON) -m benchmarks.run_benchmarks --pages 1 10 --dpi 150 --repeats 2

serve:
	.venv/bin/secure-redaction serve --port 8765

clean:
	rm -rf .pytest_cache .ruff_cache dist/ build/
