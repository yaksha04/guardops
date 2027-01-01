# GuardOps shortcuts. Run "make help" to see them.
PYTHON ?= $(shell [ -x .venv/bin/python ] && echo .venv/bin/python || echo python3)

.PHONY: help demo dev test doctor

help:
	@echo "make demo    Start the GuardOps demo on http://127.0.0.1:8000 (installs what is missing)"
	@echo "make dev     Start OPA, the API, and the Vite dev server on http://127.0.0.1:5173"
	@echo "make test    Run pytest, the OPA policy tests, and the offline eval gate"
	@echo "make doctor  Check prerequisites and which integrations are configured (no secret values)"

demo:
	@bash scripts/quickstart.sh

dev:
	@PYTHON_BIN=$(PYTHON) bash scripts/dev.sh

test:
	$(PYTHON) -m pytest
	opa test policy/ -v
	$(PYTHON) evals/run_evals.py --delay-seconds 0

doctor:
	@$(PYTHON) scripts/doctor.py
