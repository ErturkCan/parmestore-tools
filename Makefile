PYTHON ?= .venv/bin/python
CHROME ?= /Applications/Google Chrome.app/Contents/MacOS/Google Chrome

.PHONY: venv lint test pipeline quality dashboard check preview clean

venv:
	python3 -m venv .venv
	.venv/bin/pip install -r requirements-dev.txt

lint:
	$(PYTHON) -m ruff check .

test:
	$(PYTHON) -m pytest

pipeline:
	$(PYTHON) -m pipeline.run

quality:
	$(PYTHON) -m pipeline.quality --db out/parmestore.db

dashboard: pipeline
	$(PYTHON) -m dashboard.build

check: lint test pipeline quality dashboard

# Screenshot of the top of the report for the README (needs a local Chrome).
preview: dashboard
	"$(CHROME)" --headless=new --disable-gpu --hide-scrollbars --window-size=1200,1490 \
		--screenshot="$(CURDIR)/docs/dashboard_preview.png" "file://$(CURDIR)/out/report.html"

clean:
	rm -rf out data/synthetic
