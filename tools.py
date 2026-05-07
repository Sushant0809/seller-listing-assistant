import json
import uuid
import os
from typing import Any
from pydantic import BaseModel, ValidationError

# ── Load category rules ──────────────────────────────────────────────────────

_rules_path = os.path.join(os.path.dirname(__file__), "category_rules.json")
with open(_rules_path) as _f:
    CATEGORY_RULES: dict = json.load(_f)

# ── In-memory stores ─────────────────────────────────────────────────────────

_listings: dict[str, dict] = {}           # listing_id -> listing dict
_validation_status: dict[str, bool] = {}  # listing_id -> last passed status (hard publish gate)


# ── Helpers ──────────────────────────────────────────────────────────────────

def _get_nested(obj: dict, path: str) -> Any:
    """Traverse dot-notation path. Returns None if missing."""
    for key in path.split("."):
        if not isinstance(obj, dict) or key not in obj:
            return None
        obj = obj[key]
    return obj


def _set_nested(obj: dict, path: str, value: Any) -> None:
    """Set value at dot-notation path, creating intermediate dicts as needed."""
    keys = path.split(".")
    for key in keys[:-1]:
        if key not in obj or not isinstance(obj[key], dict):
            obj[key] = {}
        obj = obj[key]
    obj[keys[-1]] = value


def _coerce_value(raw: Any) -> Any:
    """Try to parse JSON-encoded values (numbers, lists, dicts) from strings."""
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return raw


# ── Pydantic input models ────────────────────────────────────────────────────

class ValidateListingInput(BaseModel):
    listing: dict

class UpdateListingInput(BaseModel):
    listing_id: str
    field_path: str
    new_value: str  # LLM always sends strings; _coerce_value handles type conversion

class PublishListingInput(BaseModel):
    listing_id: str

class EscalateInput(BaseModel):
    listing_id: str
    summary: str


# ── Tool 1: validate_listing ─────────────────────────────────────────────────

def validate_listing(listing: dict) -> dict:
    """Validate a listing against category-specific field requirements.
    For re-validation after updates, pass {"listing_id": "<id>"} and the stored version is used."""
    try:
        ValidateListingInput(listing=listing)
    except ValidationError as e:
        return {"error": "Invalid input", "detail": str(e)}

    listing_id = listing.get("listing_id")

    if listing_id and listing_id in _listings:
        # Re-validation: always use the latest stored version (has all updates applied)
        active_listing = _listings[listing_id]
    else:
        # New submission: generate ID, store it
        listing_id = f"LST-{uuid.uuid4().hex[:5].upper()}"
        listing["listing_id"] = listing_id
        active_listing = listing
        _listings[listing_id] = listing

    category = active_listing.get("category")
    rules = CATEGORY_RULES.get(category)
    if not rules:
        known = list(CATEGORY_RULES.keys())
        return {
            "listing_id": listing_id,
            "passed": False,
            "missing_fields": [f"Unknown or missing category '{category}'. Known categories: {known}"],
        }

    issues: list[str] = []

    # Check required fields
    for field_path in rules.get("required_fields", []):
        val = _get_nested(active_listing, field_path)
        if val is None or val == "" or val == []:
            issues.append(field_path)

    # Check min_images
    images = active_listing.get("images") or []
    min_images = rules.get("min_images", 0)
    if len(images) < min_images:
        issues.append(f"images (min {min_images} required, got {len(images)})")

    # Check min_description_length
    desc = active_listing.get("description") or ""
    min_desc = rules.get("min_description_length", 0)
    if len(desc) < min_desc:
        issues.append(f"description too short (min {min_desc} chars, got {len(desc)})")

    passed = len(issues) == 0
    _validation_status[listing_id] = passed  # update hard-gate state

    return {
        "listing_id": listing_id,
        "passed": passed,
        "missing_fields": issues,
    }


# ── Tool 2: update_listing ───────────────────────────────────────────────────

def update_listing(listing_id: str, field_path: str, new_value: str) -> dict:
    """Apply a partial update to a listing. field_path uses dot-notation (e.g. attributes.brand)."""
    try:
        UpdateListingInput(listing_id=listing_id, field_path=field_path, new_value=new_value)
    except ValidationError as e:
        return {"error": "Invalid input", "detail": str(e)}

    if listing_id not in _listings:
        return {"error": f"Listing '{listing_id}' not found. Call validate_listing first."}

    actual_value = _coerce_value(new_value)
    listing = _listings[listing_id]
    old_value = _get_nested(listing, field_path)
    _set_nested(listing, field_path, actual_value)
    _listings[listing_id] = listing

    # Invalidate publish gate until re-validation passes
    _validation_status[listing_id] = False

    return {
        "listing_id": listing_id,
        "field_path": field_path,
        "old_value": old_value,
        "new_value": actual_value,
        "updated": True,
    }


# ── Tool 3: publish_listing ──────────────────────────────────────────────────

def publish_listing(listing_id: str) -> dict:
    """Publish a validated listing to the marketplace catalog."""
    try:
        PublishListingInput(listing_id=listing_id)
    except ValidationError as e:
        return {"error": "Invalid input", "detail": str(e)}

    if listing_id not in _listings:
        return {"error": f"Listing '{listing_id}' not found."}

    # Hard gate: validation must have passed AFTER the last update
    if not _validation_status.get(listing_id, False):
        return {
            "error": "Cannot publish: listing has not passed validation. "
                     "Please fix all issues and re-run validate_listing first."
        }

    return {
        "listing_id": listing_id,
        "status": "published",
        "message": "Your listing is now live on the marketplace.",
    }


# ── Tool 4: escalate_to_reviewer ─────────────────────────────────────────────

def escalate_to_reviewer(listing_id: str, summary: str) -> dict:
    """Escalate a listing to a human reviewer."""
    try:
        EscalateInput(listing_id=listing_id, summary=summary)
    except ValidationError as e:
        return {"error": "Invalid input", "detail": str(e)}

    ticket_id = f"RVW-{uuid.uuid4().hex[:5].upper()}"
    return {
        "listing_id": listing_id,
        "ticket_id": ticket_id,
        "message": "Your listing has been sent for manual review. "
                   "A marketplace specialist will review it within 24 hours.",
    }


# ── Tool dispatcher (add new tools here only) ────────────────────────────────

TOOLS = {
    "validate_listing": validate_listing,
    "update_listing": update_listing,
    "publish_listing": publish_listing,
    "escalate_to_reviewer": escalate_to_reviewer,
}
