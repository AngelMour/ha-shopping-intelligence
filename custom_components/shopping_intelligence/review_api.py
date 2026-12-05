"""Narrow capability endpoint for the optional local Companion receipt review."""
import hashlib
import hmac
import json
import secrets

from aiohttp import web
from homeassistant.components.http import HomeAssistantView

DOMAIN = "shopping_intelligence"
ACTIVE = "household_review_active"
REGISTERED = "household_review_view_registered"
TOKEN_HASH = "household_review_token_hash"
HOUSEHOLDS = ("unknown", "tulsa", "rexburg")
RETAILERS = ("walmart", "costco", "sams_club")


def token_hash(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def new_token():
    token = secrets.token_hex(32)
    return token, token_hash(token)


def authorized(header, expected):
    if not isinstance(expected, str) or len(expected) != 64:
        return False
    if not isinstance(header, str) or not header.startswith("Bearer "):
        return False
    token = header[7:]
    if len(token) != 64 or any(c not in "0123456789abcdef" for c in token):
        return False
    return hmac.compare_digest(token_hash(token), expected)


class HouseholdReviewView(HomeAssistantView):
    url = "/api/shopping_intelligence/household_review"
    name = "api:shopping_intelligence:household_review"
    requires_auth = False

    async def post(self, request):
        hass = request.app["hass"]
        active = hass.data.get(DOMAIN, {}).get(ACTIVE)
        if active is None:
            return self.json({"error": "unavailable"}, status_code=503)
        entry, coordinator = active
        if not authorized(request.headers.get("Authorization"), entry.options.get(TOKEN_HASH)):
            return self.json({"error": "denied"}, status_code=403)
        if request.content_type != "application/json" or request.content_length is None or not 0 < request.content_length <= 4096:
            return self.json({"error": "invalid_request"}, status_code=400)
        try:
            data = await request.json()
            if not isinstance(data, dict):
                raise ValueError()
            operation = data.get("operation")
            if operation == "review" and {"operation", "household", "limit", "offset"} <= set(data) <= {"operation", "household", "limit", "offset", "filters", "include_suggestions"}:
                if type(data.get("include_suggestions",False)) is not bool:
                    raise ValueError()
                result = await hass.async_add_executor_job(
                    coordinator.store.household_review, data["limit"], data["offset"], data["household"], data.get("filters"), data.get("include_suggestions",False))
            elif operation == "calibration" and set(data) == {"operation"}:
                result = await hass.async_add_executor_job(coordinator.store.household_calibration)
            elif operation == "suggestions" and set(data) == {"operation", "limit", "offset"}:
                result = await hass.async_add_executor_job(
                    coordinator.store.household_suggestions, data["limit"], data["offset"])
            elif operation == "items" and set(data) == {"operation", "retailer", "receipt_id", "limit", "offset"}:
                result = await hass.async_add_executor_job(
                    coordinator.store.household_receipt_items, data["retailer"], data["receipt_id"], data["limit"], data["offset"])
            elif operation == "assign" and set(data) == {"operation", "retailer", "receipt_id", "household", "expected_household", "confirm"}:
                if (data["confirm"] is not True or data["retailer"] not in RETAILERS
                    or not isinstance(data["receipt_id"], str) or not 1 <= len(data["receipt_id"]) <= 128
                    or data["household"] not in (*HOUSEHOLDS, "restore_source")
                    or data["expected_household"] not in HOUSEHOLDS):
                    raise ValueError()
                household = None if data["household"] == "restore_source" else data["household"]
                result = await hass.async_add_executor_job(
                    coordinator.store.set_household_override, data["retailer"], data["receipt_id"],
                    household, data["expected_household"])
                await coordinator.async_request_refresh()
            else:
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            return self.json({"error": "invalid_or_stale_request"}, status_code=400)
        response = self.json(result)
        response.headers["Cache-Control"] = "no-store"
        return response
