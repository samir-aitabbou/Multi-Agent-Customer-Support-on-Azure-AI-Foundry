"""Find which part of workflow/contosopay-support.yaml Foundry rejects ("Invalid workflow definition").

1. Saves the YAML of an existing, working workflow (the lab one, read-only) for comparison.
2. Deploys variants of our workflow under a THROWAWAY name (cp-wf-debug) and prints OK / FAIL for each.
3. Deletes cp-wf-debug at the end. Never touches any other agent or workflow.

    python scripts/debug_workflow.py [--reference ContosoPay-Customer-Support-Triage]
"""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from azure.ai.projects import models as m  # noqa: E402
from azure.core.exceptions import HttpResponseError  # noqa: E402

from contosopay.deploy import WORKFLOW_FILE  # noqa: E402
from contosopay.foundry import project_client  # noqa: E402

DEBUG_NAME = "cp-wf-debug"


def walk(actions):
    for a in actions:
        yield a
        yield from walk(a.get("actions", []))
        yield from walk(a.get("elseActions", []))
        for c in a.get("conditions", []):
            yield from walk(c.get("actions", []))


def strip_foreach(doc):
    """Replace the Foreach by its body; the ticket becomes the last user message."""
    acts = doc["trigger"]["actions"]
    loop = next(a for a in acts if a["kind"] == "Foreach")
    doc["trigger"]["actions"] = loop["actions"]
    text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    return yaml.safe_load(text.replace("Local.CurrentTicket", "System.LastMessage.Text"))


def only_triage(doc):
    doc = strip_foreach(doc)
    doc["trigger"]["actions"] = doc["trigger"]["actions"][:1]
    return doc


def drop_field(field):
    def f(doc):
        for a in walk(doc["trigger"]["actions"]):
            if a["kind"] == "InvokeAzureAgent":
                if field in a:
                    a.pop(field)
                a.get("output", {}).pop(field, None)
        return doc

    return f


def no_newlines(doc):
    for a in walk(doc["trigger"]["actions"]):
        msgs = a.get("input", {}).get("messages")
        if isinstance(msgs, str):
            a["input"]["messages"] = msgs.replace("\n", " ")
    return doc


def no_root_meta(doc):
    doc.pop("id", None)
    doc.pop("name", None)
    return doc


def no_description(doc):
    doc.pop("description", None)
    return doc


def minimal_bare(doc):
    return no_description(no_root_meta(only_triage(doc)))


VARIANTS = {
    "original": lambda d: d,
    "minimal_bare": minimal_bare,
    "only_triage (minimal)": only_triage,
    "no_foreach": strip_foreach,
    "no_root_id_name": no_root_meta,
    "no_description": no_description,
    "no_responseObject": drop_field("responseObject"),
    "no_conversationId": drop_field("conversationId"),
    "no_newlines_in_messages": no_newlines,
}


def try_deploy(project, doc) -> str:
    text = doc if isinstance(doc, str) else yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    try:
        project.agents.create_version(agent_name=DEBUG_NAME, definition=m.WorkflowAgentDefinition(workflow=text))
        return "OK"
    except HttpResponseError as e:
        return f"FAIL {e.message.splitlines()[0][:120]}"


def text_probes(ref_text: str, base: dict) -> dict:
    """Probes on raw YAML text: tells apart 'how we send' problems from 'what we send' problems."""
    ours_min = yaml.safe_dump(only_triage(copy.deepcopy(base)), sort_keys=False, allow_unicode=True)
    probes = {}
    if ref_text:
        probes["R1 lab YAML verbatim"] = ref_text
        probes["R2 lab YAML, name=cp-wf-debug"] = ref_text.replace(
            "name: ContosoPay-Customer-Support-Triage", f"name: {DEBUG_NAME}"
        )
        probes["R3 lab YAML re-dumped"] = yaml.safe_dump(yaml.safe_load(ref_text), sort_keys=False, allow_unicode=True)
    probes["R4 our minimal, agent Triage-Agent"] = ours_min.replace("cp-triage-agent", "Triage-Agent")
    probes["R5 our minimal, plain input"] = ours_min.replace(
        'Concatenate("<ticket>", System.LastMessage.Text, "</ticket>")', "System.LastMessage.Text"
    )
    return probes


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--reference", default="ContosoPay-Customer-Support-Triage")
    args = p.parse_args()
    project = project_client()

    # 1. Reference workflow (read-only)
    try:
        ref = project.agents.get(agent_name=args.reference)
        latest = ref.versions["latest"] if isinstance(ref.versions, dict) else ref.versions.latest
        wf = latest["definition"]["workflow"] if isinstance(latest, dict) else latest.definition.workflow
        out = Path("/tmp/reference-workflow.yaml")
        out.write_text(wf, encoding="utf-8")
        print(f"Reference workflow saved → {out}")
    except Exception as e:  # noqa: BLE001
        wf = ""
        print(f"(reference not read: {e})")

    # 2. Variants under a throwaway name
    base = yaml.safe_load(WORKFLOW_FILE.read_text(encoding="utf-8"))
    base["name"] = DEBUG_NAME
    for label, text in text_probes(wf, base).items():
        print(f"{label:36s} → {try_deploy(project, text)}")
    for label, fn in VARIANTS.items():
        print(f"{label:36s} → {try_deploy(project, fn(copy.deepcopy(base)))}")

    # 3. Cleanup (throwaway workflow only)
    try:
        project.agents.delete(agent_name=DEBUG_NAME)
        print(f"{DEBUG_NAME} deleted")
    except Exception:  # noqa: BLE001
        print(f"(nothing to delete for {DEBUG_NAME})")


if __name__ == "__main__":
    main()
