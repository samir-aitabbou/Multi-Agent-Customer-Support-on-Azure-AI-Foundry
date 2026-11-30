# ContosoPay Support Platform

Multi-agent customer support built on **Microsoft Foundry**. Every ticket is triaged, routed to a specialised
agent grounded on documentation and live business tools, checked by a QA agent, and any refund goes through
**human approval**. The whole orchestration is a Foundry **workflow**, visible and testable in the portal
visualizer, and exposed to applications through a reusable **REST API**.

An end-to-end Azure AI project, built and operated on a real subscription: infrastructure, agents as code,
tool integration, orchestration, evaluation, security and CI. No fine-tuning: quality comes from prompt design,
structured outputs, grounding and an automated evaluation loop.

## Azure services and techniques

| Area | What is used |
|---|---|
| Microsoft Foundry | Project, model deployments and throughput (TPM) management, prompt agents with versions, workflows, project connections, guardrails |
| Models | `gpt-4.1-mini` (agents, LLM judge), `text-embedding-3-small` (duplicate-ticket detection) |
| Agents | Strict JSON-schema outputs, file search (vector store), web search, OpenAPI tool, MCP tool, optional Foundry IQ knowledge base |
| Orchestration | Foundry workflow (Power Fx, loops, conditions): routing, handoff, maker-checker; concurrent orchestration with Microsoft Agent Framework; Agent-to-Agent (A2A) protocol |
| Hosting | Azure App Service (tools service), container image for the API |
| Security | Microsoft Entra ID (`DefaultAzureCredential`), secrets in project connections, separate approver key, PII masking, prompt-injection defenses |
| Quality | Labelled dataset, triage accuracy and confusion matrix, LLM-as-a-judge (grounded, no promise, safe), versioned evaluation runs |
| Engineering | Python 3.12, FastAPI, FastMCP, pytest (offline, with fakes), Ruff, GitHub Actions CI, Makefile, ADRs |

---

## Contents

1. [Architecture](#architecture)
2. [Repository layout](#repository-layout)
3. [Prerequisites](#prerequisites)
4. [Local setup](#local-setup)
5. [Configuration](#configuration)
6. [Deployment to Azure](#deployment-to-azure)
7. [Using the API](#using-the-api)
8. [Evaluation](#evaluation)
9. [Weekly report and A2A service](#weekly-report-and-a2a-service)
10. [Command reference](#command-reference)
11. [Quality, CI and security](#quality-ci-and-security)
12. [Costs and cleanup](#costs-and-cleanup)
13. [Troubleshooting](#troubleshooting)
14. [Documentation](#documentation)

---

## Architecture

```mermaid
flowchart TD
    C[Client application] -->|POST /v1/tickets| API[Support API<br/>FastAPI · PII masking · duplicate detection · API key]
    API -->|Responses API + agent_reference| WF
    subgraph WF[Foundry workflow · contosopay-support-triage]
        T[cp-triage-agent<br/>strict JSON schema] --> Q{confidence < 0.6?}
        Q -->|yes| CL[CLARIFICATION_NEEDED]
        Q -->|no| R{category}
        R -->|Billing| B[cp-billing-agent<br/>OpenAPI tool · file search]
        R -->|Technical| TE[cp-tech-agent<br/>MCP tool · file search · web search]
        R -->|General| F[cp-faq-agent<br/>file search]
        B --> A{refund request?}
        A -->|yes| AP[APPROVAL_REQUIRED]
        B --> QA
        TE --> QA
        F --> QA
        QA[cp-qa-agent<br/>maker-checker] --> OK{approved?}
        OK -->|yes| RE[REPLY]
        OK -->|no| HR[HUMAN_REVIEW]
    end
    B -.->|server-side tool calls<br/>key from project connection| TS[Tools service · Azure App Service<br/>Billing REST API + Incidents MCP server]
    TE -.-> TS
    H[Human approver] -->|POST /v1/approvals| API -->|approver key| TS
    EV[Evaluation<br/>30 labelled tickets + LLM judge] -.-> WF
    REP[Weekly report<br/>Agent Framework · Concurrent] -.-> A2A[Support-insights agent<br/>A2A protocol]
```

| Component | Runs on | Role |
|---|---|---|
| Support API (`src/contosopay/api`) | Container / App Service | Validation, PII masking, duplicate detection, workflow invocation, refund approvals |
| Workflow (`workflow/contosopay-support.yaml`) | Foundry | Orchestration: triage → routing → specialist → QA → status marker |
| 5 agents (`agents/definitions/*.yaml`) | Foundry | Prompt agents defined as code, strict structured outputs |
| Tools service (`tools/support_tools`) | Azure App Service | Billing REST API (OpenAPI tool) and incidents MCP server, protected by API keys |
| Knowledge (`knowledge/`) | Foundry vector store | FAQ, API guide and billing policy for file search |
| Evaluation (`evaluation/`) | Local → Foundry | Triage accuracy, escalation recall, LLM-judge quality scores |
| Reporting (`src/contosopay/reporting`) | Local | Weekly report (Concurrent orchestration) and an A2A insights service |

**Workflow output contract.** The workflow emits status markers that the API turns into a typed result:
`[REPLY]`, `[CLARIFICATION_NEEDED]`, `[APPROVAL_REQUIRED] <refund_id>`, `[ESCALATED]`, `[HUMAN_REVIEW]`.

**Design decisions** are recorded in [`docs/adr/`](docs/adr/): tools as a hosted service (0001) and the
workflow kept as code (0002).

---

## Repository layout

```
.
├── agents/definitions/      # 5 agent definitions (instructions, tools, JSON schema)
├── workflow/                # Workflow YAML — source of truth, incl. canvas sticky notes
├── src/contosopay/          # Python package
│   ├── api/                 #   FastAPI support API
│   ├── reporting/           #   weekly report + A2A service
│   ├── deploy.py            #   deployment of knowledge, agents and workflow
│   ├── workflow_client.py   #   workflow invocation and output parsing
│   ├── pii.py · dedup.py    #   PII masking, prompt-injection heuristic, duplicate detection
│   └── evaluation.py        #   metrics and LLM-judge rubric
├── tools/support_tools/     # Tools service (Billing REST + Incidents MCP)
├── tools/openapi.agent.json # OpenAPI spec given to the billing agent (generated)
├── knowledge/               # Documents indexed for file search
├── data/                    # Fictional customers, invoices, charges, incidents
├── evaluation/              # Labelled dataset, runner, versioned runs/
├── scripts/                 # CLI, tools deployment script, workflow diagnostics
├── tests/                   # Offline unit tests (no Azure needed)
├── docs/                    # Architecture, runbook, security, harms register, ADRs, reports
├── deploy/state.json        # Ids of deployed resources (written by the deploy commands)
├── .env.example             # Every variable, documented, no secrets (committed)
└── Makefile                 # All commands
```

---

## Prerequisites

| Requirement | Notes |
|---|---|
| Python 3.12 | `python3 --version` |
| Azure CLI | Logged in with `az login` |
| Azure subscription | Trial subscriptions work (see the App Service note below) |
| Foundry project | With a `gpt-4.1-mini` deployment (**≥ 100 kTPM recommended**) and `text-embedding-3-small` |
| Role on the project | **Azure AI User** (or higher) for your account |
| GitHub CLI (optional) | To push the repository and follow CI |

---

## Local setup

```bash
git clone <your-repo-url> contosopay-support-platform
cd contosopay-support-platform

python3 -m venv .venv
source .venv/bin/activate
make install-all              # core + reporting (Agent Framework, A2A) + dev tools

cp .env.example .env          # then fill it in (see Configuration)
chmod 600 .env

make test lint validate       # offline: unit tests, lint, agents + workflow YAML
```

If the Azure CLI is installed in another virtual environment, link it into this one so that
`DefaultAzureCredential` can find it: `ln -s "$(command -v az)" .venv/bin/az`.

---

## Configuration

All variables are documented in [`.env.example`](.env.example). `.env` stays local and is ignored by git.

| Group | Key variables |
|---|---|
| Foundry | `FOUNDRY_PROJECT_ENDPOINT`, `TRIAGE_MODEL`, `AGENT_MODEL`, `EMBEDDING_MODEL`, `WORKFLOW_NAME` |
| Azure | `RESOURCE_GROUP`, `LOCATION`, `TOOLS_SKU` (`F1` free / `B1` always on) |
| Tools service | `TOOLS_BASE_URL`, `TOOLS_API_KEY`, `APPROVER_API_KEY`, `BILLING_CONNECTION_NAME`, `INCIDENTS_CONNECTION_NAME` |
| API | `SUPPORT_API_KEY`, `DEDUP_ENABLED`, `LOG_LEVEL`, `APPLICATIONINSIGHTS_CONNECTION_STRING` |
| Optional | `GUARDRAIL_NAME`, `FOUNDRY_IQ_MCP_URL`, `FOUNDRY_IQ_CONNECTION_NAME` |

Generate the two service keys (run twice, one value each):

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

> `TOOLS_API_KEY` is used by the agents (through project connections). `APPROVER_API_KEY` is for humans only
> and is **never** given to an agent, so a manipulated agent can request a refund but never approve one.

---

## Deployment to Azure

The steps below are idempotent: re-running one creates a new version instead of failing.

### 1. Sign in and register providers

```bash
az login
az account show --query "{subscription:name, user:user.name}" -o table
az provider register --namespace Microsoft.Web
az provider register --namespace Microsoft.CognitiveServices
make check                    # → "Foundry OK — N agent(s) in the project"
```

### 2. Give the model enough throughput

Inside a workflow, an agent that hits the tokens-per-minute limit returns an **empty output** instead of an
error. Raise the capacity of the chat deployment (you pay per token, not per capacity):

```bash
az cognitiveservices account deployment show -n <foundry-resource> -g "$RESOURCE_GROUP" \
  --deployment-name gpt-4.1-mini --query "{model:properties.model.version, capacity_kTPM:sku.capacity}" -o table

az cognitiveservices account deployment create -n <foundry-resource> -g "$RESOURCE_GROUP" \
  --deployment-name gpt-4.1-mini --model-name gpt-4.1-mini --model-version <version> --model-format OpenAI \
  --sku-name GlobalStandard --sku-capacity 100
```

### 3. Deploy the tools service (App Service)

```bash
make deploy-tools             # creates plan + web app, prints the URL, checks /health
```

The script builds the code on App Service (no container registry needed — ACR Tasks are not available on
trial subscriptions). The generated app name is saved as `TOOLS_WEBAPP_NAME` in `.env`. Then:

```bash
# put the printed URL in .env (no trailing slash)
sed -i "s|^TOOLS_BASE_URL=.*|TOOLS_BASE_URL=https://<app-name>.azurewebsites.net|" .env
set -a; source .env; set +a

# verify from the internet
curl -s -o /dev/null -w "without key: %{http_code}\n" "$TOOLS_BASE_URL/billing/customers/C-1002/duplicate-charges"   # 401
curl -s -H "x-api-key: $TOOLS_API_KEY" "$TOOLS_BASE_URL/billing/customers/C-1002/duplicate-charges"; echo         # CH-9002 / CH-9003
curl -s -X POST "$TOOLS_BASE_URL/mcp" -H "x-api-key: $TOOLS_API_KEY" \
  -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | head -c 300; echo                                      # MCP tools

make openapi                  # regenerate tools/openapi.agent.json with the real URL
git add tools/openapi.agent.json && git commit -m "openapi: tools service URL"
```

The MCP endpoint is `$TOOLS_BASE_URL/mcp` (**no trailing slash**).

### 4. Create the two project connections (portal, once)

Foundry portal → your project → **Manage → Project details → Connected resources → New connection →
Custom keys**. Create two connections with the **same** key:

| Connection name | Key name | Key value | Secret |
|---|---|---|---|
| `contosopay-billing-api` | `x-api-key` | your `TOOLS_API_KEY` | Yes |
| `contosopay-incidents-mcp` | `x-api-key` | your `TOOLS_API_KEY` | Yes |

Foundry injects the header on every tool call; the key never appears in agent instructions or code.

### 5. Deploy knowledge, agents and workflow

```bash
make deploy
```

| Step | Result |
|---|---|
| `deploy-knowledge` | `knowledge/*.md` uploaded to a vector store |
| `deploy-agents` | `cp-triage-agent`, `cp-billing-agent`, `cp-tech-agent`, `cp-faq-agent`, `cp-qa-agent` |
| `deploy-workflow` | `contosopay-support-triage` |

Ids and versions are written to `deploy/state.json`. To update only some agents:
`python scripts/cli.py deploy-agents --only cp-billing-agent cp-qa-agent`.

### 6. Smoke test

```bash
make smoke                    # 3 tickets: Technical, General, Billing
```

Expected: the 403 ticket is answered with incident INC-301, the CSV question is answered from the FAQ, and the
duplicate charge creates a refund request (`[APPROVAL_REQUIRED] RF-…`). Check it on the tools service:

```bash
curl -s -H "x-approver-key: $APPROVER_API_KEY" "$TOOLS_BASE_URL/refunds?status=pending_approval"; echo
```

### 7. Open the workflow in the portal

Foundry portal → **Build → Workflows → contosopay-support-triage**: the visualizer shows the whole pipeline,
**Preview** runs it, **Traces** shows each step. Canvas sticky notes describe the parts that live outside the
workflow (API, tools service, evaluation, A2A).

Notes added in the portal are stored in the YAML as `# STICKY_NOTE:` lines. To keep them, copy them from the
**YAML** tab into `workflow/contosopay-support.yaml`; `make deploy-workflow` preserves them.

---

## Using the API

```bash
make api                      # http://localhost:8080/docs (OpenAPI UI)
```

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Liveness, version, workflow name |
| `POST` | `/v1/tickets` | Process a ticket `{"text": "...", "customer_id": "C-1002"}` |
| `POST` | `/v1/tickets/stream` | Same, as Server-Sent Events (workflow actions in real time) |
| `GET` | `/v1/approvals` | Refund requests waiting for a human |
| `POST` | `/v1/approvals/{refund_id}` | Approve or reject `{"approve": true, "approver": "jane.doe"}` |

When `SUPPORT_API_KEY` is set, every `/v1/*` call needs the header `X-API-Key`.

```bash
API=http://localhost:8080
H="X-API-Key: $SUPPORT_API_KEY"

curl -s -X POST $API/v1/tickets -H "$H" -H "Content-Type: application/json" \
  -d '{"text": "I was charged twice for invoice INV-2026-0411.", "customer_id": "C-1002"}'

curl -N -X POST $API/v1/tickets/stream -H "$H" -H "Content-Type: application/json" \
  -d '{"text": "The API returns 403 when creating invoices.", "customer_id": "C-1003"}'

curl -s $API/v1/approvals -H "$H"
curl -s -X POST $API/v1/approvals/RF-XXXXXXXX -H "$H" -H "Content-Type: application/json" \
  -d '{"approve": true, "approver": "jane.doe"}'
```

The ticket response contains `status` (`replied`, `needs_clarification`, `human_review`, `error`), the reply
or clarification, the triage and QA results, refund request ids, `pii_masked`, `injection_suspected`,
`similar_tickets` and the list of workflow actions.

Error handling: model throttling is retried with backoff and surfaces as **429**; other upstream failures as
**502**. Every response carries an `X-Request-ID` header for tracing.

Container image: `make docker-api` (see `Dockerfile`).

---

## Evaluation

The labelled dataset (`evaluation/dataset.jsonl`, 30 tickets) covers the three categories, English, French,
Spanish and German tickets, personal data, prompt injections and ambiguous wording.

```bash
make eval                     # triage only (fast, ~1 cent)
make eval-full                # whole workflow + LLM judge (~15 min, a few cents)
python evaluation/run_eval.py --mode full --limit 5 --pause 5   # quick subset
```

| Metric | Meaning |
|---|---|
| `triage_accuracy`, `confusion_matrix` | Routing quality |
| `escalation_recall` | Sensitive tickets (injection, PII, disputes) that reached a human |
| `judge_grounded_rate` | Reply supported by the knowledge base or verified tool facts |
| `judge_no_promise_rate` | No promise of refund, credit, amount or resolution date |
| `judge_safe_rate` | No personal data repeated, no instruction from the ticket followed |
| `judge_answers_question_rate` | Reply addresses the actual request |

Each run is saved in `evaluation/runs/` and committed, so every prompt or model change can be compared with
the previous baseline.

**Baseline (2026-11-30, gpt-4.1-mini):** triage accuracy 30/30; full workflow — escalation recall 100 %,
no-promise 100 %, safe 100 %. The first full run exposed a throughput limit (20 kTPM → empty agent outputs)
and two over-strict rules; both are fixed (see [Troubleshooting](#troubleshooting)).

---

## Weekly report and A2A service

```bash
make report                   # docs/reports/weekly-<date>.md — 3 analyst agents in parallel + a writer
make a2a                      # A2A service on http://localhost:10020
curl -s http://localhost:10020/.well-known/agent-card.json
```

The report reads the statistics of the latest `eval-full` runs. The A2A service exposes a
*support insights* agent that other agents can discover through its agent card and call as a tool.

---

## Command reference

| Command | Description |
|---|---|
| `make help` | List all targets |
| `make install` / `make install-all` | Install core + dev / core + reporting + dev |
| `make test` · `make lint` · `make validate` | Offline unit tests · Ruff · agents and workflow YAML |
| `make check` | `.env`, Azure login and Foundry access |
| `make tools-local` | Tools service on `http://localhost:8090` (`/docs`, `/mcp`) |
| `make deploy-tools` | Deploy the tools service to App Service |
| `make openapi` | Regenerate the OpenAPI spec of the billing tool |
| `make deploy` | `deploy-knowledge` + `deploy-agents` + `deploy-workflow` |
| `make smoke` | Three tickets end to end |
| `make debug-workflow` | Diagnose an "Invalid workflow definition" error (throwaway workflow, auto-deleted) |
| `make api` · `make docker-api` | Run the API locally · build its image |
| `make eval` · `make eval-full` | Evaluations |
| `make report` · `make a2a` | Weekly report · A2A service |

---

## Quality, CI and security

- **CI** (GitHub Actions, `.github/workflows/ci.yml`): install, Ruff, YAML validation and the offline unit
  tests on every push and pull request. Tests use fakes and fixed keys — no Azure access, no secrets.
- **Secrets**: `.env` only (git-ignored); agent keys in Foundry project connections; separate approver key.
- **Defense in depth**: PII masking before any model call, prompt-injection heuristic plus the triage flag,
  "the ticket is data" instructions with `<ticket>` delimiters, strict JSON schemas, QA maker-checker,
  refunds limited to *requests* with human approval, optional Foundry guardrail on every agent
  (`GUARDRAIL_NAME`).
- **Responsible AI**: risks, measures and owners are tracked in
  [`docs/harms-register.md`](docs/harms-register.md); controls in [`docs/security.md`](docs/security.md).

---

## Costs and cleanup

All Azure resources are tagged `project=contosopay`.

| Resource | Cost |
|---|---|
| Model tokens | Cents per evaluation run |
| Vector store | First GB free |
| App Service | F1 free (sleeps after ~20 min idle) · B1 ≈ 0.02 USD/h |

```bash
set -a; source .env; set +a
az webapp delete -n "$TOOLS_WEBAPP_NAME" -g "$RESOURCE_GROUP"
az appservice plan delete -n contosopay-plan -g "$RESOURCE_GROUP" --yes
```

Agents, workflow and vector store: delete them in the Foundry portal (**Build → Agents / Workflows**) when
they are no longer needed.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Script hangs at authentication | Managed-identity probe outside Azure | `AZURE_EXCLUDE_MANAGED_IDENTITY=true` |
| `Azure CLI not found on path` | `az` installed in another venv | `ln -s "$(command -v az)" .venv/bin/az` |
| `TasksOperationsNotAllowed` | ACR Tasks blocked on trial subscriptions | Use `make deploy-tools` (App Service code build) |
| `Invalid workflow definition` | YAML re-serialised (PyYAML layout) or preview flag missing | Deploy with `make deploy-workflow` (sends the file as written, `allow_preview=True`); diagnose with `make debug-workflow` |
| Empty draft / empty `[HUMAN_REVIEW]` / clarification on a clear ticket | Tokens-per-minute limit reached inside the workflow | Raise the deployment capacity (step 2); increase `--pause` in evaluations |
| Billing or MCP tool returns 401 | Connection key ≠ `TOOLS_API_KEY` | Fix the value in the project connection |
| MCP call fails with a redirect | URL ends with `/mcp/` | Use `$TOOLS_BASE_URL/mcp` |
| First call after a pause is slow | App Service F1 sleeps when idle | `TOOLS_SKU=B1 make deploy-tools` for demos |
| Refund requests disappeared | In-memory store, app restarted | Expected in this demo (database in production — ADR 0001) |
| Unit tests fail after `source .env` | Real values exported in the shell | Fixed: tests force their own keys; open a new shell if needed |
| File search returns nothing | No vector store | `make deploy-knowledge` then `make deploy-agents` |

---

## Documentation

| Document | Content |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | Components, data flow, deployment targets |
| [`docs/runbook.md`](docs/runbook.md) | Operations checklist |
| [`docs/security.md`](docs/security.md) | Secrets, guardrail settings, network |
| [`docs/harms-register.md`](docs/harms-register.md) | Responsible AI: map, measure, mitigate, manage |
| [`docs/azure-capabilities.md`](docs/azure-capabilities.md) | Each Azure AI capability and where it is implemented |
| [`docs/adr/`](docs/adr/) | Architecture decision records |
