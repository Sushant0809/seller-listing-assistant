import uuid


def create_session_id() -> str:
    return f"SES-{uuid.uuid4().hex[:6].upper()}"


def initial_listing_state() -> dict:
    return {
        "listing_id": None,
        "triage_state": "PENDING",       # PENDING | RESUBMIT | CORRECTION_LOOP | VALIDATED | PUBLISHED | ESCALATED
        "remaining_issues": [],
        "resolved_issues": [],
        "last_validation_passed": False,
        "correction_turns": 0,
        "escalation_triggered": False,
    }


def initial_session_state(session_id: str) -> dict:
    return {
        "session_id": session_id,
        "listing_state": initial_listing_state(),
        "tracer_tool_calls": [],          # tool calls for current turn, flushed each turn
        "conversation_summary": "",       # summary of pruned older turns
    }
