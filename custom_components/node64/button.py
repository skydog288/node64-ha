"""Buttons: Check jetzt ausführen, Zertifikat erneuern, Daten aktualisieren."""
from __future__ import annotations

from collections.abc import Iterable
from urllib.parse import quote

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import Node64Error
from .const import DOMAIN
from .coordinator import Node64Coordinator
from .entity import Node64Entity, setup_discovery
from .helpers import as_list, ident, label


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    setup_discovery(entry, async_add_entities, _build)


def _build(c: Node64Coordinator) -> Iterable[Node64Entity]:
    yield ApiButton(c, "refresh", "refresh", "node", None, None, EntityCategory.DIAGNOSTIC, "mdi:refresh")
    for chk in as_list(c.data.get("checks"), "checks"):
        token = chk.get("token") or ident(chk)
        if token:
            yield ApiButton(
                c, f"check_{token}_run", ("check_run", label(chk)), "healthchecks",
                f"/api/checks/{quote(str(token), safe='')}/run", None, None, "mdi:play-circle",
            )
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
            try:
                await self.coordinator.api.post(self._path, self._body)
            except Node64Error as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="api_error",
                    translation_placeholders={"error": str(err)},
                ) from err
        await self.coordinator.async_request_refresh()
