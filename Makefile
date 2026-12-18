PY ?= .venv/bin/python
PORT ?= 7025

.venv:
	python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt -r requirements-dev.txt

test: .venv
	$(PY) -m pytest -q

demo: .venv
	QUERY_DEMO=true QUERY_API_PORT=$(PORT) QUERY_DATA_DIR=$(CURDIR)/demo_data $(PY) query_api.py

clean:
	rm -rf demo_data

.PHONY: test demo clean
