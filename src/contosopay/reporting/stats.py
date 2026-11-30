"""Deterministic statistics for the weekly report (computed in code, never by the model)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from ..config import PROJECT_ROOT


def latest_full_run(runs_dir: Path = PROJECT_ROOT / "evaluation" / "runs") -> Path | None:
    runs = sorted(runs_dir.glob("*-full.json"))
    return runs[-1] if runs else None


def weekly_stats(run_file: Path | None = None) -> dict:
    """Aggregate a workflow run (evaluation/runs/*-full.json) into report-ready numbers."""
    run_file = run_file or latest_full_run()
    if run_file is None:
        return {"available": False, "reason": "no full evaluation run yet (make eval-full)"}
    data = json.loads(Path(run_file).read_text(encoding="utf-8"))
    results = data["results"]
    categories = Counter((r.get("predicted_category") or "error") for r in results)
    statuses = Counter(((r.get("result") or {}).get("status") or "error") for r in results)
    refunds = sum(len((r.get("result") or {}).get("refund_request_ids") or []) for r in results)
    escalations = sum(bool((r.get("result") or {}).get("escalated")) for r in results)
    return {
        "available": True,
        "source": Path(run_file).name,
        "tickets": len(results),
        "by_category": dict(categories),
        "by_status": dict(statuses),
        "refund_requests": refunds,
        "escalations": escalations,
        "quality": data.get("summary", {}),
        "ticket_summaries": [
            {
                "id": r["ticket_id"],
                "category": r.get("predicted_category"),
                "summary": ((r.get("result") or {}).get("triage") or {}).get("summary"),
            }
            for r in results
        ],
    }
