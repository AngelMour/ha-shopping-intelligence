"""Shopping Intelligence alpha: local receipt import and aggregate sensors."""
import voluptuous as vol
from homeassistant.const import Platform
from homeassistant.core import SupportsResponse
from homeassistant.util import dt as dt_util
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from .const import DOMAIN, RETAILERS
from .coordinator import ShoppingCoordinator
from .review_api import HouseholdReviewView, ACTIVE, REGISTERED, TOKEN_HASH, new_token

PLATFORMS = [Platform.SENSOR, Platform.BUTTON]

async def async_setup_entry(hass, entry):
    coordinator = ShoppingCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def import_receipt(call):
        try:
            await hass.async_add_executor_job(coordinator.store.import_receipt, dict(call.data["receipt"]))
        except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
            raise HomeAssistantError("Invalid receipt payload") from exc
        await coordinator.async_request_refresh()

    # Receipt imports are administrative; no retailer credentials or automatic list edits.
    from homeassistant.helpers.service import async_register_admin_service
    async_register_admin_service(hass, DOMAIN, "import_receipt", import_receipt,
                                 schema=vol.Schema({vol.Required("receipt"): dict}))
    async def delete_receipt(call):
        if not call.data["confirm"]:
            raise HomeAssistantError("Explicit confirmation is required")
        removed = await hass.async_add_executor_job(
            coordinator.store.delete_receipt, call.data["retailer"], call.data["receipt_id"]
        )
        if not removed:
            raise HomeAssistantError("Receipt not found")
        await coordinator.async_request_refresh()

    async_register_admin_service(
        hass, DOMAIN, "delete_receipt", delete_receipt,
        schema=vol.Schema({
            vol.Required("retailer"): vol.In(RETAILERS),
            vol.Required("receipt_id"): vol.All(str, vol.Length(min=1)),
            vol.Required("confirm"): bool,
        }),
    )
    async def lookup_receipt(call):
        return await hass.async_add_executor_job(
            coordinator.store.lookup_receipt, call.data["retailer"], call.data["receipt_id"]
        )

    async_register_admin_service(
        hass, DOMAIN, "lookup_receipt", lookup_receipt,
        schema=vol.Schema({
            vol.Required("retailer"): vol.In(RETAILERS),
            vol.Required("receipt_id"): vol.All(str, vol.Length(min=1, max=128)),
        }),
        supports_response=SupportsResponse.ONLY,
    )
    async def household_review(call):
        return await hass.async_add_executor_job(
            coordinator.store.household_review, call.data["limit"], call.data["offset"], call.data["household"]
        )

    async_register_admin_service(
        hass, DOMAIN, "household_review", household_review,
        schema=vol.Schema({
            vol.Optional("limit", default=25): vol.All(int, vol.Range(min=1, max=100)),
            vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0)),
            vol.Optional("household", default="unknown"): vol.In(("tulsa", "rexburg", "unknown")),
        }),
        supports_response=SupportsResponse.ONLY,
    )

    async def set_receipt_household(call):
        data = call.data
        if not data["confirm"]:
            raise HomeAssistantError("Explicit confirmation is required")
        household = None if data["household"] == "restore_source" else data["household"]
        try:
            result = await hass.async_add_executor_job(
                coordinator.store.set_household_override, data["retailer"],
                data["receipt_id"], household, data["expected_household"]
            )
        except ValueError as exc:
            raise HomeAssistantError("Receipt missing or classification changed; review again") from exc
        await coordinator.async_request_refresh()
        return result

    async_register_admin_service(
        hass, DOMAIN, "set_receipt_household", set_receipt_household,
        schema=vol.Schema({
            vol.Required("retailer"): vol.In(RETAILERS),
            vol.Required("receipt_id"): vol.All(str, vol.Length(min=1, max=128)),
            vol.Required("household"): vol.In(("tulsa", "rexburg", "unknown", "restore_source")),
            vol.Required("expected_household"): vol.In(("tulsa", "rexburg", "unknown")),
            vol.Required("confirm"): bool,
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def search_product_history(call):
        from .product_history import search_history
        return await hass.async_add_executor_job(
            search_history, coordinator.store.path, call.data["household"],
            call.data["retailer"], call.data["query"], call.data["limit"]
        )

    async_register_admin_service(
        hass, DOMAIN, "search_product_history", search_product_history,
        schema=vol.Schema({
            vol.Required("household"): vol.In(("tulsa", "rexburg")),
            vol.Required("retailer"): vol.In(RETAILERS),
            vol.Required("query"): vol.All(str, vol.Length(min=1, max=120)),
            vol.Optional("limit", default=5): vol.All(int, vol.Range(min=1, max=10)),
        }),
        supports_response=SupportsResponse.ONLY,
    )

    async def get_recommendations(call):
        return await hass.async_add_executor_job(
            coordinator.store.recommendations, call.data["household"],
            dt_util.now().date().isoformat(), call.data["limit"]
        )

    async_register_admin_service(
        hass, DOMAIN, "get_recommendations", get_recommendations,
        schema=vol.Schema({
            vol.Required("household"): vol.In(("tulsa", "rexburg")),
            vol.Optional("limit", default=20): vol.All(int, vol.Range(min=1, max=100)),
        }),
        supports_response=SupportsResponse.ONLY,
    )
    async def record_sync(call):
        try:
            await hass.async_add_executor_job(
                coordinator.store.record_sync, call.data["retailer"],
                call.data["status"], dt_util.utcnow().isoformat()
            )
        except ValueError as exc:
            raise HomeAssistantError("Invalid synchronization status") from exc
        await coordinator.async_request_refresh()

    async_register_admin_service(hass, DOMAIN, "record_sync", record_sync,
        schema=vol.Schema({
            vol.Required("retailer"): vol.In(RETAILERS),
            vol.Required("status"): vol.In(("ok", "failed")),
        }))

    async def dismiss_recommendation(call):
        data = call.data
        today = dt_util.now().date().isoformat()
        try:
            await hass.async_add_executor_job(coordinator.store.dismiss,
                data["household"], data["retailer"], data["product_key"],
                data["last_purchase"].isoformat(), today, data["days"])
        except ValueError as exc:
            raise HomeAssistantError("Invalid recommendation dismissal") from exc
        await coordinator.async_refresh()

    async_register_admin_service(hass, DOMAIN, "dismiss_recommendation", dismiss_recommendation,
        schema=vol.Schema({
            vol.Required("household"): vol.In(("tulsa", "rexburg")),
            vol.Required("retailer"): vol.In(RETAILERS),
            vol.Required("product_key"): vol.All(str, vol.Length(min=1, max=128)),
            vol.Required("last_purchase"): cv.date,
            vol.Optional("days", default=7): vol.All(int, vol.Range(min=1, max=90)),
        }))

    async def restore_recommendations(call):
        await hass.async_add_executor_job(coordinator.store.restore_dismissals, call.data["household"])
        await coordinator.async_refresh()

    async_register_admin_service(hass, DOMAIN, "restore_recommendations", restore_recommendations,
        schema=vol.Schema({vol.Required("household"): vol.In(("tulsa", "rexburg"))}))
    async def configure_household_review(call):
        options = dict(entry.options)
        if call.data["enabled"]:
            token, fingerprint = new_token()
            options[TOKEN_HASH] = fingerprint
            result = {"enabled": True, "review_token": token}
        else:
            options.pop(TOKEN_HASH, None)
            result = {"enabled": False}
        hass.config_entries.async_update_entry(entry, options=options)
        return result

    async_register_admin_service(
        hass, DOMAIN, "configure_household_review", configure_household_review,
        schema=vol.Schema({vol.Required("enabled"): bool}),
        supports_response=SupportsResponse.ONLY,
    )
    state = hass.data.setdefault(DOMAIN, {})
    if not state.get(REGISTERED):
        hass.http.register_view(HouseholdReviewView())
        state[REGISTERED] = True
    state[ACTIVE] = (entry, coordinator)
    return True

async def async_unload_entry(hass, entry):
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        hass.data.get(DOMAIN, {}).pop(ACTIVE, None)
        hass.services.async_remove(DOMAIN, "configure_household_review")
        hass.services.async_remove(DOMAIN, "import_receipt")
        hass.services.async_remove(DOMAIN, "delete_receipt")
        hass.services.async_remove(DOMAIN, "lookup_receipt")
        hass.services.async_remove(DOMAIN, "household_review")
        hass.services.async_remove(DOMAIN, "set_receipt_household")
        hass.services.async_remove(DOMAIN, "search_product_history")
        hass.services.async_remove(DOMAIN, "get_recommendations")
        hass.services.async_remove(DOMAIN, "record_sync")
        hass.services.async_remove(DOMAIN, "dismiss_recommendation")
        hass.services.async_remove(DOMAIN, "restore_recommendations")
        return True
    return False
