"""Infrastructure-as-code for Foundry: knowledge (vector store), agents and workflow.

Everything is declared in the repository (agents/definitions/*.yaml, workflow/*.yaml, knowledge/)
and pushed to Foundry by these functions → reproducible, reviewable, versioned.
Deployment ids (vector store, agent versions) are written to deploy/state.json for traceability.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .config import PROJECT_ROOT, Settings

log = logging.getLogger(__name__)

AGENTS_DIR = PROJECT_ROOT / "agents" / "definitions"
WORKFLOW_FILE = PROJECT_ROOT / "workflow" / "contosopay-support.yaml"
KNOWLEDGE_DIR = PROJECT_ROOT / "knowledge"
STATE_FILE = PROJECT_ROOT / "deploy" / "state.json"

# Workflow node kinds validated against Foundry (lab ContosoPay v5). Anything else is rejected
# by validate_workflow so that an untested construct never reaches production silently.
SUPPORTED_KINDS = {"SetVariable", "Foreach", "InvokeAzureAgent", "ConditionGroup", "SendActivity"}
KNOWN_TOOL_TYPES = {"file_search", "web_search", "code_interpreter", "openapi_billing", "mcp_incidents", "foundry_iq"}
_VAR = re.compile(r"\$\{([A-Z0-9_]+)\}")


# ── State ────────────────────────────────────────────────────────────
def load_state(path: Path = STATE_FILE) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def save_state(state: dict, path: Path = STATE_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


# ── Templating ───────────────────────────────────────────────────────
def substitute(text: str, settings: Settings) -> str:
    """Replace ${VAR} with settings / environment values (fails loudly if missing)."""

    def repl(m: re.Match) -> str:
        key = m.group(1)
        value = getattr(settings, key.lower(), None) or os.getenv(key)
        if not value:
            raise RuntimeError(f"Unresolved variable ${{{key}}} (set it in .env)")
        return str(value)

    return _VAR.sub(repl, text)


# ── Agent definitions ────────────────────────────────────────────────
@dataclass
class AgentSpec:
    name: str
    model: str
    instructions: str
    description: str
    temperature: float | None
    output_schema: dict | None
    tools: list[dict]


def load_agent_specs(settings: Settings, directory: Path = AGENTS_DIR) -> list[AgentSpec]:
    specs = []
    for path in sorted(directory.glob("*.yaml")):
        raw = yaml.safe_load(substitute(path.read_text(encoding="utf-8"), settings))
        unknown = {t["type"] for t in raw.get("tools", [])} - KNOWN_TOOL_TYPES
        if unknown:
            raise ValueError(f"{path.name}: unknown tool types {unknown}")
        specs.append(
            AgentSpec(
                name=raw["name"],
                model=raw["model"],
                instructions=raw["instructions"],
                description=raw.get("description", ""),
                temperature=raw.get("temperature"),
                output_schema=raw.get("output_schema"),
                tools=raw.get("tools", []),
            )
        )
    return specs


def build_tools(spec: AgentSpec, settings: Settings, state: dict) -> list[Any]:
    from azure.ai.projects import models as m

    tools: list[Any] = []
    for t in spec.tools:
        kind = t["type"]
        if kind == "file_search":
            vs = state.get("vector_store_id")
            if not vs:
                raise RuntimeError("No vector store yet: run `make deploy-knowledge` first")
            tools.append(m.FileSearchTool(vector_store_ids=[vs]))
        elif kind == "web_search":
            tools.append(m.WebSearchTool())
        elif kind == "code_interpreter":
            tools.append(m.CodeInterpreterTool())
        elif kind == "openapi_billing":
            settings.require("tools_base_url", "billing_connection_name")
            from support_tools.app import agent_openapi_spec, create_app

            spec_json = agent_openapi_spec(create_app(), settings.tools_base_url)
            tools.append(
                m.OpenApiTool(
                    openapi=m.OpenApiFunctionDefinition(
                        name="contosopay_billing",
                        description="ContosoPay Billing API: invoices, charges, duplicate charges, refund requests.",
                        spec=spec_json,
                        auth=m.OpenApiProjectConnectionAuthDetails(
                            security_scheme=m.OpenApiProjectConnectionSecurityScheme(
                                project_connection_id=settings.billing_connection_name
                            )
                        ),
                    )
                )
            )
        elif kind == "mcp_incidents":
            settings.require("tools_base_url", "incidents_connection_name")
            tools.append(
                m.MCPTool(
                    server_label="contosopay_incidents",
                    server_url=settings.tools_base_url.rstrip("/") + "/mcp",
                    require_approval="never",  # read-only tools
                    project_connection_id=settings.incidents_connection_name,
                )
            )
        elif kind == "foundry_iq":
            if not settings.foundry_iq_mcp_url:
                log.info("%s: FOUNDRY_IQ_MCP_URL not set → Foundry IQ tool skipped", spec.name)
                continue
            tools.append(
                m.MCPTool(
                    server_label="contosopay_kb",
                    server_url=settings.foundry_iq_mcp_url,
                    require_approval="never",
                    project_connection_id=settings.foundry_iq_connection_name or None,
                )
            )
    return tools


def build_definition(spec: AgentSpec, settings: Settings, state: dict):
    from azure.ai.projects import models as m

    kwargs: dict[str, Any] = {
        "model": spec.model,
        "instructions": spec.instructions,
        "tools": build_tools(spec, settings, state),
    }
    if spec.temperature is not None:
        kwargs["temperature"] = spec.temperature
    if spec.output_schema:
        kwargs["text"] = m.PromptAgentDefinitionTextOptions(
            format=m.TextResponseFormatJsonSchema(
                name=spec.output_schema["name"], schema=spec.output_schema["schema"], strict=True
            )
        )
    if os.getenv("GUARDRAIL_NAME"):
        kwargs["rai_config"] = m.RaiConfig(rai_policy_name=os.environ["GUARDRAIL_NAME"])
    return m.PromptAgentDefinition(**kwargs)


def deploy_agents(project, settings: Settings, only: set[str] | None = None) -> dict:
    state = load_state()
    versions = state.setdefault("agents", {})
    for spec in load_agent_specs(settings):
        if only and spec.name not in only:
            continue
        agent = project.agents.create_version(
            agent_name=spec.name, definition=build_definition(spec, settings, state), description=spec.description
        )
        versions[spec.name] = agent.version
        log.info("Agent %s → version %s", spec.name, agent.version)
    save_state(state)
    return versions


# ── Knowledge (vector store for file_search) ─────────────────────────
def deploy_knowledge(openai_client, name: str = "contosopay-knowledge") -> str:
    state = load_state()
    files = sorted(KNOWLEDGE_DIR.glob("*.md"))
    vs = openai_client.vector_stores.create(name=name)
    handles = [open(p, "rb") for p in files]  # noqa: SIM115 — closed below
    try:
        batch = openai_client.vector_stores.file_batches.upload_and_poll(vector_store_id=vs.id, files=handles)
    finally:
        for h in handles:
            h.close()
    if batch.file_counts.failed:
        raise RuntimeError(f"{batch.file_counts.failed} knowledge file(s) failed to index")
    old = state.get("vector_store_id")
    state["vector_store_id"] = vs.id
    state["knowledge_files"] = [p.name for p in files]
    save_state(state)
    if old and old != vs.id:
        try:
            openai_client.vector_stores.delete(old)
        except Exception as exc:  # cleanup is best effort
            log.warning("Could not delete previous vector store %s: %s", old, exc)
    return vs.id


# ── Workflow ─────────────────────────────────────────────────────────
def _walk_actions(actions: list[dict]):
    for action in actions or []:
        yield action
        yield from _walk_actions(action.get("actions", []))
        yield from _walk_actions(action.get("elseActions", []))
        for cond in action.get("conditions", []) or []:
            yield from _walk_actions(cond.get("actions", []))


def validate_workflow(text: str, agent_names: set[str]) -> dict:
    doc = yaml.safe_load(text)
    if doc.get("kind") != "workflow":
        raise ValueError("Root kind must be 'workflow'")
    actions = list(_walk_actions(doc["trigger"]["actions"]))
    ids = [a["id"] for a in actions]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate node ids in workflow")
    for a in actions:
        if a["kind"] not in SUPPORTED_KINDS:
            raise ValueError(f"Node {a['id']}: kind {a['kind']} is not validated")
        if a["kind"] == "InvokeAzureAgent" and a["agent"]["name"] not in agent_names:
            raise ValueError(f"Node {a['id']}: unknown agent {a['agent']['name']}")
    return doc


def _is_dev_comment(line: str) -> bool:
    stripped = line.lstrip()
    return stripped.startswith("#") and not stripped.startswith(("# STICKY_NOTE", "# Sticky Notes"))


def render_workflow(text: str, name: str) -> str:
    """YAML sent to Foundry: the source file as written (NOT re-dumped by PyYAML — the service rejects
    PyYAML's indentless lists / quoting with "Invalid workflow definition"), without comment lines,
    with the root `name:` set to the deployed workflow name. Canvas notes (`# STICKY_NOTE: {...}` lines,
    stored as comments by the portal) are kept so a redeploy never erases them."""
    lines = [ln for ln in text.splitlines() if not _is_dev_comment(ln)]
    out = "\n".join(lines).strip() + "\n"
    out, n = re.subn(r"(?m)^name:.*$", f"name: {name}", out)
    if n != 1:
        raise ValueError("workflow YAML must have exactly one root `name:` line")
    yaml.safe_load(out)  # still valid YAML
    return out


def deploy_workflow(project, settings: Settings) -> str:
    from azure.ai.projects import models as m

    text = WORKFLOW_FILE.read_text(encoding="utf-8")
    names = {s.name for s in load_agent_specs(settings)}
    validate_workflow(text, names)
    workflow = project.agents.create_version(
        agent_name=settings.workflow_name,
        definition=m.WorkflowAgentDefinition(workflow=render_workflow(text, settings.workflow_name)),
        description="ContosoPay support triage workflow (deployed from workflow/contosopay-support.yaml)",
    )
    state = load_state()
    state["workflow"] = {"name": settings.workflow_name, "version": workflow.version}
    save_state(state)
    return workflow.version
