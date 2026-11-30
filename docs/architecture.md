# Architecture

## Components

| Component | Runs on | Responsibility |
|---|---|---|
| Support API (`contosopay.api`) | Container (Azure Container Apps / App Service) | Entry point: validation, PII masking, duplicate detection, workflow invocation, approvals |
| Foundry workflow `contosopay-support-triage` | Foundry Agent Service | Orchestration: triage → routing → specialist → QA → reply |
| 5 prompt agents | Foundry Agent Service | Triage, Billing, Tech, FAQ, QA |
| Tools service (`support_tools`) | Azure App Service (Linux, Python) | Billing REST API (OpenAPI tool) + Incidents MCP server |
| Vector store | Foundry | Documentation for file search |
| Support-insights agent | Container | Agent Framework agent exposed with A2A |

## Request flow

1. `POST /v1/tickets` → Pydantic validation (length, customer id format).
2. PII masking (card, IBAN, email, phone) and injection heuristic flag.
3. Duplicate detection: embedding of the masked ticket compared (cosine) to recent tickets.
4. Workflow run (Responses API, `agent_reference`, streaming) with retry on 429.
5. Workflow: triage (strict JSON) → low confidence? ask details → route by category →
   specialist agent with tools → QA agent → `[REPLY]` or `[HUMAN_REVIEW]`; refunds emit `[APPROVAL_REQUIRED]`.
6. The API parses the de-duplicated messages into a typed `TicketResult` and returns it.

## Why tools are a separate service
Workflow agents run **server-side**: client-side function tools cannot be executed inside a portal
workflow. Business tools are therefore exposed as an **OpenAPI tool** and an **MCP server** reachable
by Azure. See [ADR 0001](adr/0001-tools-as-hosted-service.md).

## Status markers (workflow → API contract)
| Marker | Meaning |
|---|---|
| `[CLARIFICATION_NEEDED] …` | Triage confidence < 0.6 |
| `[APPROVAL_REQUIRED] <refund_id>` | Billing agent created a refund request |
| `[ESCALATED] …` | Billing agent asked for the billing team |
| `[HUMAN_REVIEW] <issues>` | QA rejected the draft |
| `[REPLY] <text>` | Approved reply for the customer |

Changing a marker requires changing `workflow_client.MARKERS` — a unit test checks both stay aligned.
