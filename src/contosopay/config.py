"""Typed settings loaded from environment variables / .env (see .env.example)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    # Foundry
    foundry_project_endpoint: str = Field(default="", description="Foundry project endpoint")
    triage_model: str = "gpt-4.1-mini"
    agent_model: str = "gpt-4.1-mini"
    embedding_model: str = "text-embedding-3-small"
    workflow_name: str = "contosopay-support-triage"
    azure_exclude_managed_identity: bool = True

    # Tools service
    tools_base_url: str = ""
    tools_api_key: str = ""
    approver_api_key: str = ""
    billing_connection_name: str = "contosopay-billing-api"
    incidents_connection_name: str = "contosopay-incidents-mcp"

    # Optional Foundry IQ (knowledge base MCP endpoint)
    foundry_iq_mcp_url: str = ""
    foundry_iq_connection_name: str = ""

    # Optional: resource-level OpenAI endpoint for embeddings (https://<res>.openai.azure.com/openai/v1/)
    azure_openai_endpoint: str = ""

    # API
    api_port: int = 8080
    support_api_key: str = ""  # if set, clients must send X-API-Key
    dedup_enabled: bool = True
    log_level: str = "INFO"
    applicationinsights_connection_string: str = ""

    # Resilience
    max_retries: int = 4
    retry_base_delay: float = 1.0

    # Reporting (A2A)
    report_a2a_host: str = "localhost"
    report_a2a_port: int = 10020

    def require(self, *names: str) -> None:
        missing = [n for n in names if not getattr(self, n)]
        if missing:
            raise RuntimeError(f"Missing settings: {', '.join(n.upper() for n in missing)} (see .env.example)")


@lru_cache
def get_settings() -> Settings:
    return Settings()
