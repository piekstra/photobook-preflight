# The same steps CI runs (.github/workflows/ci.yml), so a green local run predicts a green CI run.
PYTHON ?= python3

.PHONY: verify test fixtures

verify: test fixtures
	$(PYTHON) -m compileall -q src tests

test:
	PYTHONPATH=src $(PYTHON) -m unittest discover -s tests -v

# the committed fixtures are exactly what make_fixtures.py writes: nothing changed, nothing new (grep prints and fails on any)
fixtures:
	$(PYTHON) tests/fixtures/make_fixtures.py
	git status --porcelain -- tests/fixtures | (! grep .)
