"""Expose small aggregate values, not raw receipts."""
from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.helpers.entity import DeviceInfo
from datetime import date
from .const import DOMAIN, RETAILERS

async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    entities = [ShoppingSensor(coordinator, entry, f"{r}_monthly_spending", f"{r.replace('_', ' ').title()} monthly spending", r) for r in RETAILERS]
    entities += [ShoppingSensor(coordinator, entry, "total_monthly_spending", "Total monthly spending", "total"), ShoppingSensor(coordinator, entry, "receipt_count", "Receipt count"), ShoppingSensor(coordinator, entry, "products_tracked", "Products tracked"), ShoppingSensor(coordinator, entry, "last_purchase", "Last purchase")]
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
