"""Update small aggregate values off the event loop."""
from datetime import timedelta
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from .database import PurchaseStore
import logging

class ShoppingCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, logging.getLogger(__name__), config_entry=entry,
                         name="Shopping Intelligence", update_interval=timedelta(minutes=15))
        self.store = PurchaseStore(hass.config.path("shopping_intelligence", "purchases.sqlite3"))

    def _read_dashboard(self, today):
        data = self.store.summary(today[:7])
        data["sync_status"] = self.store.sync_status()
        data["predictions"] = {}
        for household in ("tulsa", "rexburg"):
            try:
                data["predictions"][household] = self.store.recommendations(household, today, 20)
            except Exception:
                logging.getLogger(__name__).exception("Unable to calculate recommendations for %s", household)
                data["predictions"][household] = None
        return data

    async def _async_update_data(self):
        try:
            return await self.hass.async_add_executor_job(self._read_dashboard, dt_util.now().date().isoformat())
        except Exception as exc:
            raise UpdateFailed("Unable to read local purchase database") from exc
