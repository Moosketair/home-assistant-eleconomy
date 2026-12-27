"""Authenticated, body-only API. Credentials never travel in URLs or WS traces."""

import asyncio
import json

from aiohttp import web
from homeassistant.components.http import HomeAssistantView, KEY_HASS_USER


class PanelView(HomeAssistantView):
    name = "api:eleconomy:panel"
    url = "/api/eleconomy/panel"
    requires_auth = True

    def __init__(self, hass):
        self.hass = hass

    async def post(self, request):
        def answer(body, status=200):
            return web.json_response(body, status=status, headers={"Cache-Control": "no-store"})

        if not request[KEY_HASS_USER].is_admin:
            return answer({"error": "admin"}, 403)
        if request.content_type != "application/json" or request.headers.get("Content-Encoding", "identity") != "identity":
            return answer({"error": "invalid"}, 400)
        entry = next(iter(self.hass.config_entries.async_entries("eleconomy")), None)
        service = getattr(entry, "runtime_data", None)
        if not service:
            return answer({"error": "unavailable"}, 409)
        try:
            body = bytearray()
            async with asyncio.timeout(12):
                async for part in request.content.iter_chunked(8192):
                    body.extend(part)
                    if len(body) > 32768:
                        return answer({"error": "size"}, 413)
            data = json.loads(body)
            if not request[KEY_HASS_USER].is_admin or service.closed:
                return answer({"error": "admin"}, 403)
            return answer(await service.request(data))
        except ValueError as exc:
            code = str(exc)
            allowed = {"meter", "slots", "time", "overlap", "contracts", "price", "date",
                       "meter_mismatch", "disconnect", "switch", "confirmation", "range", "consent"}
            return answer({"error": code if code in allowed else "invalid"}, 400)
        except Exception:
            return answer({"error": "unavailable"}, 503)
