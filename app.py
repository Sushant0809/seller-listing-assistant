"""
Seller Listing Assistant — Streamlit UI
Run: streamlit run app.py
"""
import asyncio
import json
import os

import streamlit as st
from dotenv import load_dotenv
from google.genai.types import Content, Part

load_dotenv()

from agent import create_agent, get_runner, get_session_service, APP_NAME
from session_state import create_session_id, initial_session_state
from tracer import Tracer

# ── Page config ───────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Seller Listing Assistant",
    page_icon="🛒",
    layout="wide",
)

# ── Async helper (Streamlit has no native async support) ──────────────────────

def run_async(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# ── Session initialisation ────────────────────────────────────────────────────

def init_session():
    if "session_id" not in st.session_state:
        st.session_state.session_id = create_session_id()
        st.session_state.user_id = "seller_001"
        st.session_state.messages = []   # [{role, content, tool_calls, listing_state}]
        st.session_state.agent = create_agent()
        st.session_state.runner = get_runner(st.session_state.agent)
        st.session_state.svc = get_session_service()
        st.session_state.tracer = Tracer(st.session_state.session_id)

        run_async(
            st.session_state.svc.create_session(
                app_name=APP_NAME,
                user_id=st.session_state.user_id,
                session_id=st.session_state.session_id,
                state=initial_session_state(st.session_state.session_id),
            )
        )


async def _run_turn(user_message: str):
    svc = st.session_state.svc
    runner = st.session_state.runner
    sid = st.session_state.session_id
    uid = st.session_state.user_id

    # Clear per-turn tool buffer
    session = await svc.get_session(app_name=APP_NAME, user_id=uid, session_id=sid)
    session.state["tracer_tool_calls"] = []

    assistant_text = ""
    try:
        async for event in runner.run_async(
            user_id=uid,
            session_id=sid,
            new_message=Content(role="user", parts=[Part(text=user_message)]),
        ):
            if event.is_final_response():
                if event.content and event.content.parts:
                    assistant_text = event.content.parts[0].text or ""
    except Exception as e:
        assistant_text = f"Agent error: {e}. Your session is preserved — please try again."

    session = await svc.get_session(app_name=APP_NAME, user_id=uid, session_id=sid)
    tool_calls = list(session.state.get("tracer_tool_calls") or [])
    listing_state = dict(session.state.get("listing_state") or {})
    return assistant_text, tool_calls, listing_state


# ── Sidebar — session info + listing state ────────────────────────────────────

def render_sidebar():
    with st.sidebar:
        st.title("🛒 Session Info")
        st.code(st.session_state.session_id, language=None)

        if st.button("New Session", use_container_width=True):
            for key in list(st.session_state.keys()):
                del st.session_state[key]
            st.rerun()

        st.divider()

        # Show latest listing state
        messages = st.session_state.get("messages", [])
        if messages:
            last = messages[-1]
            state = last.get("listing_state", {})
            if state:
                st.subheader("Listing State")

                triage = state.get("triage_state", "PENDING")
                color = {
                    "PENDING": "🟡",
                    "RESUBMIT": "🔴",
                    "CORRECTION_LOOP": "🟠",
                    "VALIDATED": "🟢",
                    "PUBLISHED": "✅",
                    "ESCALATED": "🔵",
                }.get(triage, "⚪")
                st.markdown(f"**Status:** {color} `{triage}`")

                st.markdown(f"**Validation passed:** {'✅' if state.get('last_validation_passed') else '❌'}")
                st.markdown(f"**Correction turns:** {state.get('correction_turns', 0)}")

                remaining = state.get("remaining_issues", [])
                if remaining:
                    st.markdown("**Remaining issues:**")
                    for issue in remaining:
                        st.markdown(f"- `{issue}`")

                resolved = state.get("resolved_issues", [])
                if resolved:
                    st.markdown("**Resolved:**")
                    for r in resolved:
                        st.markdown(f"- ~~`{r}`~~")
        else:
            st.caption("Listing state will appear here after first message.")

        st.divider()
        st.caption("Tip: paste your listing as JSON to get started.")


# ── Main chat area ─────────────────────────────────────────────────────────────

def render_chat():
    st.title("Seller Listing Assistant")
    st.caption("Get your product listing published through natural conversation.")

    # Render message history
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

            # Show tool call trace in expander for assistant messages
            if msg["role"] == "assistant" and msg.get("tool_calls"):
                with st.expander(f"🔍 Trace — {len(msg['tool_calls'])} tool call(s)"):
                    for tc in msg["tool_calls"]:
                        st.markdown(f"**`{tc['name']}()`**")
                        col1, col2 = st.columns(2)
                        with col1:
                            st.caption("Args")
                            st.json(tc.get("args", {}))
                        with col2:
                            st.caption("Result")
                            st.json(tc.get("result", {}))
                        st.divider()

    # Chat input
    if user_input := st.chat_input("Paste your listing JSON or describe your product…"):
        # Render user message immediately
        with st.chat_message("user"):
            st.markdown(user_input)
        st.session_state.messages.append({
            "role": "user",
            "content": user_input,
            "tool_calls": [],
            "listing_state": {},
        })

        # Run agent turn
        with st.chat_message("assistant"):
            with st.spinner("Thinking…"):
                assistant_text, tool_calls, listing_state = run_async(
                    _run_turn(user_input)
                )
            st.markdown(assistant_text)

            if tool_calls:
                with st.expander(f"🔍 Trace — {len(tool_calls)} tool call(s)"):
                    for tc in tool_calls:
                        st.markdown(f"**`{tc['name']}()`**")
                        col1, col2 = st.columns(2)
                        with col1:
                            st.caption("Args")
                            st.json(tc.get("args", {}))
                        with col2:
                            st.caption("Result")
                            st.json(tc.get("result", {}))
                        st.divider()

        # Store + trace
        st.session_state.tracer.flush(
            user_msg=user_input,
            tool_calls=tool_calls,
            assistant_msg=assistant_text,
            listing_state=listing_state,
        )
        st.session_state.messages.append({
            "role": "assistant",
            "content": assistant_text,
            "tool_calls": tool_calls,
            "listing_state": listing_state,
        })

        # Stop input if terminal state reached
        triage = listing_state.get("triage_state", "PENDING")
        if triage in {"PUBLISHED", "ESCALATED"}:
            st.success(f"Session complete — listing is **{triage}**. Start a new session to list another product.")

        st.rerun()


# ── Entry point ───────────────────────────────────────────────────────────────

init_session()
render_sidebar()
render_chat()
