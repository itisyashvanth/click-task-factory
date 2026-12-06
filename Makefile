PY ?= .venv/bin/python

.PHONY: setup doctor test prepare generate validate factory replay clean-validation

setup:            ## create venv and install dependencies
	python3 -m venv .venv
	.venv/bin/pip install -r requirements.txt

doctor:           ## check Docker, Harbor 0.25, git, credentials
	$(PY) -m taskfactory doctor

test:             ## unit tests of the factory itself
	$(PY) -m pytest -q tests

prepare:          ## clone + pin click, build image, run the base suite in Docker
	$(PY) -m taskfactory prepare

generate:         ## ideate -> select -> build -> package the tasks
	$(PY) -m taskfactory generate

validate:         ## harbor nop/oracle + mutation + cross-task matrix + report (existing tasks)
	$(PY) -m taskfactory validate

factory:          ## full pipeline end to end
	$(PY) -m taskfactory run

replay:           ## full pipeline from cached model responses (no API key needed)
	TF_LLM_MODE=replay $(PY) -m taskfactory run
