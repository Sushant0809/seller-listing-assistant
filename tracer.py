import json
from datetime import datetime, timezone


class Tracer:
    """Captures structured per-turn traces matching the required schema."""

    def __init__(self, session_id: str):
        self.session_id = session_id
        self.turn = 0
        self._all_traces: list[dict] = []

    def flush(
        self,
        user_msg: str,
        tool_calls: list[dict],
        assistant_msg: str,
        listing_state: dict,
    ) -> dict:
        trace = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "session_id": self.session_id,
            "turn": self.turn,
            "user": user_msg,
            "tool_calls": tool_calls,
            "assistant": assistant_msg,
            "listing_state": listing_state,
        }
        self._all_traces.append(trace)
        self.turn += 1
        return trace

    def all_traces(self) -> list[dict]:
        return self._all_traces

    def pretty(self, trace: dict) -> str:
        return json.dumps(trace, indent=2, default=str)
