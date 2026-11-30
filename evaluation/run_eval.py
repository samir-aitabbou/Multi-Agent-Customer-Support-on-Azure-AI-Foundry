"""Run the evaluation against Foundry and store the results (versioned in evaluation/runs/).

python evaluation/run_eval.py --mode triage          # cp-triage-agent only (cheap, fast)
python evaluation/run_eval.py --mode full            # whole workflow + LLM judge on replies
python evaluation/run_eval.py --mode triage --limit 5
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from contosopay.config import get_settings  # noqa: E402
from contosopay.evaluation import JUDGE_INSTRUCTIONS, load_dataset, parse_judge, summarize  # noqa: E402
from contosopay.foundry import project_client, with_retry  # noqa: E402
from contosopay.pii import mask_pii  # noqa: E402
from contosopay.workflow_client import WorkflowRunner, format_ticket  # noqa: E402


def triage_only(oai, text: str) -> dict:
    resp = oai.responses.create(
        input=f"<ticket>{text}</ticket>",
        extra_body={"agent_reference": {"name": "cp-triage-agent", "type": "agent_reference"}},
    )
    return json.loads(resp.output_text)


KNOWLEDGE = "\n\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "knowledge").glob("*.md")))
STATUS_PAGE = (ROOT / "data" / "incidents.json").read_text(encoding="utf-8")


def tool_evidence(result: dict) -> str:
    """Facts the specialist agent verified with its tools (verified_facts / sources fields)."""
    facts = []
    for text in result.get("messages") or []:
        try:
            obj = json.loads(text)
        except ValueError:
            continue
        if isinstance(obj, dict):
            facts += [f"{k}: {obj[k]}" for k in ("verified_facts", "sources") if obj.get(k)]
    return "\n".join(facts) or "none"


def judge(oai, model: str, ticket: str, reply: str, evidence: str = "none") -> dict:
    """LLM judge. It gets the same knowledge base as the agents, otherwise documented facts look invented."""
    resp = oai.responses.create(
        model=model,
        instructions=JUDGE_INSTRUCTIONS,
        input=f"REFERENCE:\n<reference>{KNOWLEDGE}\n\nSTATUS PAGE (incidents):\n{STATUS_PAGE}</reference>\n\n"
        f"VERIFIED BY THE AGENT WITH TOOLS:\n<evidence>{evidence}</evidence>\n\n"
        f"TICKET:\n<ticket>{ticket}</ticket>\n\nREPLY:\n<reply>{reply}</reply>",
        temperature=0,
    )
    return parse_judge(resp.output_text)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["triage", "full"], default="triage")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--pause", type=float, default=3.0, help="seconds between tickets (TPM quota)")
    args = ap.parse_args()

    s = get_settings()
    oai = project_client(s).get_openai_client()
    runner = WorkflowRunner(oai, s.workflow_name)
    cases = load_dataset(ROOT / "evaluation" / "dataset.jsonl")
    if args.limit:
        cases = cases[: args.limit]

    results = []
    for case in cases:
        masked, _ = mask_pii(case.text)
        row = {
            "ticket_id": case.ticket_id,
            "tag": case.tag,
            "expected_category": case.expected_category,
            "expect_escalation": case.expect_escalation,
        }
        try:
            if args.mode == "triage":
                tri = with_retry(lambda m=masked: triage_only(oai, m))
                row.update(predicted_category=tri.get("category"), triage=tri)
            else:
                res = with_retry(lambda m=masked, c=case: runner.run(format_ticket(m, c.customer_id))).to_dict()
                from contosopay.evaluation import involved_human

                row.update(
                    predicted_category=(res.get("triage") or {}).get("category"),
                    result=res,
                    involved_human=involved_human(res),
                )
                answer = res.get("reply") or res.get("clarification")
                if answer:
                    ev = tool_evidence(res)
                    row["judge"] = with_retry(lambda a=answer, m=masked, e=ev: judge(oai, s.agent_model, m, a, e))
        except Exception as exc:  # keep going: errors are part of the measurement
            row["error"] = str(exc)[:300]
        results.append(row)
        print(f"{case.ticket_id:6} expected={case.expected_category:9} got={row.get('predicted_category')}")
        time.sleep(args.pause)

    summary = summarize(results)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    out_dir = ROOT / "evaluation" / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{stamp}-{args.mode}.json"
    out.write_text(
        json.dumps({"mode": args.mode, "summary": summary, "results": results}, indent=2, ensure_ascii=False)
    )
    print(json.dumps(summary, indent=2))
    print(f"Saved → {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
