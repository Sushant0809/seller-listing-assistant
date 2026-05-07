"""
Seller Listing Assistant — CLI entrypoint.
Run: python main.py
"""
import asyncio
import json
import os
import sys

from dotenv import load_dotenv
from google.genai.types import Content, Part

from agent import create_agent, get_runner, get_session_service, APP_NAME
from session_state import create_session_id, initial_session_state
from tracer import Tracer

load_dotenv()

# LiteLLM picks up ANTHROPIC_API_KEY from env automatically
_ANTHROPIC_KEY = os.getenv("ANTHROPIC_API_KEY")
if not _ANTHROPIC_KEY:
    print("[ERROR] ANTHROPIC_API_KEY not set in .env")
    sys.exit(1)


async def run_turn(
    runner,
    session_service,
    user_id: str,
    session_id: str,
    user_message: str,
) -> tuple[str, list[dict], dict]:
    """Run one conversation turn. Returns (assistant_text, tool_calls, listing_state)."""

    # Clear the per-turn tool call buffer before this turn
    session = await session_service.get_session(
        app_name=APP_NAME, user_id=user_id, session_id=session_id
    )
    session.state["tracer_tool_calls"] = []

    # Run the agent
    assistant_text = ""
    try:
        async for event in runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=Content(role="user", parts=[Part(text=user_message)]),
        ):
            if event.is_final_response():
                if event.content and event.content.parts:
                    assistant_text = event.content.parts[0].text or ""
    except Exception as e:
        assistant_text = f"[Agent error: {e}. Your session is preserved — please try again.]"

    # Fetch updated state after the turn
    session = await session_service.get_session(
        app_name=APP_NAME, user_id=user_id, session_id=session_id
    )
    tool_calls = list(session.state.get("tracer_tool_calls") or [])
    listing_state = dict(session.state.get("listing_state") or {})

    return assistant_text, tool_calls, listing_state


async def main():
    print("=" * 60)
    print("  Seller Listing Assistant")
    print("  Type 'quit' or 'exit' to end. Type 'trace' to see all traces.")
    print("=" * 60)

    session_id = create_session_id()
    user_id = "seller_001"

    print(f"\nSession: {session_id}\n")

    # Create ADK agent + runner
    agent = create_agent()
    runner = get_runner(agent)
    session_service = get_session_service()
    tracer = Tracer(session_id=session_id)

    # Create ADK session with initial state
    await session_service.create_session(
        app_name=APP_NAME,
        user_id=user_id,
        session_id=session_id,
        state=initial_session_state(session_id),
    )

    print("Paste your product listing as JSON, or describe your product to get started.\n")

    while True:
        try:
            user_input = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break

        if not user_input:
            continue

        if user_input.lower() in {"quit", "exit"}:
            print("Session ended.")
            break

        if user_input.lower() == "trace":
            all_traces = tracer.all_traces()
            if not all_traces:
                print("[No traces yet]\n")
            else:
                for t in all_traces:
                    print(tracer.pretty(t))
                    print()
            continue

        # Run the turn
        assistant_text, tool_calls, listing_state = await run_turn(
            runner, session_service, user_id, session_id, user_input
        )

        # Build and store trace
        trace = tracer.flush(
            user_msg=user_input,
            tool_calls=tool_calls,
            assistant_msg=assistant_text,
            listing_state=listing_state,
        )

        # Print agent response
        print(f"\nAgent: {assistant_text}\n")

        # Print compact trace
        _print_trace_summary(trace)

        # Stop loop if session is in a terminal state
        triage = listing_state.get("triage_state", "PENDING")
        if triage in {"PUBLISHED", "ESCALATED"}:
            print(f"\n[Session ended — listing state: {triage}]")
            print("Full traces saved. Type 'trace' to review, or restart for a new session.\n")


def _print_trace_summary(trace: dict):
    """Print a compact, readable trace summary after each turn."""
    state = trace.get("listing_state", {})
    tool_calls = trace.get("tool_calls", [])

    lines = [
        f"┌─ Turn {trace['turn']} | {trace['timestamp']}",
        f"│  session: {trace['session_id']}",
        f"│  triage: {state.get('triage_state', '?')} | "
        f"issues remaining: {len(state.get('remaining_issues', []))} | "
        f"validation passed: {state.get('last_validation_passed', False)}",
    ]
    for tc in tool_calls:
        result_preview = json.dumps(tc.get("result", {}), default=str)
        if len(result_preview) > 80:
            result_preview = result_preview[:77] + "..."
        lines.append(f"│  tool: {tc['name']}() → {result_preview}")
    lines.append("└" + "─" * 58)

    print("\n".join(lines))
    print()


if __name__ == "__main__":
    asyncio.run(main())
