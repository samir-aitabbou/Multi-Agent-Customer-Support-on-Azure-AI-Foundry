import json
from types import SimpleNamespace as NS

from contosopay.workflow_client import WorkflowRunner, format_ticket, parse_messages, unique_in_order

TRIAGE = json.dumps(
    {
        "category": "Billing",
        "confidence": 0.97,
        "priority": "high",
        "language": "en",
        "summary": "duplicate charge",
        "injection_suspected": False,
    }
)
QA_OK = json.dumps({"approved": True, "issues": ""})


def msg(text):
    return NS(type="message", content=[NS(type="output_text", text=text)])


def test_unique_in_order():
    assert unique_in_order(["a", " a ", "b", "", "a"]) == ["a", "b"]


def test_parse_billing_with_refund_and_reply():
    r = parse_messages(
        [TRIAGE, TRIAGE, "[APPROVAL_REQUIRED] RF-1234ABCD", QA_OK, "[REPLY] We submitted a refund request for review."]
    )
    assert r.status == "replied"
    assert r.triage["category"] == "Billing" and r.qa["approved"] is True
    assert r.refund_request_ids == ["RF-1234ABCD"]
    assert r.reply.startswith("We submitted")


def test_parse_clarification_and_human_review():
    assert parse_messages(["[CLARIFICATION_NEEDED] Could you give us more details?"]).status == "needs_clarification"
    r = parse_messages(
        [
            TRIAGE,
            "[ESCALATED] billing team",
            json.dumps({"approved": False, "issues": "promise"}),
            "[HUMAN_REVIEW] promise",
        ]
    )
    assert r.status == "human_review" and r.escalated and r.review_issues == "promise"


def test_format_ticket():
    assert format_ticket("hello", "C-1002") == "customer_id: C-1002\n\nhello"
    assert format_ticket("hello", None) == "hello"


class FakeOpenAI:
    """Mimics the Responses API stream of a workflow (including the duplicated outputs seen in preview)."""

    def __init__(self):
        self.conversations = NS(create=lambda: NS(id="conv_1"))
        self.responses = NS(create=self._create)
        self.calls = []

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        final = NS(output=[msg(TRIAGE), msg(TRIAGE), msg(QA_OK), msg("[REPLY] Here is how to export.")])
        return iter(
            [
                NS(
                    type="response.output_item.done",
                    item=NS(type="workflow_action", action_id="triage", status="completed"),
                ),
                NS(type="response.output_item.done", item=msg(TRIAGE)),
                NS(
                    type="response.output_item.done",
                    item=NS(type="workflow_action", action_id="faq", status="completed"),
                ),
                NS(type="response.completed", response=final),
            ]
        )


def test_runner_uses_agent_reference_and_parses_stream():
    client = FakeOpenAI()
    result = WorkflowRunner(client, "contosopay-support-triage").run("customer_id: C-1002\n\nexport csv?")
    call = client.calls[0]
    assert call["extra_body"]["agent_reference"] == {"name": "contosopay-support-triage", "type": "agent_reference"}
    assert call["stream"] is True and call["conversation"] == "conv_1"
    assert result.status == "replied" and result.reply == "Here is how to export."
    assert [a["action_id"] for a in result.actions] == ["triage", "faq"]
    assert result.messages.count(TRIAGE) == 1  # de-duplicated
