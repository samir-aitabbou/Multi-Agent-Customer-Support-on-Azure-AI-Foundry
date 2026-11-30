# Security

## Secrets
- `.env` is local and ignored by git; `.env.example` (committed) documents every variable without values.
- Keys used by agents (`TOOLS_API_KEY`) live in **Foundry project connections**, never in instructions or code.
- The **approver key** (`APPROVER_API_KEY`) is only known by the API / humans: an agent cannot approve a refund
  even if it is manipulated.
- In Azure, the API uses a **managed identity** (`AZURE_EXCLUDE_MANAGED_IDENTITY=false`) with the
  **Azure AI User** role on the Foundry project — no keys for Foundry access.

## Guardrail (Foundry)
Create one guardrail in the portal (Guardrails → Create) and set `GUARDRAIL_NAME` in `.env`; `make deploy-agents`
then attaches it to every agent (`rai_config`). Recommended settings:

| Control | Setting |
|---|---|
| Prompt Shields — jailbreak (user input) | Annotate and block |
| Prompt Shields — indirect attacks (documents / tool output) | Annotate and block |
| Content filters (hate, sexual, violence, self-harm) | Medium threshold, input + output |
| PII (output) | Block card numbers, IBAN, credentials |
| Blocklist (output) | "refund guaranteed", "we will refund", "remboursement garanti" |

## Defense in depth (code)
- PII masking before any agent call (`pii.py`), unit tested.
- Injection heuristic flag (`looks_like_injection`) + `injection_suspected` from triage → visible in API output.
- Input validation (length, customer id pattern), API key on the API, request ids for tracing.
- Tools service: constant-time key comparison, separate approver key, idempotent refund requests.

## Network (production)
Restrict the tools service ingress to Foundry outbound IPs or use private networking; rotate keys
(two keys pattern) — see `docs/runbook.md`.
