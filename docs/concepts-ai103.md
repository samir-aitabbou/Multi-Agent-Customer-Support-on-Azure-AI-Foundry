# AI-103 concepts → where they live in the project

| AI-103 area | Concept | Where | Notes |
|---|---|---|---|
| Plan & manage | Foundry resource, project, deployments, quotas (TPM) | `.env`, `docs/runbook.md` | 429 handled by `foundry.with_retry` (backoff + Retry-After) |
| | Guardrails (content filters, Prompt Shields, PII, blocklists) | `docs/security.md`, `GUARDRAIL_NAME` → `rai_config` on every agent | Local PII masking + injection heuristic as defense in depth (`pii.py`) |
| | Responsible AI (Map → Measure → Mitigate → Manage) | `docs/harms-register.md`, `evaluation/` | Measured with labelled dataset + LLM judge |
| | Evaluation | `evaluation/run_eval.py`, `contosopay/evaluation.py` | Triage accuracy, confusion matrix, escalation recall, judge rates |
| Generative AI apps | Responses API (stateful conversations, streaming) | `workflow_client.py`, `/v1/tickets/stream` | Workflow invoked with `agent_reference` |
| | Prompt engineering (persona, rules, few-shot, delimiters) | `agents/definitions/*.yaml` | `<ticket>` delimiters, few-shot in triage |
| | Structured outputs (strict JSON schema) | triage, billing, tech, faq, qa agents | Drives Power Fx routing |
| | RAG (manual: embeddings + cosine) | `dedup.py` | Duplicate-ticket detection |
| | RAG (managed: file search / vector store) | `knowledge/`, `make deploy-knowledge` | Billing, Tech, FAQ agents |
| | Built-in tools (file search, web search) | agent definitions | Web search limited to public standards |
| | Fine-tuning | — | Deliberately excluded (cost); prompt + structured output reach the target accuracy |
| Agents | Prompt agents + versions (agents as code) | `agents/`, `deploy.py` | `create_version`, ids in `deploy/state.json` |
| | Custom tools: OpenAPI | Billing API spec generated from code (`tools/openapi.agent.json`) | Auth via project connection (key never in prompts) |
| | Custom tools: function calling (client-side) | Agent Framework `get_support_stats` tool (A2A agent) | Workflow tools must be server-side (see ADR 0001) |
| | MCP: remote server + MCPTool | Incidents MCP (`tools/support_tools/app.py`) → Tech-Agent | Same key via connection |
| | Approval / human-in-the-loop | Refund requests → `/v1/approvals` (approver key) | Agents can only *request* refunds |
| | Foundry IQ (knowledge base) | Optional `FOUNDRY_IQ_MCP_URL` on Tech-Agent | MCP endpoint `…/knowledgebases/<kb>/mcp` |
| | Workflows (YAML, Power Fx, For each, If/Else, variables) | `workflow/contosopay-support.yaml` | Visible in the portal visualizer |
| | Orchestration: sequential / handoff / maker-checker | Workflow: triage → specialist → QA | QA approves or sends to human review |
| | Orchestration: concurrent | `reporting/weekly.py` (3 analysts in parallel) | Agent Framework `ConcurrentBuilder` |
| | Agent Framework (tools, sessions) | `reporting/` | |
| | A2A (Agent Card, skills, executor, server) | `reporting/a2a_server.py` | `/.well-known/agent-card.json` |
| | Web IQ, Microsoft 365 / Teams publishing | — | Not available on a trial subscription; the stable agent endpoint + API play that role |
| Language (in progress) | Language detection, PII, translation, speech | triage `language` field; next iterations | Azure Language PII can replace the regex layer |
