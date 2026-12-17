# TurnSight pipeline. Every number in the docs comes from reports/metrics.json, written by these targets.
PY ?= python
PROVIDER ?= mock
export PYTHONIOENCODING := utf-8

.PHONY: help install sim boarding mc optimize value eval smoke docs check-docs test api web web-build web-preview screenshots all clean

help:
	@echo "make install | test | all | sim | boarding | mc | optimize | value | eval [PROVIDER=anthropic] | smoke"
	@echo "make docs | check-docs | api | web | web-build | web-preview | screenshots | clean"

install:
	$(PY) -m pip install -r requirements.txt
	cd web && npm ci

sim:            ## deterministic runs + Airbus chart validation
	$(PY) scripts/run_sim.py

boarding:       ## agent boarding model, calibration, strategy comparison
	$(PY) scripts/run_boarding.py

mc:             ## Monte Carlo, paired comparisons, tornado, Sobol
	$(PY) scripts/run_mc.py

optimize:       ## CP-SAT single turn, station bank, equipment sizing (~8 min)
	$(PY) scripts/run_optimize.py

value:          ## scenario business-value model (config-driven)
	$(PY) scripts/run_value.py

eval:           ## rebuild ground truth from the tools, then score; PROVIDER=mock|anthropic|openai|gemini
	$(PY) eval/build_eval.py
	$(PY) eval/run_eval.py --provider $(PROVIDER)

smoke:          ## starts the API in-process and calls every endpoint
	$(PY) scripts/smoke_api.py

docs:           ## render README, memo, resume bullets, demo script, study guide
	$(PY) scripts/render_docs.py

check-docs:     ## fail if any rendered doc is stale or a template has a hard-coded result
	$(PY) scripts/render_docs.py --check

test:
	$(PY) -m pytest -q

api:
	TURNSIGHT_LLM=$${TURNSIGHT_LLM:-mock} $(PY) -m uvicorn turnsight.api.app:app --host 127.0.0.1 --port 8000

web:
	cd web && npm run dev

web-build:
	cd web && npm run build

web-preview: web-build
	cd web && npm run preview

screenshots:    ## needs `make api` and `make web-preview` running
	$(PY) scripts/screenshots.py --url http://localhost:4173

all: sim boarding mc optimize value eval smoke docs

clean:
	rm -rf web/dist .pytest_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
