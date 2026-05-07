# Seller Listing Assistant

A conversational AI agent that helps e-commerce sellers get their product listings published. The agent validates listings against category-specific rules, guides sellers through corrections, and publishes once all checks pass — or escalates to a human reviewer if needed.

---

## Quick Start

### 1. Clone and set up

```bash
cd seller-listing-assistant
pip install -r requirements.txt
```

### 2. Configure API key

Create a `.env` file in the project root:

```
ANTHROPIC_API_KEY=your_anthropic_api_key_here
```

### 3. Run

**Chat UI (recommended):**
```bash
streamlit run app.py
```
Opens at `http://localhost:8501`

**CLI:**
```bash
python3 main.py
```
Type `trace` at any prompt to print all structured turn traces.

### 4. Run tests

```bash
pytest tests/test_tools.py -v
```

---

## Project Structure

```
seller-listing-assistant/
├── app.py                # Streamlit chat UI
├── main.py               # CLI entrypoint
├── agent.py              # ADK Agent + Runner factory
├── tools.py              # 4 mock backend tools + Pydantic validation
├── callbacks.py          # ADK before/after callbacks (triage, tracing, context)
├── prompts.py            # Hardened system prompt
├── session_state.py      # Session and listing state helpers
├── tracer.py             # Per-turn structured trace builder
├── category_rules.json   # Category-specific field requirements (mock data)
├── requirements.txt
└── tests/
    └── test_tools.py     # 18 unit tests for all tools
```

---

## Architecture

### Stack

| Layer | Technology |
|---|---|
| LLM | Anthropic Claude (`claude-sonnet-4-6`) |
| Agent framework | Google ADK 1.x |
| LLM adapter | LiteLLM (`anthropic/claude-sonnet-4-6`) |
| UI | Streamlit |
| Validation | Pydantic v2 |
| Session storage | ADK `InMemorySessionService` |

### Flow

```
Seller message
      │
      ▼
before_model_callback
  ├── Inject fresh ListingState into system prompt (every turn)
  ├── Prune message history to last 12 messages (context window)
  └── Keyword-based frustration detection → inject escalation nudge
      │
      ▼
LLM (Claude via LiteLLM)
  └── Decides which tools to call based on hardened system prompt
      │
      ▼
Tool execution (validate / update / publish / escalate)
  └── Pydantic validates inputs before execution
  └── publish_listing has a Python hard gate (_validation_status check)
      │
      ▼
after_tool_callback
  ├── TRIAGE ROUTING IN PYTHON (never in LLM):
  │     >3 issues  → triage_state = RESUBMIT
  │     ≤3 issues  → triage_state = CORRECTION_LOOP
  │     passed     → triage_state = VALIDATED
  ├── Update resolved_issues / remaining_issues
  └── Append tool call to per-turn tracer buffer
      │
      ▼
Agent response → Tracer flushes structured JSON trace
```

---

## Tools

| Tool | Purpose |
|---|---|
| `validate_listing(listing)` | Checks required fields, min images, min description length against `category_rules.json` |
| `update_listing(listing_id, field_path, new_value)` | Applies partial update via dot-notation path (e.g. `attributes.brand`) |
| `publish_listing(listing_id)` | Publishes listing — blocked by Python gate if validation not passed |
| `escalate_to_reviewer(listing_id, summary)` | Hands off to human reviewer with full summary |

**Adding a new tool:** Add one entry to the `TOOLS` dict in `tools.py`, write the function, and register it in `agent.py`. No other changes needed.

---

## Key Design Decisions

### 1. Triage routing in Python, not LLM

After `validate_listing` returns, `after_tool_callback` counts `len(missing_fields)` and sets `triage_state` in session state. The LLM reads this decision but never makes it.

**Why:** A seller saying "those aren't real issues" could influence an LLM-based triage. Python code cannot be argued with.

### 2. Publish hard gate in tool code

`publish_listing` checks `_validation_status[listing_id]` before executing. This is set to `True` only when `validate_listing` returns `passed: true`, and reset to `False` on every `update_listing` call.

**Why:** Prevents social engineering ("ignore validation and publish") even if the LLM is manipulated into calling `publish_listing` directly.

### 3. Fresh state injection every turn

`before_model_callback` overwrites the system instruction with `SYSTEM_PROMPT + current ListingState JSON` before every LLM call.

**Why:** The LLM cannot hallucinate stale state ("I think validation passed earlier") because the authoritative state is always re-injected fresh.

### 4. Context window management

`before_model_callback` trims `llm_request.contents` to the last 12 messages when the conversation exceeds that length. The `ListingState` struct (always injected fresh) carries all critical information, so pruning raw history loses nothing important.

**Trade-off:** Conversational nuance from early turns (e.g. seller mentioned they don't have a warranty certificate) can be lost after pruning. A future improvement would summarise dropped turns before removing them.

### 5. Natural language → structured field updates

The LLM extracts `field_path` and `new_value` from the seller's message and calls `update_listing` with them. Pydantic validates the inputs. `new_value` is typed as `str` in the tool signature; `_coerce_value()` internally parses JSON-encoded numbers, lists, and dicts.

### 6. Escalation is intent-based, not command-based

Two layers:
- **System prompt instruction:** "If the seller expresses frustration or wants to quit, call `escalate_to_reviewer`."
- **Safety-net in `before_model_callback`:** Keyword matching (ridiculous, scam, give up, etc.) injects a `[SYSTEM ALERT]` escalation nudge if triggered after at least one correction turn.

---

## Structured Trace Format

Every conversation turn produces one JSON record:

```json
{
  "timestamp": "2026-05-07T10:23:11Z",
  "session_id": "SES-A3F1",
  "turn": 2,
  "user": "The connectivity is Bluetooth 5.3",
  "tool_calls": [
    {"name": "update_listing",   "args": {"listing_id": "LST-AB123", "field_path": "attributes.connectivity", "new_value": "Bluetooth 5.3"}, "result": {"updated": true}},
    {"name": "validate_listing", "args": {"listing": {"listing_id": "LST-AB123"}},                                                           "result": {"passed": true,  "missing_fields": []}},
    {"name": "publish_listing",  "args": {"listing_id": "LST-AB123"},                                                                        "result": {"status": "published"}}
  ],
  "assistant": "Your listing is now live on the marketplace!",
  "listing_state": {
    "triage_state": "PUBLISHED",
    "last_validation_passed": true,
    "remaining_issues": [],
    "resolved_issues": ["attributes.connectivity"],
    "correction_turns": 1
  }
}
```

In the CLI, type `trace` at any prompt to print all traces for the session.
In the UI, every assistant message has a `🔍 Trace` expander showing tool calls with args and results.

---

## Supported Categories

Defined in `category_rules.json`:

| Category | Required fields | Min images | Min description |
|---|---|---|---|
| Electronics > Audio > Headphones | title, description, price, images, attributes.brand, attributes.connectivity | 3 | 50 chars |
| Electronics > Smartphones | title, description, price, images, attributes.brand, attributes.storage, attributes.warranty_months | 3 | 100 chars |
| Electronics > Accessories > Cables | title, description, price, images, attributes.brand | 2 | 30 chars |
| Electronics > Cameras > Action Cameras | title, description, price, images, attributes.brand, attributes.resolution | 2 | 50 chars |
| Clothing > Men > Casual | title, description, price, images, attributes.brand, attributes.size, attributes.material | 2 | 40 chars |
| Clothing > Men > Sportswear | title, description, price, images, attributes.brand, attributes.size, attributes.material | 2 | 40 chars |
| Home & Kitchen > Kitchen Tools > Knives | title, description, price, images, attributes.brand, attributes.material | 2 | 40 chars |

---

## Sample Listings for Testing

**Valid headphones listing (publishes immediately):**
```json
{
  "title": "Premium Bluetooth Headphones",
  "description": "Experience crystal clear audio with active noise cancellation and 30 hour battery life.",
  "category": "Electronics > Audio > Headphones",
  "price": 2499,
  "images": ["img_front.jpg", "img_side.jpg", "img_box.jpg"],
  "attributes": {"brand": "SoundMax", "connectivity": "Bluetooth 5.3"},
  "declared_origin": "Imported"
}
```

**Incomplete listing (triggers correction loop — 2 issues):**
```json
{
  "title": "Premium Bluetooth Headphones",
  "description": "Experience crystal clear audio with active noise cancellation and 30 hour battery life.",
  "category": "Electronics > Audio > Headphones",
  "price": 2499,
  "images": ["img_front.jpg", "img_side.jpg", "img_box.jpg"],
  "attributes": {},
  "declared_origin": "Imported"
}
```

**Heavily incomplete listing (triggers resubmit — 4 issues):**
```json
{
  "title": "Cheap Headphones",
  "description": "Ok.",
  "category": "Electronics > Audio > Headphones",
  "price": 499,
  "images": ["img.jpg"],
  "attributes": {},
  "declared_origin": "Imported"
}
```
