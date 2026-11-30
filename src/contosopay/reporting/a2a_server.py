"""Expose the support-insights agent as an A2A service (discoverable via its Agent Card).

Any A2A client — a routing agent, another team's agent, or a Foundry agent with the A2A tool —
can discover it at /.well-known/agent-card.json and ask questions about support activity.
Requires the `reporting` extra.

  python -m contosopay.reporting.a2a_server            # http://localhost:10020/
The executor follows the pattern of the MicrosoftLearning mslearn-ai-agents A2A lab (MIT).
"""

from __future__ import annotations

import json
import logging
import uuid
from asyncio import CancelledError

from ..config import Settings, get_settings
from .stats import weekly_stats

log = logging.getLogger(__name__)

INSTRUCTIONS = (
    "You answer questions about ContosoPay support activity (tickets, categories, refunds, escalations, "
    "quality scores). ALWAYS call get_support_stats first and only use its numbers. If data is not "
    "available, say so. Be concise."
)


def get_support_stats() -> str:
    """Returns the latest ContosoPay support statistics (tickets by category/status, refunds, quality)."""
    return json.dumps(weekly_stats(), ensure_ascii=False)


def build_agent_card(url: str):
    from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill

    skill = AgentSkill(
        id="support_insights",
        name="Support insights",
        description="Answers questions about ContosoPay support tickets, refunds, escalations and quality.",
        tags=["support", "analytics", "contosopay"],
        examples=["How many billing tickets needed a human this week?", "What is the triage accuracy?"],
    )
    return AgentCard(
        name="ContosoPaySupportInsights",
        description="Support analytics agent for ContosoPay (tickets, refunds, escalations, quality).",
        version="1.0.0",
        default_input_modes=["text"],
        default_output_modes=["text"],
        capabilities=AgentCapabilities(streaming=True, push_notifications=False),
        supported_interfaces=[AgentInterface(url=url, protocol_binding="JSONRPC", protocol_version="1.0")],
        skills=[skill],
    )


def build_executor_class():
    from a2a.helpers import new_task_from_user_message
    from a2a.server.agent_execution import AgentExecutor, RequestContext
    from a2a.server.events import EventQueue
    from a2a.server.tasks import TaskUpdater
    from a2a.types import Part, TaskState
    from agent_framework_hosting import AgentState
    from agent_framework_hosting_a2a import a2a_from_run, a2a_to_run

    class AgentFrameworkExecutor(AgentExecutor):
        """A2A message → Agent Framework agent run → streamed A2A artifacts."""

        def __init__(self, state: AgentState) -> None:
            self.state = state

        async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
            await TaskUpdater(event_queue, context.task_id or "", context.context_id or "").cancel()

        async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
            if context.message is None or context.context_id is None:
                raise ValueError("A2A message and context id are required")
            task = context.current_task
            if task is None:
                task = new_task_from_user_message(context.message)
                await event_queue.enqueue_event(task)
            updater = TaskUpdater(event_queue, task.id, context.context_id)
            await updater.submit()
            try:
                await updater.start_work()
                run = a2a_to_run(context.message, stream=True)
                agent = await self.state.get_target()
                session_id = f"a2a:{context.tenant}:{context.context_id}"
                session = await self.state.get_or_create_session(session_id)
                stream = agent.run(run["messages"], session=session, options=run["options"], stream=True)
                default_id, streamed = uuid.uuid4().hex, set()
                async for update in stream:
                    parts = a2a_from_run(update)
                    if parts:
                        aid = update.message_id or default_id
                        await updater.add_artifact(
                            parts=parts, artifact_id=aid, append=True if aid in streamed else None
                        )
                        streamed.add(aid)
                final = await stream.get_final_response()
                if not streamed and (parts := a2a_from_run(final)):
                    await updater.add_artifact(parts=parts, artifact_id=default_id)
                await self.state.set_session(session_id, session)
                await updater.complete()
            except CancelledError:
                await updater.update_status(state=TaskState.TASK_STATE_CANCELED)
            except Exception:
                log.exception("A2A execution failed")
                await updater.update_status(
                    state=TaskState.TASK_STATE_FAILED,
                    message=updater.new_agent_message([Part(text="Agent execution failed.")]),
                )

    return AgentFrameworkExecutor


def build_app(settings: Settings | None = None):
    import os

    from a2a.server.request_handlers import DefaultRequestHandler
    from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
    from a2a.server.tasks import InMemoryTaskStore
    from agent_framework import Agent
    from agent_framework_hosting import AgentState
    from starlette.applications import Starlette
    from starlette.responses import PlainTextResponse
    from starlette.routing import Route

    from .weekly import _client

    settings = settings or get_settings()
    # Public URL advertised in the Agent Card (set REPORT_A2A_PUBLIC_URL behind a proxy / in Azure)
    url = os.getenv("REPORT_A2A_PUBLIC_URL") or f"http://{settings.report_a2a_host}:{settings.report_a2a_port}/"
    agent = Agent(
        client=_client(settings), name="ContosoPaySupportInsights", instructions=INSTRUCTIONS, tools=[get_support_stats]
    )
    card = build_agent_card(url)
    handler = DefaultRequestHandler(
        agent_executor=build_executor_class()(AgentState(agent)), task_store=InMemoryTaskStore(), agent_card=card
    )

    async def health(_request):
        return PlainTextResponse("ok")

    return Starlette(
        routes=[
            *create_agent_card_routes(card),
            *create_jsonrpc_routes(handler, "/"),
            Route("/health", health, methods=["GET"]),
        ]
    )


def main() -> None:
    import uvicorn

    s = get_settings()
    uvicorn.run(build_app(s), host=s.report_a2a_host, port=s.report_a2a_port)


if __name__ == "__main__":
    main()
