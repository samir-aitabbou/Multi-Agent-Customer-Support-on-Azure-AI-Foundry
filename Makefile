.PHONY: help install install-all test lint validate check openapi tools-local deploy-tools deploy-knowledge \
        deploy-agents deploy-workflow deploy smoke debug-workflow api a2a report eval eval-full docker-api

PY ?= python

help:            ## List targets
	@grep -E '^[a-z-]+:.*##' Makefile | sed 's/:.*##/ →/'

install:         ## Install core + dev dependencies (editable)
	$(PY) -m pip install -e ".[dev]"

install-all:     ## Install core + reporting (Agent Framework, A2A) + dev
	$(PY) -m pip install -e ".[reporting,dev]"

test:            ## Unit tests (offline, no Azure)
	$(PY) -m pytest -q

lint:            ## Ruff lint
	$(PY) -m ruff check src tools tests scripts evaluation

validate:        ## Validate agents + workflow YAML (offline)
	$(PY) scripts/cli.py validate

check:           ## Check .env + az login + Foundry access
	$(PY) scripts/cli.py check

openapi:         ## Export the OpenAPI spec given to Billing-Agent
	$(PY) scripts/cli.py openapi

tools-local:     ## Run the tools service locally on :8090
	PYTHONPATH=tools $(PY) -m uvicorn support_tools.app:app --port 8090 --reload

deploy-tools:    ## Deploy the tools service to Azure App Service
	bash scripts/deploy_tools.sh

deploy-knowledge: ## Upload knowledge/ to a vector store
	$(PY) scripts/cli.py deploy-knowledge

deploy-agents:   ## Create/update the 5 agents in Foundry
	$(PY) scripts/cli.py deploy-agents

deploy-workflow: ## Create/update the workflow (visible in the portal visualizer)
	$(PY) scripts/cli.py deploy-workflow

deploy: deploy-knowledge deploy-agents deploy-workflow ## Knowledge + agents + workflow

smoke:           ## Run 3 tickets through the deployed workflow
	$(PY) scripts/cli.py smoke

debug-workflow:  ## Diagnose 'Invalid workflow definition' (throwaway workflow, auto-deleted)
	$(PY) scripts/debug_workflow.py

api:             ## Run the support API locally on :8080
	$(PY) -m uvicorn contosopay.api.main:app --port 8080 --reload

a2a:             ## Run the support-insights A2A service on :10020
	$(PY) -m contosopay.reporting.a2a_server

report:          ## Generate the weekly report (Concurrent orchestration)
	$(PY) -m contosopay.reporting.weekly

eval:            ## Evaluate triage on the labelled dataset
	$(PY) evaluation/run_eval.py --mode triage

eval-full:       ## Evaluate the whole workflow + LLM judge
	$(PY) evaluation/run_eval.py --mode full

docker-api:      ## Build the API image
	docker build -t contosopay-api .
