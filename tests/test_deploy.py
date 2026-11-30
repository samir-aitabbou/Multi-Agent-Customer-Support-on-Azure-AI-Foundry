import copy

import pytest
import yaml

from contosopay import deploy

STATE = {"vector_store_id": "vs_test"}


def test_all_agents_load(settings):
    names = {s.name for s in deploy.load_agent_specs(settings)}
    assert names == {"cp-triage-agent", "cp-billing-agent", "cp-tech-agent", "cp-faq-agent", "cp-qa-agent"}


def test_unresolved_variable_fails(settings, monkeypatch):
    monkeypatch.delenv("TRIAGE_MODEL", raising=False)  # the real .env may be exported in the shell
    settings.triage_model = ""
    with pytest.raises(RuntimeError, match="TRIAGE_MODEL"):
        deploy.load_agent_specs(settings)


def test_structured_outputs_are_strict(settings):
    for spec in deploy.load_agent_specs(settings):
        if spec.output_schema:
            schema = spec.output_schema["schema"]
            assert schema["additionalProperties"] is False
            assert set(schema["required"]) == set(schema["properties"]), spec.name


def test_build_definitions_offline(settings):
    from azure.ai.projects import models as m

    specs = {s.name: s for s in deploy.load_agent_specs(settings)}
    billing = deploy.build_definition(specs["cp-billing-agent"], settings, STATE)
    kinds = [type(t).__name__ for t in billing.tools]
    assert kinds == ["OpenApiTool", "FileSearchTool"]
    openapi = billing.tools[0].openapi
    assert openapi.auth.security_scheme.project_connection_id == "billing-conn"
    assert openapi.spec["servers"] == [{"url": "https://tools.example.io"}]
    assert isinstance(billing.text.format, m.TextResponseFormatJsonSchema) and billing.text.format.strict

    tech = deploy.build_definition(specs["cp-tech-agent"], settings, STATE)
    mcp = tech.tools[0]
    assert type(mcp).__name__ == "MCPTool" and mcp.server_url == "https://tools.example.io/mcp"
    assert mcp.project_connection_id == "incidents-conn"
    # Foundry IQ not configured → skipped
    assert [type(t).__name__ for t in tech.tools] == ["MCPTool", "FileSearchTool", "WebSearchTool"]


def test_foundry_iq_added_when_configured(settings):
    settings.foundry_iq_mcp_url = "https://search.example.net/knowledgebases/kb/mcp?api-version=2026-08-01-preview"
    spec = next(s for s in deploy.load_agent_specs(settings) if s.name == "cp-tech-agent")
    tools = deploy.build_tools(spec, settings, STATE)
    assert tools[-1].server_label == "contosopay_kb"


def test_file_search_needs_vector_store(settings):
    spec = next(s for s in deploy.load_agent_specs(settings) if s.name == "cp-faq-agent")
    with pytest.raises(RuntimeError, match="deploy-knowledge"):
        deploy.build_tools(spec, settings, {})


def test_workflow_is_valid_and_references_known_agents(settings):
    names = {s.name for s in deploy.load_agent_specs(settings)}
    doc = deploy.validate_workflow(deploy.WORKFLOW_FILE.read_text(), names)
    invoked = {
        a["agent"]["name"] for a in deploy._walk_actions(doc["trigger"]["actions"]) if a["kind"] == "InvokeAzureAgent"
    }
    assert invoked == names


def test_workflow_rejects_unvalidated_kind_and_unknown_agent(settings):
    names = {s.name for s in deploy.load_agent_specs(settings)}
    doc = yaml.safe_load(deploy.WORKFLOW_FILE.read_text())
    bad = copy.deepcopy(doc)
    bad["trigger"]["actions"].append({"kind": "GotoAction", "id": "x"})
    with pytest.raises(ValueError, match="not validated"):
        deploy.validate_workflow(yaml.safe_dump(bad), names)
    with pytest.raises(ValueError, match="unknown agent"):
        deploy.validate_workflow(deploy.WORKFLOW_FILE.read_text(), names - {"cp-qa-agent"})


def test_workflow_markers_match_parser():
    from contosopay.workflow_client import MARKERS

    text = deploy.WORKFLOW_FILE.read_text()
    for marker in MARKERS:
        assert marker in text


class FakeAgents:
    def __init__(self):
        self.created = []

    def create_version(self, agent_name, *, definition, description=None):
        self.created.append((agent_name, definition))
        from types import SimpleNamespace

        return SimpleNamespace(version=str(len(self.created)))


def test_deploy_agents_and_workflow_write_state(settings, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from azure.ai.projects import models as m

    state_file = tmp_path / "state.json"
    monkeypatch.setattr(deploy, "STATE_FILE", state_file)
    monkeypatch.setattr(deploy, "load_state", lambda path=state_file: dict(STATE))
    saved = {}
    monkeypatch.setattr(deploy, "save_state", lambda state, path=state_file: saved.update(state))
    project = SimpleNamespace(agents=FakeAgents())
    versions = deploy.deploy_agents(project, settings)
    assert set(versions) == {"cp-triage-agent", "cp-billing-agent", "cp-tech-agent", "cp-faq-agent", "cp-qa-agent"}
    deploy.deploy_workflow(project, settings)
    name, definition = project.agents.created[-1]
    assert name == "contosopay-support-triage" and isinstance(definition, m.WorkflowAgentDefinition)
    assert yaml.safe_load(definition.workflow)["kind"] == "workflow"
    assert saved["workflow"]["name"] == "contosopay-support-triage"


def test_render_workflow_keeps_source_layout():
    text = deploy.WORKFLOW_FILE.read_text()
    out = deploy.render_workflow(text, "my-wf")
    assert "\nname: my-wf\n" in out
    comments = [ln for ln in out.splitlines() if ln.lstrip().startswith("#")]
    assert comments and all(c.startswith(("# STICKY_NOTE", "# Sticky Notes")) for c in comments)
    assert "    - kind: SetVariable" in out  # indented lists kept (as in portal-exported YAML)
    assert yaml.safe_load(out)["trigger"]["kind"] == "OnConversationStart"
