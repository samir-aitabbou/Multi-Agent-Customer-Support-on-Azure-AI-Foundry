# ADR 0002 — Agents and workflow as code; only validated workflow node kinds

**Status:** accepted · **Date:** 2026-11-30

## Context
Agents and workflows created by clicking in the portal cannot be reviewed, versioned or recreated.
During the AI-103 labs, workflow nodes created on the canvas sometimes ended up detached
(absent from the YAML), and the YAML schema is in preview.

## Decision
- Agents are declared in `agents/definitions/*.yaml` and deployed with `create_version`.
- The workflow YAML in `workflow/` is the source of truth, deployed as a `WorkflowAgentDefinition`.
  The portal visualizer is used to **view and test**, not to edit. If you edit in the portal, copy the
  YAML back into the repository.
- `validate_workflow` only accepts node kinds already validated in Foundry
  (`SetVariable`, `Foreach`, `InvokeAzureAgent`, `ConditionGroup`, `SendActivity`). Human approval and
  clarification are handled through status markers + the API instead of preview question/goto nodes.

## Consequences
Reproducible deployments (`make deploy`), reviewable diffs, CI validation. New node kinds require a
manual test in Foundry before being added to `SUPPORTED_KINDS`.
