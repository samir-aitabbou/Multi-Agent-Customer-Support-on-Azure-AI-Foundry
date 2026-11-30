"""ContosoPay Support API — reusable HTTP entry point to the multi-agent workflow.

POST /v1/tickets          → process a ticket (PII masked, duplicates detected, workflow run)
POST /v1/tickets/stream   → same, streamed as Server-Sent Events (workflow actions in real time)
GET  /v1/approvals        → refund requests waiting for a human decision
POST /v1/approvals/{id}   → approve / reject a refund request (human-in-the-loop)
GET  /health

Run:  uvicorn contosopay.api.main:app --port 8080
"""

from __future__ import annotations

import hmac
import json
import logging
import uuid
from collections.abc import Callable

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from .. import __version__
from ..config import Settings, get_settings
from ..dedup import TicketIndex
from ..foundry import is_rate_limited, with_retry
from ..pii import looks_like_injection, mask_pii
from ..workflow_client import TicketResult, WorkflowRunner, format_ticket

log = logging.getLogger("contosopay.api")


class TicketIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    customer_id: str | None = Field(default=None, pattern=r"^C-\d{4}$")


class TicketOut(BaseModel):
    ticket_id: str
    status: str
    reply: str | None
    clarification: str | None
    review_issues: str | None
    triage: dict | None
    qa: dict | None
    refund_request_ids: list[str]
    escalated: bool
    pii_masked: list[str]
    injection_suspected: bool
    similar_tickets: list[dict]
    conversation_id: str | None
    actions: list[dict]


class DecisionIn(BaseModel):
    approve: bool
    approver: str = Field(min_length=1, max_length=100)


def create_app(
    settings: Settings | None = None,
    runner_factory: Callable[[], WorkflowRunner] | None = None,
    approvals_factory: Callable[[], object] | None = None,
    ticket_index: TicketIndex | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="ContosoPay Support API", version=__version__)

    def _default_runner() -> WorkflowRunner:
        from ..foundry import project_client

        return WorkflowRunner(project_client(settings).get_openai_client(), settings.workflow_name)

    def _default_approvals():
        from ..approvals import ApprovalClient

        settings.require("tools_base_url", "approver_api_key")
        return ApprovalClient(settings.tools_base_url, settings.approver_api_key)

    app.state.runner_factory = runner_factory or _default_runner
    app.state.approvals_factory = approvals_factory or _default_approvals
    app.state.index = ticket_index
    app.state._runner = None

    def runner() -> WorkflowRunner:
        if app.state._runner is None:
            app.state._runner = app.state.runner_factory()
        return app.state._runner

    def check_key(x_api_key: str | None = Header(default=None)) -> None:
        if settings.support_api_key and not (x_api_key and hmac.compare_digest(x_api_key, settings.support_api_key)):
            raise HTTPException(401, "Invalid API key")

    @app.middleware("http")
    async def request_id(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        return response

    def prepare(body: TicketIn) -> tuple[str, str, list[str], bool, list[dict]]:
        ticket_id = f"TK-{uuid.uuid4().hex[:8].upper()}"
        masked, kinds = mask_pii(body.text)
        injection = looks_like_injection(body.text)
        if injection:
            log.warning("ticket %s: prompt-injection markers detected (guardrail will also check)", ticket_id)
        similar: list[dict] = []
        index: TicketIndex | None = app.state.index
        if index is not None:
            try:
                similar = [{"ticket_id": t, "score": s} for t, s in index.similar(masked)]
                index.add(ticket_id, masked)
            except Exception as exc:  # dedup must never block support
                log.warning("dedup unavailable: %s", exc)
        return ticket_id, format_ticket(masked, body.customer_id), kinds, injection, similar

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "version": __version__, "workflow": settings.workflow_name}

    @app.post("/v1/tickets", response_model=TicketOut, dependencies=[Depends(check_key)])
    def create_ticket(body: TicketIn) -> TicketOut:
        ticket_id, text, kinds, injection, similar = prepare(body)
        try:
            result: TicketResult = with_retry(
                lambda: runner().run(text), max_retries=settings.max_retries, base_delay=settings.retry_base_delay
            )
        except Exception as exc:
            log.exception("workflow failed for %s", ticket_id)
            code = 429 if is_rate_limited(exc) else 502
            raise HTTPException(code, "The support workflow is temporarily unavailable") from exc
        triage_flag = bool((result.triage or {}).get("injection_suspected"))
        return TicketOut(
            ticket_id=ticket_id,
            pii_masked=kinds,
            injection_suspected=injection or triage_flag,
            similar_tickets=similar,
            **{
                k: getattr(result, k)
                for k in (
                    "status",
                    "reply",
                    "clarification",
                    "review_issues",
                    "triage",
                    "qa",
                    "refund_request_ids",
                    "escalated",
                    "conversation_id",
                    "actions",
                )
            },
        )

    @app.post("/v1/tickets/stream", dependencies=[Depends(check_key)])
    def stream_ticket(body: TicketIn):
        ticket_id, text, kinds, injection, similar = prepare(body)

        def events():
            yield {
                "event": "ticket",
                "data": json.dumps(
                    {
                        "ticket_id": ticket_id,
                        "pii_masked": kinds,
                        "injection_suspected": injection,
                        "similar_tickets": similar,
                    }
                ),
            }
            try:
                for ev in runner().stream(text):
                    yield {"event": ev["type"], "data": json.dumps(ev, ensure_ascii=False)}
            except Exception:
                log.exception("stream failed for %s", ticket_id)
                yield {"event": "error", "data": json.dumps({"detail": "workflow unavailable"})}

        return EventSourceResponse(events())

    @app.get("/v1/approvals", dependencies=[Depends(check_key)])
    def pending_approvals() -> list[dict]:
        return app.state.approvals_factory().pending()

    @app.post("/v1/approvals/{refund_id}", dependencies=[Depends(check_key)])
    def decide(refund_id: str, body: DecisionIn) -> dict:
        try:
            return app.state.approvals_factory().decide(refund_id, body.approve, body.approver)
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", 502)
            raise HTTPException(status if status in (404, 409) else 502, str(exc)) from exc

    return app


def _build_default_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("azure").setLevel(logging.WARNING)  # silence Azure SDK HTTP logs
    if settings.applicationinsights_connection_string:
        try:
            from azure.monitor.opentelemetry import configure_azure_monitor

            configure_azure_monitor(connection_string=settings.applicationinsights_connection_string)
        except ImportError:
            log.warning("azure-monitor-opentelemetry not installed: telemetry disabled")
    index = None
    if settings.dedup_enabled and settings.azure_openai_endpoint:
        from azure.identity import get_bearer_token_provider
        from openai import OpenAI

        from ..dedup import foundry_embedder
        from ..foundry import credential

        token = get_bearer_token_provider(credential(settings), "https://ai.azure.com/.default")
        client = OpenAI(base_url=settings.azure_openai_endpoint, api_key=token)
        index = TicketIndex(embed=foundry_embedder(client, settings.embedding_model))
    return create_app(settings, ticket_index=index)


app = _build_default_app()
