"""ADK Agent and Runner factory."""
import os
from google.adk.agents import Agent
from google.adk.models.lite_llm import LiteLlm
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService

from tools import validate_listing, update_listing, publish_listing, escalate_to_reviewer
from callbacks import before_model_callback, after_tool_callback
from prompts import SYSTEM_PROMPT

APP_NAME = "listing_assistant"

_session_service = InMemorySessionService()


def create_agent() -> Agent:
    return Agent(
        name="listing_assistant",
        model=LiteLlm(model="anthropic/claude-sonnet-4-6"),
        instruction=SYSTEM_PROMPT,
        tools=[validate_listing, update_listing, publish_listing, escalate_to_reviewer],
        before_model_callback=before_model_callback,
        after_tool_callback=after_tool_callback,
    )


def get_runner(agent: Agent) -> Runner:
    return Runner(
        agent=agent,
        app_name=APP_NAME,
        session_service=_session_service,
    )


def get_session_service() -> InMemorySessionService:
    return _session_service
