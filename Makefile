PYTHON ?= $(if $(filter Windows_NT,$(OS)),python,python3)

.PHONY: verify verify-pg verify-smoke verify-e2e lint check-docs build-ui

build-ui:
	node deploy/instance/ui-kit/build.mjs && node deploy/instance/plugins/build.mjs

verify:
	$(PYTHON) tools/verify.py fast

verify-pg:
	$(PYTHON) tools/verify.py pg

verify-smoke:
	$(PYTHON) tools/verify.py smoke

verify-e2e:
	$(PYTHON) tools/verify.py e2e

lint:
	$(PYTHON) tools/verify.py fast --only ruff,ui-lint

check-docs:
	$(PYTHON) tools/repo-check.py
