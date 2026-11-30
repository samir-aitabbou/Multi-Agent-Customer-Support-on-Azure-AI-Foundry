"""Support tools service.

- `/billing/...`  REST endpoints → exposed to Billing-Agent as an **OpenAPI tool** (server-side calls).
- `/mcp`          Incidents **MCP server** (FastMCP, streamable HTTP) → Tech-Agent MCPTool.
- `/refunds/{id}/decision` → human approval only (separate approver key, NOT in the OpenAPI spec given to agents).

Run locally:  uvicorn support_tools.app:app --port 8090   (from the tools/ directory or with PYTHONPATH=tools)
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import re

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastmcp import FastMCP
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

from .store import Store

log = logging.getLogger("support_tools")

AGENT_TAG = "agent"  # operations tagged "agent" are published in the OpenAPI tool spec


# ── Auth ───────────────────────────────────────────────────────────────
def _check(expected_env: str, provided: str | None) -> None:
    expected = os.getenv(expected_env)
    if not expected:
        raise HTTPException(status_code=503, detail=f"{expected_env} not configured")
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid API key")


def require_agent_key(x_api_key: str | None = Header(default=None)) -> None:
    _check("TOOLS_API_KEY", x_api_key)


def require_approver_key(x_approver_key: str | None = Header(default=None)) -> None:
    _check("APPROVER_API_KEY", x_approver_key)


# ── Schemas (simple types only → OpenAPI 3.0 compatible for Foundry) ──
class Invoice(BaseModel):
    invoice_id: str
    customer_id: str
    amount: float
    currency: str
    status: str
    issued: str


class Charge(BaseModel):
    charge_id: str
    customer_id: str
    invoice_id: str
    amount: float
    date: str


class DuplicateGroup(BaseModel):
    invoice_id: str
    amount: float
    charge_ids: list[str]


class DuplicateReport(BaseModel):
    customer_id: str
    duplicates_found: bool
    groups: list[DuplicateGroup]


class RefundRequestIn(BaseModel):
    customer_id: str = Field(description="Customer id, e.g. C-1002")
    charge_id: str = Field(description="Id of the duplicate charge to refund, e.g. CH-9003")
    reason: str = Field(description="Short reason, e.g. 'duplicate charge for INV-2026-0411'")


class Refund(BaseModel):
    refund_id: str
    customer_id: str
    charge_id: str
    invoice_id: str
    amount: float
    reason: str
    status: str
    created_at: str


class Decision(BaseModel):
    approve: bool
    approver: str = Field(min_length=1)


# ── MCP server (Incidents) ────────────────────────────────────────────
def build_mcp(store: Store) -> FastMCP:
    mcp = FastMCP(name="contosopay-incidents")

    @mcp.tool()
    def list_active_incidents() -> list[dict]:
        """Returns ContosoPay service incidents that are not resolved yet (status page)."""
        return store.list_incidents(active_only=True)

    @mcp.tool()
    def get_service_status(service: str) -> dict:
        """Returns incidents for one service. Services: invoices-api, webhooks, dashboard."""
        items = store.list_incidents(service=service)
        active = [i for i in items if i["status"] != "resolved"]
        return {"service": service, "operational": not active, "incidents": items}

    return mcp


# ── App factory ───────────────────────────────────────────────────────
def create_app(store: Store | None = None) -> FastAPI:
    store = store or Store.from_dir()
    mcp = build_mcp(store)
    mcp_app = mcp.http_app(path="/mcp", stateless_http=True)

    app = FastAPI(
        title="ContosoPay Billing API",
        version="1.0.0",
        description="Billing tools for ContosoPay support agents. Never promise refunds: create requests only.",
        lifespan=mcp_app.lifespan,
    )
    app.state.store = store

    @app.middleware("http")
    async def mcp_auth(request: Request, call_next):
        # The MCP endpoint is protected by the same agent key (header sent by the Foundry connection).
        if request.url.path.startswith("/mcp"):
            expected = os.getenv("TOOLS_API_KEY")
            provided = request.headers.get("x-api-key")
            if not expected or not provided or not hmac.compare_digest(provided, expected):
                return JSONResponse({"detail": "Invalid API key"}, status_code=401)
        return await call_next(request)

    @app.get("/health", include_in_schema=False)
    def health() -> dict:
        return {"status": "ok"}

    agent = [Depends(require_agent_key)]

    @app.get(
        "/billing/invoices/{invoice_id}",
        response_model=Invoice,
        tags=[AGENT_TAG],
        operation_id="get_invoice",
        dependencies=agent,
        summary="Get one invoice (amount, currency, status) by invoice id.",
    )
    def get_invoice(invoice_id: str) -> dict:
        inv = store.get_invoice(invoice_id)
        if inv is None:
            raise HTTPException(404, f"Invoice {invoice_id} not found")
        return inv

    @app.get(
        "/billing/customers/{customer_id}/charges",
        response_model=list[Charge],
        tags=[AGENT_TAG],
        operation_id="list_charges",
        dependencies=agent,
        summary="List all card charges of a customer.",
    )
    def list_charges(customer_id: str) -> list[dict]:
        if store.get_customer(customer_id) is None:
            raise HTTPException(404, f"Customer {customer_id} not found")
        return store.list_charges(customer_id)

    @app.get(
        "/billing/customers/{customer_id}/duplicate-charges",
        response_model=DuplicateReport,
        tags=[AGENT_TAG],
        operation_id="check_duplicate_charges",
        dependencies=agent,
        summary="Detect duplicate charges (same invoice, same amount) for a customer.",
    )
    def check_duplicate_charges(customer_id: str) -> dict:
        if store.get_customer(customer_id) is None:
            raise HTTPException(404, f"Customer {customer_id} not found")
        groups = store.find_duplicate_charges(customer_id)
        return {"customer_id": customer_id, "duplicates_found": bool(groups), "groups": groups}

    @app.post(
        "/billing/refund-requests",
        response_model=Refund,
        status_code=201,
        tags=[AGENT_TAG],
        operation_id="create_refund_request",
        dependencies=agent,
        summary="Create a refund REQUEST (status pending_approval). A human must approve it.",
    )
    def create_refund_request(body: RefundRequestIn) -> dict:
        try:
            return store.create_refund_request(body.customer_id, body.charge_id, body.reason)
        except ValueError as e:
            raise HTTPException(404, str(e)) from e

    # ── Human approval (not exposed to agents) ──
    @app.get("/refunds", response_model=list[Refund], dependencies=[Depends(require_approver_key)])
    def list_refunds(status: str | None = None) -> list[dict]:
        return store.list_refunds(status)

    @app.post("/refunds/{refund_id}/decision", response_model=Refund, dependencies=[Depends(require_approver_key)])
    def decide(refund_id: str, body: Decision) -> dict:
        try:
            return store.decide_refund(refund_id, body.approve, body.approver)
        except KeyError as e:
            raise HTTPException(404, f"Refund {refund_id} not found") from e
        except ValueError as e:
            raise HTTPException(409, str(e)) from e

    app.mount("/", mcp_app)  # serves /mcp (must be registered after the REST routes)
    return app


def agent_openapi_spec(app: FastAPI, server_url: str) -> dict:
    """OpenAPI 3.0 spec restricted to agent-facing operations, for the Foundry OpenAPI tool."""
    spec = app.openapi()
    paths = {}
    for path, ops in spec["paths"].items():
        kept = {m: op for m, op in ops.items() if AGENT_TAG in op.get("tags", [])}
        for op in kept.values():
            op.pop("tags", None)
            op.get("responses", {}).pop("422", None)  # FastAPI validation errors: noise for the model
            # the key is declared once as a security scheme (Foundry connection), not as a parameter
            op["parameters"] = [p for p in op.get("parameters", []) if p.get("name") != "x-api-key"]
            if not op["parameters"]:
                op.pop("parameters")
            op["security"] = [{"apiKey": []}]
        if kept:
            paths[path] = kept
    spec["paths"] = paths
    spec["openapi"] = "3.0.3"
    spec["servers"] = [{"url": server_url.rstrip("/")}]
    # keep only the schemas referenced by agent operations (transitively)
    schemas = spec.setdefault("components", {}).setdefault("schemas", {})
    used: set[str] = set()
    pending = [json.dumps(paths)]
    while pending:
        for name in re.findall(r"#/components/schemas/([A-Za-z0-9_]+)", pending.pop()):
            if name not in used and name in schemas:
                used.add(name)
                pending.append(json.dumps(schemas[name]))
    spec["components"]["schemas"] = {k: v for k, v in schemas.items() if k in used}
    spec["components"]["securitySchemes"] = {"apiKey": {"type": "apiKey", "name": "x-api-key", "in": "header"}}
    return spec


app = create_app()
