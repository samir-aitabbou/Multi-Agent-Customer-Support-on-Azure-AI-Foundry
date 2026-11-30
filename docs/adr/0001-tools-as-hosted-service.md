# ADR 0001 — Business tools as a hosted service (OpenAPI + MCP)

**Status:** accepted · **Date:** 2026-11-30

## Context
The orchestration runs as a Foundry workflow so that it is visible and testable in the portal.
Agents inside a portal workflow run server-side: there is no client process to execute
function-calling tools. The development VM sits on a private network, unreachable from Azure.

## Decision
Expose billing operations as a REST API described by OpenAPI 3.0 (Foundry **OpenAPI tool**) and
incidents as an **MCP server** (streamable HTTP), in one small FastAPI service deployed to
**Azure Container Apps** (scale to zero). The OpenAPI spec is generated from the code
(`agent_openapi_spec`) so it never drifts. Agents authenticate with a key stored in Foundry
project connections; a separate approver key, never given to agents, protects refund decisions.

## Alternatives
- Azure Functions: free grant, but MCP streamable HTTP + ASGI lifespan is simpler and testable
  locally as a plain container. Kept as an option.
- Function tools executed by the API: rejected — the workflow could not be run from the portal.

## Consequences
- One extra deployable (tools service), ~free on Container Apps consumption; ACR Basic ~5 USD/month.
- Data store is in memory (demo); production → database behind the same `Store` interface.
