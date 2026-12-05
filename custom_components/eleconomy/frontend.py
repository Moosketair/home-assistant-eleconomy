"""HA frontend registration; only packaged public assets are served."""

import json
from pathlib import Path
import re

from aiohttp import web

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import callback

DOMAIN = "eleconomy"
ROOT = Path(__file__).with_name("ui")
ACTIVE = "eleconomy.frontend.active"
FILES = frozenset({
    "eleconomy.js", "eleconomy.svg", "eleconomy-light.svg", "eleconomy-dark.svg",
    "icon.svg", "icon-light.svg", "icon-oled.svg", "icon-transparent.svg",
    "icon-mono.svg", "icon-24.svg",
})


class Assets(HomeAssistantView):
    """Same-origin static assets (no user data and no arbitrary paths)."""

    url = "/eleconomy-assets/{name}"
    name = "eleconomy:assets"
    requires_auth = False

    def __init__(self, hass):
        self.hass = hass

    async def get(self, request, name):
        if ACTIVE not in self.hass.data or name not in FILES:
            raise web.HTTPNotFound
        return web.FileResponse(ROOT / name, headers={"Cache-Control": "no-cache"})


def _version():
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))["version"]
    if not re.fullmatch(r"[a-f0-9]{16}", version) or not (ROOT / "eleconomy.js").is_file():
        raise ValueError("Invalid Eleconomy frontend bundle")
    return version


async def register(hass):
    if ACTIVE in hass.data:
        return
    version = await hass.async_add_executor_job(_version)
    url = f"/eleconomy-assets/eleconomy.js?v={version}"
    await panel_custom.async_register_panel(
        hass, frontend_url_path=DOMAIN, webcomponent_name="eleconomy-panel",
        sidebar_title="Eleconomy", sidebar_icon="eleconomy:brand", module_url=url,
        require_admin=True,
    )
    try:
        frontend.add_extra_js_url(hass, url)
    except Exception:
        frontend.async_remove_panel(hass, DOMAIN)
        raise
    hass.data[ACTIVE] = url


@callback
def unregister(hass):
    if url := hass.data.pop(ACTIVE, None):
        frontend.remove_extra_js_url(hass, url)
        frontend.async_remove_panel(hass, DOMAIN)
