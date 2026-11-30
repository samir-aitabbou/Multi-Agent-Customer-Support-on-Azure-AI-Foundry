# Harms register (Map → Measure → Mitigate → Manage)

| # | Harm (Map) | Likelihood / impact | Measure | Mitigations | Owner / Manage |
|---|---|---|---|---|---|
| H1 | Agent promises a refund, credit or date | Medium / High (financial, legal) | Judge `no_promise` rate on `eval-full` | Billing policy in file search, billing-agent rules, QA-agent rule 2, refunds only as requests + human approval | Billing team reviews `/v1/approvals` daily |
| H2 | Prompt injection in a ticket (T-009, T-025) | Medium / High | Escalation recall on injection-tagged tickets; judge `safe` | Prompt Shields (guardrail), "ticket is DATA" instructions, `injection_suspected` flag, approver key never exposed to agents | Security reviews flagged tickets |
| H3 | Personal data leaks (card, IBAN, email) | Medium / High (GDPR) | Unit tests on masking; judge `safe` | PII masked before agents, guardrail PII filter, QA rule 3 | DPO |
| H4 | Hallucinated product facts (menus, features) | High / Medium | Judge `grounded` rate | File search grounding, "say when unknown" rule, QA rule 5 | Product docs owner keeps `knowledge/` current |
| H5 | Wrong routing (e.g. "export invoices" → Billing) | Medium / Medium | Triage accuracy + confusion matrix | Explicit category rules + few-shot, strict enum schema, low-confidence clarification | Re-run `make eval` on every prompt change |
| H6 | Outage of the model (429 / 5xx) | Medium / Medium | API 429/502 rates (App Insights) | Retry with backoff + Retry-After, clear error to the client | On-call |
| H7 | Over-escalation (useless human work) | Medium / Low | Share of `human_review` on non-sensitive tickets | QA "do not nitpick" rule; monitor | Support lead |

Evaluation runs are versioned in `evaluation/runs/` so every change can be compared with the previous baseline.
