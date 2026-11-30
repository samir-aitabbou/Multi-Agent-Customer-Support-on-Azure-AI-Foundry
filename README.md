# ContosoPay Support Platform

Multi-agent customer support on **Microsoft Foundry**: tickets are triaged, routed to specialised agents
grounded on documentation and business tools, checked by a QA agent, and every refund goes through
**human approval**. Built as an end-to-end, production-style capstone for the **AI-103** certification
(Azure AI Apps and Agents Developer).

```mermaid
flowchart TD
    C[Client / app] -->|POST /v1/tickets| API[Support API<br/>FastAPI · PII masking · dedup]
    API -->|Responses API + agent_reference| WF
    subgraph WF[Foundry workflow · contosopay-support-triage]
        T[Triage-Agent<br/>JSON schema] --> Q{confidence < 0.6?}
        Q -->|yes| CL[Ask for details]
        Q -->|no| R{category}
        R -->|Billing| B[Billing-Agent<br/>OpenAPI tool · file search]
        R -->|Technical| TE[Tech-Agent<br/>MCP incidents · file search · web]
        R -->|General| F[FAQ-Agent<br/>file search]
        B --> A{refund request?}
        A -->|yes| AP[APPROVAL_REQUIRED]
        B --> QA
        TE --> QA
        F --> QA
        QA[QA-Agent<br/>maker-checker] --> OK{approved?}
        OK -->|yes| RE[Reply]
        OK -->|no| HR[Human review]
    end
    B -.->|server-side calls| TS[Tools service<br/>Billing REST + Incidents MCP]
    TE -.-> TS
    H[Human approver] -->|POST /v1/approvals| API --> TS
    REP[Weekly report<br/>Agent Framework · Concurrent] -.-> A2A[Support-insights agent<br/>A2A service]
```

## What's inside

| Part | Path | Tech |
|---|---|---|
| Support API (reusable entry point) | `src/contosopay/api/` | FastAPI, SSE streaming, API key, request ids |
| Workflow (source of truth, visible in the portal) | `workflow/contosopay-support.yaml` | Foundry workflow, Power Fx |
| 5 agents as code | `agents/definitions/*.yaml` | Prompt agents, strict JSON schema outputs |
| Tools service | `tools/support_tools/` | FastAPI (OpenAPI tool) + FastMCP (MCP server) |
| Knowledge | `knowledge/` | Vector store / file search (optional Foundry IQ) |
| Evaluation | `evaluation/` | Labelled dataset (30 tickets), accuracy, LLM judge |
| Weekly report + A2A | `src/contosopay/reporting/` | Agent Framework (Concurrent), A2A protocol |
| Docs | `docs/` | Architecture, AI-103 concept map, security, harms register, runbook, ADRs |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[reporting,dev]"
cp .env.example .env          # then fill in your values
make test                     # offline unit tests
make validate                 # agents + workflow YAML
az login && make check        # Foundry access
```

Full deployment (tools service → knowledge → agents → workflow → smoke test) is described in
[`docs/runbook.md`](docs/runbook.md).

## API

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/tickets` | Process a ticket `{text, customer_id?}` |
| `POST` | `/v1/tickets/stream` | Same, as Server-Sent Events (workflow actions live) |
| `GET` | `/v1/approvals` | Refund requests waiting for a human |
| `POST` | `/v1/approvals/{refund_id}` | Approve / reject `{approve, approver}` |
| `GET` | `/health` | Liveness |

## Status

| Area | Tested offline (CI) | Needs your Azure environment |
|---|---|---|
| Tools service, MCP, OpenAPI spec | ✅ | deployment to Container Apps |
| API, PII, dedup, retry, approvals | ✅ (fakes) | real workflow calls |
| Agent definitions + workflow YAML | ✅ structure | deployment + `make smoke` |
| Evaluation metrics | ✅ | `make eval`, `make eval-full` |
| Report / A2A | ✅ construction | real model calls |

See [`docs/concepts-ai103.md`](docs/concepts-ai103.md) for where each AI-103 concept is used.
