"""Shopping Intelligence alpha: local receipt import and aggregate sensors."""
import voluptuous as vol
from homeassistant.const import Platform
from homeassistant.core import SupportsResponse
from homeassistant.util import dt as dt_util
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from .const import DOMAIN, RETAILERS
from .coordinator import ShoppingCoordinator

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
        await coordinator.async_request_refresh()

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
        await coordinator.async_request_refresh()

    async_register_admin_service(hass, DOMAIN, "restore_recommendations", restore_recommendations,
        schema=vol.Schema({vol.Required("household"): vol.In(("tulsa", "rexburg"))}))
    return True

async def async_unload_entry(hass, entry):
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        hass.services.async_remove(DOMAIN, "import_receipt")
        hass.services.async_remove(DOMAIN, "delete_receipt")
        hass.services.async_remove(DOMAIN, "lookup_receipt")
        hass.services.async_remove(DOMAIN, "get_recommendations")
        hass.services.async_remove(DOMAIN, "record_sync")
        hass.services.async_remove(DOMAIN, "dismiss_recommendation")
        hass.services.async_remove(DOMAIN, "restore_recommendations")
        return True
    return False
