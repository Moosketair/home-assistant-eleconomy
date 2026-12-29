"""Authenticated, body-only API. Credentials never travel in URLs or WS traces."""

import asyncio
import json

from aiohttp import web
from homeassistant.components.http import HomeAssistantView, KEY_HASS_USER

from ..engine.gateways import GatewayError
from .file_import import FileProblem, MAX_BODY


class PanelView(HomeAssistantView):
    name = "api:eleconomy:panel"
    url = "/api/eleconomy/panel"
    requires_auth = True
    upload = False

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
            limit = MAX_BODY if self.upload else 32768
            async with asyncio.timeout(45 if self.upload else 12):
                async for part in request.content.iter_chunked(8192):
                    body.extend(part)
                    if len(body) > limit:
                        return answer({"error": "size"}, 413)
            data = await asyncio.to_thread(json.loads, body) if self.upload else json.loads(body)
            if not isinstance(data, dict) or (data.get("action") == "file_preview") != self.upload:
                return answer({"error": "invalid"}, 400)
            if not request[KEY_HASS_USER].is_admin or service.closed:
                return answer({"error": "admin"}, 403)
            return answer(await service.request(data, user_id=request[KEY_HASS_USER].id))
        except FileProblem as exc:
            return answer({"error": "file", "message": str(exc)}, 400)
        except GatewayError as exc:
            allowed = {"identity", "enedis_consent", "forbidden", "limited", "temporary", "invalid_payload"}
            code = exc.code if exc.code in allowed else "unavailable"
            body = {"error": code}
            if isinstance(exc.retry_after, int) and exc.retry_after > 0:
                body["retry_after"] = exc.retry_after
            return answer(body, 429 if code == "limited" else 503 if code == "temporary" else 400)
        except ValueError as exc:
            code = str(exc)
            allowed = {"meter", "slots", "time", "overlap", "contracts", "price", "date",
                       "meter_mismatch", "disconnect", "switch", "confirmation", "range", "consent", "expired",
                       "cycle_day", "client_required", "secret_required", "identity", "meter_changed"}
            return answer({"error": code if code in allowed else "invalid"}, 400)
        except Exception:
            return answer({"error": "unavailable"}, 503)


class UploadView(PanelView):
    """Keep the larger request allowance restricted to previewing one file."""

    name = "api:eleconomy:file"
    url = "/api/eleconomy/file"
    upload = True
