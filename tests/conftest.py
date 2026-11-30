import os

import pytest

# Deterministic, offline test environment (never reads the developer's real .env values for secrets)
os.environ.setdefault("TOOLS_API_KEY", "test-agent-key")
os.environ.setdefault("APPROVER_API_KEY", "test-approver-key")


@pytest.fixture
def settings():
    from contosopay.config import Settings

    return Settings(
        _env_file=None,
        foundry_project_endpoint="https://example.services.ai.azure.com/api/projects/p",
        triage_model="gpt-4.1-mini",
        agent_model="gpt-4.1-mini",
        tools_base_url="https://tools.example.io",
        billing_connection_name="billing-conn",
        incidents_connection_name="incidents-conn",
        workflow_name="contosopay-support-triage",
    )


@pytest.fixture
def store():
    from support_tools.store import Store

    return Store.from_dir()


@pytest.fixture
def tools_client(store):
    from fastapi.testclient import TestClient
    from support_tools.app import create_app

    with TestClient(create_app(store)) as client:
        yield client


AGENT = {"x-api-key": "test-agent-key"}
APPROVER = {"x-approver-key": "test-approver-key"}
