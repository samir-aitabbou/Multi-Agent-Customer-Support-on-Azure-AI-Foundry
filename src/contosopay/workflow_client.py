"""Run the Foundry workflow for one ticket and turn its raw output into a typed result.

A workflow is invoked exactly like an agent (Responses API + agent_reference). Its output is a
sequence of messages: the triage JSON, the QA JSON, and status markers sent by SendActivity nodes.
In the preview runtime the same message can appear several times in `output` → we de-duplicate.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, field
from typing import Any

log = logging.getLogger(__name__)

MARKERS = ("[CLARIFICATION_NEEDED]", "[APPROVAL_REQUIRED]", "[ESCALATED]", "[HUMAN_REVIEW]", "[REPLY]")


@dataclass
class TicketResult:
    conversation_id: str | None = None
    status: str = "unknown"  # replied | needs_clarification | human_review | error
    triage: dict | None = None
    qa: dict | None = None
    reply: str | None = None
    clarification: str | None = None
    review_issues: str | None = None
    refund_request_ids: list[str] = field(default_factory=list)
    escalated: bool = False
    actions: list[dict] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _message_texts(item: Any) -> Iterator[str]:
    if getattr(item, "type", None) != "message":
        return
    for part in getattr(item, "content", None) or []:
        if getattr(part, "type", None) == "output_text" and getattr(part, "text", None):
            yield part.text


def unique_in_order(texts: Iterable[str]) -> list[str]:
    seen, out = set(), []
    for t in texts:
        key = t.strip()
        if key and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def parse_messages(texts: list[str], result: TicketResult | None = None) -> TicketResult:
    """Interpret workflow messages (pure function → unit tested)."""
    r = result or TicketResult()
    r.messages = unique_in_order(texts)
    for text in r.messages:
        if text.startswith("[REPLY]"):
            r.reply = text.removeprefix("[REPLY]").strip()
        elif text.startswith("[CLARIFICATION_NEEDED]"):
            r.clarification = text.removeprefix("[CLARIFICATION_NEEDED]").strip()
        elif text.startswith("[APPROVAL_REQUIRED]"):
            rid = text.removeprefix("[APPROVAL_REQUIRED]").strip()
            if rid and rid not in r.refund_request_ids:
                r.refund_request_ids.append(rid)
        elif text.startswith("[ESCALATED]"):
            r.escalated = True
        elif text.startswith("[HUMAN_REVIEW]"):
            r.review_issues = text.removeprefix("[HUMAN_REVIEW]").strip()
        else:
            try:
                obj = json.loads(text)
            except ValueError:
                continue
            if isinstance(obj, dict) and "category" in obj and "confidence" in obj:
                r.triage = obj
            elif isinstance(obj, dict) and "approved" in obj:
                r.qa = obj
    if r.reply:
        r.status = "replied"
    elif r.clarification:
        r.status = "needs_clarification"
    elif r.review_issues is not None:
        r.status = "human_review"
    return r


def format_ticket(text: str, customer_id: str | None) -> str:
    return f"customer_id: {customer_id}\n\n{text}" if customer_id else text


class WorkflowRunner:
    """Thin wrapper over the OpenAI-compatible client of the Foundry project."""

    def __init__(self, openai_client, workflow_name: str):
        self.client = openai_client
        self.workflow_name = workflow_name

    def _ref(self) -> dict:
        return {"agent_reference": {"name": self.workflow_name, "type": "agent_reference"}}

    def stream(self, text: str) -> Iterator[dict]:
        """Yield progress events, then a final {'type': 'result', 'result': {...}}."""
        conversation = self.client.conversations.create()
        result = TicketResult(conversation_id=conversation.id)
        texts: list[str] = []
        stream = self.client.responses.create(
            conversation=conversation.id, input=text, extra_body=self._ref(), stream=True
        )
        for event in stream:
            etype = getattr(event, "type", "")
            if etype == "response.output_item.done":
                item = event.item
                if getattr(item, "type", "") == "workflow_action":
                    action = {"action_id": getattr(item, "action_id", None), "status": getattr(item, "status", None)}
                    result.actions.append(action)
                    yield {"type": "action", **action}
                for t in _message_texts(item):
                    texts.append(t)
                    yield {"type": "message", "text": t}
            elif etype == "response.completed":
                for item in event.response.output or []:
                    texts.extend(_message_texts(item))
            elif etype in ("response.failed", "error"):
                result.status = "error"
                log.error("Workflow run failed: %s", getattr(event, "response", event))
        if result.status != "error":
            parse_messages(texts, result)
        yield {"type": "result", "result": result.to_dict()}

    def run(self, text: str) -> TicketResult:
        final: dict | None = None
        for ev in self.stream(text):
            if ev["type"] == "result":
                final = ev["result"]
        return TicketResult(**final) if final else TicketResult(status="error")
