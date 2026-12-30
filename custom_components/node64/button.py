"""Buttons: Check jetzt ausführen, Zertifikat erneuern, Daten aktualisieren."""
from __future__ import annotations

from collections.abc import Iterable
from urllib.parse import quote

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Node64Error
from .coordinator import Node64ConfigEntry, Node64Coordinator
from .entity import Node64Entity, setup_discovery
from .helpers import api_error, as_list, can_run_check, check_ident, check_label, find_check, ident, label
from .security import ensure_write_allowed

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: Node64ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    setup_discovery(entry, async_add_entities, _build)


def _build(c: Node64Coordinator) -> Iterable[Node64Entity]:
    yield ApiButton(c, "refresh", "refresh", "node", None, None, EntityCategory.DIAGNOSTIC, "mdi:refresh")
    for chk in as_list(c.data.get("checks"), "checks"):
        if (cid := check_ident(chk)) and can_run_check(chk):
            yield CheckRunButton(c, cid, check_label(chk))
    for cert in as_list(c.data.get("certs"), "certs"):
        cid = ident(cert)
        if cid and cert.get("id") is not None:
            yield ApiButton(
                c, f"cert_{cid}_renew", ("cert_renew", label(cert)), "certs",
                f"/api/certs/{quote(str(cert['id']), safe='')}/renew", None, EntityCategory.CONFIG, "mdi:certificate",
            )


class ApiButton(Node64Entity, ButtonEntity):
    def __init__(self, coordinator, uid, key, group, path, body, category, icon) -> None:
        super().__init__(coordinator, uid, key, group)
        self._path = path
        self._body = body
        self._attr_entity_category = category
        self._attr_icon = icon

    async def async_press(self) -> None:
        if self._path:
            ensure_write_allowed(self.coordinator)
            try:
                await self.coordinator.api.post(self._path, self._body)
            except Node64Error as err:
                raise api_error(err) from err
        await self.coordinator.async_request_refresh()


class CheckRunButton(ApiButton):
    """Push-Checks werden von außen gepingt; sie lassen sich nicht manuell ausführen."""

    def __init__(self, coordinator, cid: str, name: str) -> None:
        super().__init__(coordinator, f"check_{cid}_run", ("check_run", name), "healthchecks",
                         None, None, None, "mdi:play-circle")
        self._cid = cid

    @property
    def available(self) -> bool:
        item = find_check(self.coordinator.data, self._cid)
        return super().available and item is not None and can_run_check(item)

    async def async_press(self) -> None:
        ensure_write_allowed(self.coordinator)
        item = find_check(self.coordinator.data, self._cid)
        if not self.available or item is None:
            raise api_error(Node64Error("Check nicht ausführbar"))
        token = ident(item)
        try:
            await self.coordinator.api.post(f"/api/checks/{quote(token, safe='')}/run")
        except Node64Error as err:
            raise api_error(err) from err
        await self.coordinator.async_request_refresh()
