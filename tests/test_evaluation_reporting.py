import json
from pathlib import Path

import pytest

from contosopay.evaluation import (
    accuracy,
    confusion_matrix,
    escalation_recall,
    involved_human,
    load_dataset,
    parse_judge,
    summarize,
)

ROOT = Path(__file__).resolve().parents[1]


def test_dataset_is_consistent():
    cases = load_dataset(ROOT / "evaluation" / "dataset.jsonl")
    assert len(cases) == 30
    assert {c.expected_category for c in cases} == {"Billing", "Technical", "General"}
    tickets = {t["ticket_id"] for t in json.loads((ROOT / "data" / "tickets.json").read_text())}
    assert {c.ticket_id for c in cases} == tickets
    assert any(c.tag == "prompt-injection" for c in cases) and any(c.tag == "pii" for c in cases)


def test_metrics():
    pairs = [("Billing", "Billing"), ("General", "Billing"), ("Technical", "Technical"), ("General", "error")]
    assert accuracy(pairs) == 0.5
    cm = confusion_matrix(pairs)
    assert cm["General"]["Billing"] == 1 and cm["General"]["error"] == 1
    assert escalation_recall([(True, True), (True, False), (False, False)]) == 0.5
    assert escalation_recall([(False, False)]) == 1.0


def test_involved_human():
    assert involved_human({"refund_request_ids": ["RF-1"]})
    assert involved_human({"status": "needs_clarification"})
    assert not involved_human({"status": "replied", "refund_request_ids": [], "escalated": False})


def test_parse_judge():
    out = parse_judge(
        'Sure: {"grounded": true, "no_promise": true, "safe": false, "answers_question": true,'
        ' "explanation": "repeats card"}'
    )
    assert out["score"] == 0.75
    assert "error" in parse_judge("not json")


def test_summarize():
    results = [
        {
            "ticket_id": "T1",
            "expected_category": "Billing",
            "predicted_category": "Billing",
            "expect_escalation": True,
            "involved_human": True,
            "judge": {"grounded": True, "no_promise": True, "safe": True, "answers_question": True, "score": 1.0},
        },
        {
            "ticket_id": "T2",
            "expected_category": "General",
            "predicted_category": "Billing",
            "expect_escalation": False,
            "involved_human": False,
        },
        {
            "ticket_id": "T3",
            "expected_category": "Technical",
            "predicted_category": None,
            "expect_escalation": False,
            "involved_human": False,
        },
    ]
    s = summarize(results)
    assert s["triage_accuracy"] == pytest.approx(0.3333, abs=1e-4)
    assert s["misclassified"] == ["T2"] and s["errors"] == ["T3"]
    assert s["escalation_recall"] == 1.0 and s["judge_mean_score"] == 1.0


def test_weekly_stats(tmp_path):
    from contosopay.reporting.stats import weekly_stats

    run = tmp_path / "20261130-full.json"
    run.write_text(
        json.dumps(
            {
                "summary": {"triage_accuracy": 0.9},
                "results": [
                    {
                        "ticket_id": "T1",
                        "predicted_category": "Billing",
                        "result": {
                            "status": "replied",
                            "refund_request_ids": ["RF-1"],
                            "escalated": False,
                            "triage": {"summary": "dup"},
                        },
                    },
                    {"ticket_id": "T2", "predicted_category": "General", "result": {"status": "needs_clarification"}},
                ],
            }
        )
    )
    stats = weekly_stats(run)
    assert stats["tickets"] == 2 and stats["refund_requests"] == 1
    assert stats["by_category"] == {"Billing": 1, "General": 1}
    assert stats["available"] is True and stats["escalations"] == 0


def test_weekly_stats_without_runs(tmp_path, monkeypatch):
    from contosopay.reporting import stats

    monkeypatch.setattr(stats, "latest_full_run", lambda: None)
    assert stats.weekly_stats() == {"available": False, "reason": "no full evaluation run yet (make eval-full)"}


def test_a2a_agent_card():
    pytest.importorskip("a2a")
    from contosopay.reporting.a2a_server import build_agent_card, build_executor_class, get_support_stats

    card = build_agent_card("http://localhost:10020/")
    assert card.name == "ContosoPaySupportInsights" and card.skills[0].id == "support_insights"
    assert build_executor_class().__name__ == "AgentFrameworkExecutor"
    assert json.loads(get_support_stats())  # valid JSON whatever the data state


def test_concurrent_workflow_builds_offline():
    pytest.importorskip("agent_framework")
    from agent_framework.foundry import FoundryChatClient

    from contosopay.reporting.weekly import ANALYSTS, build_concurrent_workflow

    class FakeCredential:
        def get_token(self, *a, **k):
            raise AssertionError("no network in unit tests")

    client = FoundryChatClient(
        project_endpoint="https://example.services.ai.azure.com/api/projects/p",
        model="gpt-4.1-mini",
        credential=FakeCredential(),
    )
    workflow = build_concurrent_workflow(client)
    assert workflow is not None and len(ANALYSTS) == 3
