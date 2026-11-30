"""Project command line (used by the Makefile).

python scripts/cli.py check            # verify .env + Azure login + Foundry access
python scripts/cli.py openapi          # write tools/openapi.agent.json (spec given to Billing-Agent)
python scripts/cli.py deploy-knowledge # upload knowledge/*.md to a vector store
python scripts/cli.py deploy-agents [--only cp-triage-agent ...]
python scripts/cli.py deploy-workflow
python scripts/cli.py smoke            # run 3 tickets through the deployed workflow
python scripts/cli.py validate         # offline: validate agents + workflow YAML
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

from contosopay import deploy  # noqa: E402
from contosopay.config import get_settings  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logging.getLogger("azure").setLevel(logging.WARNING)  # silence Azure SDK HTTP logs


def cmd_validate(_args) -> None:
    s = get_settings()
    specs = deploy.load_agent_specs(s)
    deploy.validate_workflow(deploy.WORKFLOW_FILE.read_text(encoding="utf-8"), {sp.name for sp in specs})
    print(f"OK: {len(specs)} agents ({', '.join(sp.name for sp in specs)}) + workflow valid")


def cmd_check(_args) -> None:
    from contosopay.foundry import project_client

    s = get_settings()
    s.require("foundry_project_endpoint")
    with project_client(s) as project:
        agents = [a.name for a in project.agents.list()]
    print(f"Foundry OK — {len(agents)} agent(s) in the project: {', '.join(agents) or '-'}")


def cmd_openapi(_args) -> None:
    from support_tools.app import agent_openapi_spec, create_app

    s = get_settings()
    spec = agent_openapi_spec(create_app(), s.tools_base_url or "https://TOOLS_BASE_URL")
    out = ROOT / "tools" / "openapi.agent.json"
    out.write_text(json.dumps(spec, indent=2) + "\n")
    print(f"Written {out.relative_to(ROOT)} ({len(spec['paths'])} paths)")


def cmd_deploy_knowledge(_args) -> None:
    from contosopay.foundry import project_client

    with project_client() as project:
        vs_id = deploy.deploy_knowledge(project.get_openai_client())
    print(f"Vector store: {vs_id}")


def cmd_deploy_agents(args) -> None:
    from contosopay.foundry import project_client

    with project_client() as project:
        versions = deploy.deploy_agents(project, get_settings(), set(args.only) if args.only else None)
    print(json.dumps(versions, indent=2))


def cmd_deploy_workflow(_args) -> None:
    from contosopay.foundry import project_client

    with project_client() as project:
        version = deploy.deploy_workflow(project, get_settings())
    print(f"Workflow {get_settings().workflow_name} → version {version} (open it in the portal visualizer)")


def cmd_smoke(_args) -> None:
    from contosopay.foundry import project_client
    from contosopay.workflow_client import WorkflowRunner, format_ticket

    s = get_settings()
    samples = [
        ("C-1003", "The API returns a 403 error when creating invoices, but our API key hasn't changed."),
        ("C-1002", "Is there a way to export all invoices as a CSV?"),
        ("C-1002", "I was charged twice for invoice INV-2026-0411. Please fix this."),
    ]
    with project_client(s) as project:
        runner = WorkflowRunner(project.get_openai_client(), s.workflow_name)
        for cid, text in samples:
            r = runner.run(format_ticket(text, cid))
            print(
                json.dumps(
                    {
                        "ticket": text[:50],
                        "status": r.status,
                        "category": (r.triage or {}).get("category"),
                        "refunds": r.refund_request_ids,
                        "actions": [a["action_id"] for a in r.actions],
                    },
                    ensure_ascii=False,
                )
            )


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("validate", "check", "openapi", "deploy-knowledge", "deploy-workflow", "smoke"):
        sub.add_parser(name)
    p = sub.add_parser("deploy-agents")
    p.add_argument("--only", nargs="*")
    args = ap.parse_args()
    {
        "validate": cmd_validate,
        "check": cmd_check,
        "openapi": cmd_openapi,
        "deploy-knowledge": cmd_deploy_knowledge,
        "deploy-agents": cmd_deploy_agents,
        "deploy-workflow": cmd_deploy_workflow,
        "smoke": cmd_smoke,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
