# Runbook

## 0. Prerequisites
- Python 3.12, Azure CLI (`az login`), a Foundry project with `gpt-4.1-mini` and `text-embedding-3-small`.
- `cp .env.example .env` and fill it in. Generate keys:
  `python -c "import secrets;print(secrets.token_urlsafe(32))"` (once for `TOOLS_API_KEY`, once for `APPROVER_API_KEY`).

## 1. Local checks (no Azure)
```bash
pip install -e ".[reporting,dev]"
make test lint validate
make tools-local      # http://localhost:8090/docs  (Billing API) — MCP on /mcp
make api              # http://localhost:8080/docs
```

## 2. Deploy the tools service (Azure App Service, Linux Python)
```bash
make deploy-tools     # prints the public URL → put it in TOOLS_BASE_URL
make openapi          # regenerates tools/openapi.agent.json with the real URL (commit it)
```
Code deployment built by App Service (Oryx): no container registry needed (ACR Tasks are blocked on
trial subscriptions). MCP endpoint: `$TOOLS_BASE_URL/mcp` (no trailing slash). F1 sleeps after ~20 min idle:
the first call after a pause can be slow — use `TOOLS_SKU=B1` for demos.

## 3. Create the two project connections (portal, once)
Foundry → project → **Management center / Manage → Connected resources → New connection → Custom keys**:

| Connection name | Key | Value |
|---|---|---|
| `contosopay-billing-api` | `x-api-key` | your `TOOLS_API_KEY` |
| `contosopay-incidents-mcp` | `x-api-key` | your `TOOLS_API_KEY` |

(Names must match `BILLING_CONNECTION_NAME` / `INCIDENTS_CONNECTION_NAME`.)

## 4. Deploy knowledge, agents, workflow
```bash
make check
make deploy           # deploy-knowledge + deploy-agents + deploy-workflow → ids in deploy/state.json
make smoke            # 3 tickets end to end
```
Open **Build → Workflows → contosopay-support-triage** in the portal to see the whole pipeline in the
visualizer and test it with **Preview**. Recommended: add canvas **notes** pointing to the API, the
evaluation and the A2A service (they live outside the workflow).

**First deployment check:** if `make smoke` returns `status: unknown`, open the workflow in the portal and
check the first node (`=[System.LastMessage.Text]`). If the expression is rejected, replace it with the
expression the portal suggests for the last user message, copy the YAML back into
`workflow/contosopay-support.yaml` and redeploy.

## 5. Evaluate
```bash
make eval             # triage accuracy (cheap)
make eval-full        # full workflow + LLM judge
```
Results are saved in `evaluation/runs/` — commit them to keep the history.

## 6. Report and A2A
```bash
make report           # docs/reports/weekly-<date>.md (Concurrent orchestration)
make a2a              # http://localhost:10020/.well-known/agent-card.json
```

## Troubleshooting
| Symptom | Cause | Fix |
|---|---|---|
| Script hangs at authentication | Managed-identity probe outside Azure | `AZURE_EXCLUDE_MANAGED_IDENTITY=true` |
| `Azure CLI not found on path` | `az` installed in another venv | `ln -s <path>/az .venv/bin/az` |
| HTTP 429 | TPM quota | Automatic retry; raise TPM on the deployment; `--pause` in eval |
| Billing tool 401 | Connection key ≠ `TOOLS_API_KEY` | Fix the connection value |
| File search empty | No vector store | `make deploy-knowledge` then `make deploy-agents` |

## Costs & cleanup
All resources are tagged `project=contosopay`. Costs: model tokens (cents per run), vector store storage
(first GB free), App Service F1 (free) or B1 (~0.02 USD/h), optional AI Search (Serverless).
```bash
az webapp delete -n $TOOLS_WEBAPP_NAME -g $RESOURCE_GROUP
az appservice plan delete -n contosopay-plan -g $RESOURCE_GROUP --yes
```
Agents / workflow: delete them in the portal (Build → Agents / Workflows) when no longer needed.
