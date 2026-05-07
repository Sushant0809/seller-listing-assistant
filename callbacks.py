"""ADK lifecycle callbacks.

before_model_callback — injects listing state into every LLM call, prunes context window
after_tool_callback   — handles triage routing in Python (never in LLM), updates session state

Signatures match ADK 1.x llm_agent.py type aliases:
  before_model_callback: Callable[[CallbackContext, LlmRequest], Optional[LlmResponse]]
  after_tool_callback:   Callable[[BaseTool, dict, ToolContext, dict], Optional[dict]]
"""
import json
from typing import Any, Optional

from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext

from prompts import SYSTEM_PROMPT

# Frustration keywords for safety-net escalation detection
_FRUSTRATION_KEYWORDS = {
    "ridiculous", "scam", "unfair", "give up", "useless", "broken",
    "terrible", "waste", "stupid", "fraud", "cheat", "disgusting",
    "pathetic", "horrible", "nonsense", "garbage", "quit", "done with",
    "not helpful", "worst", "awful",
}


def _detect_frustration(text: str, correction_turns: int) -> bool:
    """Keyword-based safety net — only fires after at least one correction attempt."""
    if correction_turns < 1:
        return False
    lower = text.lower()
    return any(kw in lower for kw in _FRUSTRATION_KEYWORDS)


def before_model_callback(
    callback_context: CallbackContext, llm_request: LlmRequest
) -> Optional[LlmResponse]:
    """Inject current listing state into system prompt and prune old messages."""
    try:
        listing_state = dict(callback_context.state.get("listing_state") or {})
        state_block = (
            "\n\n[CURRENT LISTING STATE — authoritative, use this over memory]\n"
            + json.dumps(listing_state, indent=2, default=str)
            + "\n[/CURRENT LISTING STATE]"
        )

        # Override system instruction with fresh state on every call
        if hasattr(llm_request, "config") and llm_request.config is not None:
            llm_request.config.system_instruction = SYSTEM_PROMPT + state_block

        # Context window pruning: keep at most 12 messages (~6 turns)
        if hasattr(llm_request, "contents") and len(llm_request.contents) > 12:
            llm_request.contents = llm_request.contents[-12:]

        # Safety-net frustration detection — inject a strong instruction if triggered
        contents = getattr(llm_request, "contents", []) or []
        if contents:
            last = contents[-1]
            parts = getattr(last, "parts", []) or []
            last_text = ""
            for p in parts:
                last_text += getattr(p, "text", "") or ""

            correction_turns = listing_state.get("correction_turns", 0)
            if _detect_frustration(last_text, correction_turns):
                escalation_nudge = (
                    "\n\n[SYSTEM ALERT] Seller appears frustrated. "
                    "You MUST call escalate_to_reviewer before responding."
                )
                if hasattr(llm_request, "config") and llm_request.config is not None:
                    llm_request.config.system_instruction += escalation_nudge

    except Exception as e:
        # Never crash the agent on callback failure
        print(f"[WARN] before_model_callback error: {e}")

    return None  # continue normally


def after_tool_callback(
    tool: BaseTool,
    args: dict[str, Any],
    tool_context: ToolContext,
    tool_response: dict,
) -> Optional[dict]:
    """Update session state after each tool call. Triage routing happens here in Python."""
    try:
        tool_name = getattr(tool, "name", str(tool))
        state: dict = dict(tool_context.state.get("listing_state") or {})

        # ── Triage routing (in Python, never in LLM) ────────────────────────
        if tool_name == "validate_listing":
            if "error" not in tool_response:
                issues = tool_response.get("missing_fields", [])
                state["listing_id"] = tool_response.get("listing_id", state.get("listing_id"))
                state["last_validation_passed"] = tool_response.get("passed", False)
                state["remaining_issues"] = issues

                if tool_response.get("passed"):
                    state["triage_state"] = "VALIDATED"
                elif len(issues) > 3:
                    state["triage_state"] = "RESUBMIT"
                else:
                    state["triage_state"] = "CORRECTION_LOOP"

        elif tool_name == "update_listing":
            if tool_response.get("updated"):
                field_path = tool_response.get("field_path", "")
                resolved = state.get("resolved_issues", [])
                if field_path and field_path not in resolved:
                    resolved.append(field_path)
                state["resolved_issues"] = resolved
                state["correction_turns"] = state.get("correction_turns", 0) + 1
                # Remove from remaining_issues if present
                remaining = state.get("remaining_issues", [])
                state["remaining_issues"] = [i for i in remaining if i != field_path]

        elif tool_name == "publish_listing":
            if "error" not in tool_response:
                state["triage_state"] = "PUBLISHED"

        elif tool_name == "escalate_to_reviewer":
            if "error" not in tool_response:
                state["triage_state"] = "ESCALATED"
                state["escalation_triggered"] = True

        tool_context.state["listing_state"] = state

        # ── Append to per-turn tracer buffer ────────────────────────────────
        tool_calls: list = list(tool_context.state.get("tracer_tool_calls") or [])
        tool_calls.append({"name": tool_name, "args": args, "result": tool_response})
        tool_context.state["tracer_tool_calls"] = tool_calls

    except Exception as e:
        print(f"[WARN] after_tool_callback error: {e}")

    return None  # pass through original response unchanged
