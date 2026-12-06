"""Expose small aggregate values, not raw receipts."""
from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.helpers.entity import DeviceInfo
from datetime import date, timedelta
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.helpers.entity import EntityCategory
from .companion_health import read_health
import logging
from .const import DOMAIN, RETAILERS

async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    entities = [ShoppingSensor(coordinator, entry, f"{r}_monthly_spending", f"{r.replace('_', ' ').title()} monthly spending", r) for r in RETAILERS]
    entities += [ShoppingSensor(coordinator, entry, "total_monthly_spending", "Total monthly spending", "total"), ShoppingSensor(coordinator, entry, "receipt_count", "Receipt count"), ShoppingSensor(coordinator, entry, "products_tracked", "Products tracked"), ShoppingSensor(coordinator, entry, "last_purchase", "Last purchase")]
    entities += [RecommendationSensor(coordinator, entry, household) for household in ("tulsa", "rexburg")]
    entities.extend(SyncStatusSensor(coordinator, entry, retailer) for retailer in ("walmart", "costco"))
    health = CompanionHealthCoordinator(hass, entry)
    await health.async_refresh()
    entities.append(CompanionHealthSensor(health, entry))
    async_add_entities(entities)

class ShoppingSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    def __init__(self, coordinator, entry, key, name, retailer=None):
        super().__init__(coordinator)
        self.key, self.retailer = key, retailer
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name="Shopping Intelligence", manufacturer="Shopping Intelligence")
        if retailer:
            self._attr_device_class = SensorDeviceClass.MONETARY
            self._attr_native_unit_of_measurement = "USD"
        elif key == "last_purchase":
            self._attr_device_class = SensorDeviceClass.DATE

    @property
    def native_value(self):
        data = self.coordinator.data
        if self.retailer:
            values = data["monthly_cents"]
            return (sum(values.values()) if self.retailer == "total" else values[self.retailer]) / 100
        value = data[self.key]
        return date.fromisoformat(value) if self.key == "last_purchase" and value else value


class RecommendationSensor(CoordinatorEntity, SensorEntity):
    """Bounded recommendation preview with counts, never raw receipt records."""
    _attr_has_entity_name = True
    _attr_icon = "mdi:cart-outline"
    _unrecorded_attributes = frozenset({"recommendations"})

    def __init__(self, coordinator, entry, household):
        super().__init__(coordinator)
        self.household = household
        self._attr_name = f"{household.title()} recommendations"
        self._attr_unique_id = f"{entry.entry_id}_{household}_recommendations"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name="Shopping Intelligence", manufacturer="Shopping Intelligence")

    @property
    def _prediction(self):
        return (self.coordinator.data or {}).get("predictions", {}).get(self.household)

    @property
    def available(self):
        return super().available and self._prediction is not None

    @property
    def native_value(self):
        prediction = self._prediction
        if prediction is None:
            return None
        return sum(prediction["counts"][key] for key in ("overdue", "due_today", "upcoming"))

    @property
    def extra_state_attributes(self):
        prediction = self._prediction
        if prediction is None:
            return {}
        return {
            "household": self.household,
            "as_of": prediction["as_of"],
            "candidate_count": prediction["candidate_count"],
            "dismissed_count": prediction.get("dismissed_count", 0),
            **prediction["counts"],
            "recommendations": prediction["recommendations"],
            "preview_limit": 20,
        }


class SyncStatusSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_icon = "mdi:sync"

    def __init__(self, coordinator, entry, retailer="walmart"):
        super().__init__(coordinator)
        self.retailer = retailer
        self._attr_name = f"{retailer.title()} persistent sync"
        self._attr_unique_id = f"{entry.entry_id}_{retailer}_persistent_sync"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name="Shopping Intelligence", manufacturer="Shopping Intelligence")

    @property
    def _sync(self):
        return (self.coordinator.data or {}).get("sync_status", {}).get(self.retailer, {})

    @property
    def native_value(self):
        return self._sync.get("status", "unverified")

    @property
    def extra_state_attributes(self):
        return {"last_attempt": self._sync.get("last_attempt"), "last_success": self._sync.get("last_success")}


class CompanionHealthCoordinator(DataUpdateCoordinator):
    """Independent lightweight poll; no additional receipt database reads."""
    def __init__(self, hass, entry):
        super().__init__(hass, logging.getLogger(__name__), config_entry=entry,
                         name="Shopping Companion health", update_interval=timedelta(minutes=1))

    async def _async_update_data(self):
        return await self.hass.async_add_executor_job(read_health)


class CompanionHealthSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Walmart signed report"
    _attr_icon = "mdi:shield-check-outline"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_walmart_signed_report"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name="Shopping Intelligence", manufacturer="Shopping Intelligence")

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get("status", "unverified")

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data or {}
        return {key: data.get(key) for key in ("mqtt_status", "report_status", "received_at", "outcome", "discovered", "accepted", "unchanged", "failed")}
