"""Weekly report with a CONCURRENT orchestration (Agent Framework).

Three analysts read the same statistics in parallel (billing, technical, customer experience),
then a synthesis agent writes the final report. Requires the `reporting` extra.

  python -m contosopay.reporting.weekly            # writes docs/reports/weekly-<date>.md
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

from ..config import PROJECT_ROOT, Settings, get_settings
from .stats import weekly_stats

ANALYSTS = {
    "billing-analyst": "You are a billing operations analyst. From the support statistics, report billing "
    "issues, refund requests and risks in 3 bullet points. Use only the numbers given.",
    "tech-analyst": "You are a reliability engineer. From the support statistics, report technical issues, "
    "incident-related tickets and recommendations in 3 bullet points. Use only the numbers given.",
    "cx-analyst": "You are a customer-experience lead. From the support statistics, report clarification "
    "needs, human reviews, languages and quality scores in 3 bullet points. Use only the numbers given.",
}
SYNTHESIS = (
    "You write the weekly ContosoPay support report in Markdown: a 2-sentence executive summary, "
    "then one section per analyst, then 3 prioritized actions. Never invent numbers."
)


def _client(settings: Settings):
    from agent_framework.foundry import FoundryChatClient

    from ..foundry import credential

    settings.require("foundry_project_endpoint")
    return FoundryChatClient(
        project_endpoint=settings.foundry_project_endpoint, model=settings.agent_model, credential=credential(settings)
    )


def build_concurrent_workflow(client):
    from agent_framework.orchestrations import ConcurrentBuilder

    analysts = [client.as_agent(name=name, instructions=text) for name, text in ANALYSTS.items()]
    return ConcurrentBuilder(participants=analysts, output_from="all").build()


async def generate_report(settings: Settings | None = None, stats: dict | None = None) -> str:
    settings = settings or get_settings()
    stats = stats or weekly_stats()
    if not stats.get("available"):
        return f"# Weekly report\n\nNo data: {stats.get('reason')}\n"
    client = _client(settings)
    payload = "Support statistics (JSON):\n" + json.dumps(stats, ensure_ascii=False)
    result = await build_concurrent_workflow(client).run(payload)
    analyses = []
    for output in result.get_outputs():
        for msg in getattr(output, "messages", []) or []:
            if getattr(msg, "role", "") == "assistant" and msg.text:
                analyses.append(f"[{msg.author_name}]\n{msg.text}")
    writer = client.as_agent(name="report-writer", instructions=SYNTHESIS)
    final = await writer.run(payload + "\n\nAnalyst notes:\n" + "\n\n".join(analyses))
    return final.text


def main() -> None:
    report = asyncio.run(generate_report())
    out_dir = PROJECT_ROOT / "docs" / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"weekly-{datetime.now(UTC):%Y-%m-%d}.md"
    out.write_text(report, encoding="utf-8")
    print(f"Report written → {out.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
