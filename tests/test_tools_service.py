from support_tools.app import agent_openapi_spec, create_app

from tests.conftest import AGENT, APPROVER

MCP_HEADERS = {**AGENT, "accept": "application/json, text/event-stream", "content-type": "application/json"}


def test_billing_requires_agent_key(tools_client):
    assert tools_client.get("/billing/invoices/INV-2026-0411").status_code == 401
    assert tools_client.get("/billing/invoices/INV-2026-0411", headers={"x-api-key": "wrong"}).status_code == 401


def test_get_invoice(tools_client):
    r = tools_client.get("/billing/invoices/INV-2026-0411", headers=AGENT)
    assert r.status_code == 200 and r.json()["amount"] == 49.0
    assert tools_client.get("/billing/invoices/NOPE", headers=AGENT).status_code == 404


def test_duplicate_charges_detected_only_when_present(tools_client):
    dup = tools_client.get("/billing/customers/C-1002/duplicate-charges", headers=AGENT).json()
    assert dup["duplicates_found"] is True
    assert dup["groups"][0]["charge_ids"] == ["CH-9002", "CH-9003"]
    clean = tools_client.get("/billing/customers/C-1001/duplicate-charges", headers=AGENT).json()
    assert clean == {"customer_id": "C-1001", "duplicates_found": False, "groups": []}


def test_refund_request_is_pending_and_idempotent(tools_client):
    body = {"customer_id": "C-1002", "charge_id": "CH-9003", "reason": "duplicate"}
    first = tools_client.post("/billing/refund-requests", headers=AGENT, json=body).json()
    second = tools_client.post("/billing/refund-requests", headers=AGENT, json=body).json()
    assert first["status"] == "pending_approval"
    assert first["refund_id"] == second["refund_id"]


def test_refund_for_other_customer_rejected(tools_client):
    body = {"customer_id": "C-1001", "charge_id": "CH-9003", "reason": "x"}
    assert tools_client.post("/billing/refund-requests", headers=AGENT, json=body).status_code == 404


def test_agent_key_cannot_approve_but_approver_can(tools_client):
    rid = tools_client.post(
        "/billing/refund-requests",
        headers=AGENT,
        json={"customer_id": "C-1005", "charge_id": "CH-9006", "reason": "dup"},
    ).json()["refund_id"]
    decision = {"approve": True, "approver": "samir"}
    assert tools_client.post(f"/refunds/{rid}/decision", headers=AGENT, json=decision).status_code == 401
    r = tools_client.post(f"/refunds/{rid}/decision", headers=APPROVER, json=decision)
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert tools_client.post(f"/refunds/{rid}/decision", headers=APPROVER, json=decision).status_code == 409


def test_mcp_requires_key_and_lists_tools(tools_client):
    assert tools_client.post("/mcp", json={}).status_code == 401
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
    }
    assert tools_client.post("/mcp", headers=MCP_HEADERS, json=init).status_code == 200
    listed = tools_client.post("/mcp", headers=MCP_HEADERS, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert "list_active_incidents" in listed.text and "get_service_status" in listed.text


def test_mcp_tool_call_returns_active_incident(tools_client):
    call = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "get_service_status", "arguments": {"service": "invoices-api"}},
    }
    r = tools_client.post("/mcp", headers=MCP_HEADERS, json=call)
    assert r.status_code == 200 and "INC-301" in r.text


def test_agent_openapi_spec_is_3_0_and_hides_approval(store):
    spec = agent_openapi_spec(create_app(store), "https://tools.example.io/")
    assert spec["openapi"] == "3.0.3"
    assert spec["servers"] == [{"url": "https://tools.example.io"}]
    assert set(spec["paths"]) == {
        "/billing/invoices/{invoice_id}",
        "/billing/customers/{customer_id}/charges",
        "/billing/customers/{customer_id}/duplicate-charges",
        "/billing/refund-requests",
    }
    assert "decision" not in str(spec) and '"null"' not in str(spec).replace("'", '"')
    assert spec["components"]["securitySchemes"]["apiKey"]["name"] == "x-api-key"
    ops = [op for path in spec["paths"].values() for op in path.values()]
    assert all(op.get("operationId") for op in ops)
