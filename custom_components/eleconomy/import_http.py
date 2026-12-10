"""Use the authenticated HTTP body rather than traceable WebSocket messages."""

import asyncio
import csv
import json
import re
import sqlite3

from aiohttp import web
from homeassistant.components.http import HomeAssistantView, KEY_HASS_USER

from .api import _wire
from .engine.file_import import MAX_ENCODED, METER

BODY_MAX = MAX_ENCODED + 1024
ENTRY = re.compile(r"[a-zA-Z0-9_-]{1,64}")
RECEIPT = re.compile(r"[a-f0-9]{64}")


class ImportView(HomeAssistantView):
    name = "api:eleconomy:history_import"
    url = "/api/eleconomy/history_import"

    def __init__(self, hass):
        self.hass = hass

    def response(self, message, status=200):
        return web.json_response(_wire(message), status=status, headers={"Cache-Control": "no-store"})

    async def post(self, request):
        user = request[KEY_HASS_USER]
        if not user.is_admin:
            return self.response({"error": "administrator_required"}, 403)
        if request.content_type != "application/json" or request.headers.get("Content-Encoding", "identity") != "identity":
            return self.response({"error": "invalid_file"}, 400)
        if request.content_length is not None and request.content_length > BODY_MAX:
            return self.response({"error": "file_too_large"}, 413)
        entry = next(iter(self.hass.config_entries.async_entries("eleconomy")), None)
        runtime = getattr(entry, "runtime_data", None)
        if runtime is None or runtime.stopping.is_set() or runtime.scope != "grid_import":
            return self.response({"error": "unavailable"}, 409)
        if runtime.file_lock.locked():
            return self.response({"error": "import_busy"}, 409)
        reset = runtime.history_reset
        async with runtime.file_lock:
            try:
                body = bytearray()
                async with asyncio.timeout(15):
                    async for chunk in request.content.iter_chunked(64*1024):
                        if len(body) + len(chunk) > BODY_MAX:
                            return self.response({"error": "file_too_large"}, 413)
                        body.extend(chunk)
                data = await self.hass.async_add_executor_job(json.loads, body)
                if (not isinstance(data, dict) or set(data) - {"entry", "csv", "meter", "attested", "receipt", "filename", "correct"}
                        or not isinstance(data.get("entry"), str) or not ENTRY.fullmatch(data["entry"])
                        or data["entry"] != entry.entry_id or not isinstance(data.get("meter"), str)
                        or not METER.fullmatch(data["meter"]) or type(data.get("attested")) is not bool
                        or not data["attested"] or not isinstance(data.get("csv"), str)
                        or len(data["csv"]) > MAX_ENCODED or type(data.get("correct", False)) is not bool):
                    raise ValueError
                filename = data.get("filename")
                if filename is not None and (not isinstance(filename, str) or len(filename) > 80):
                    raise ValueError
                receipt = data.get("receipt")
                if "receipt" in data and (not isinstance(receipt, str) or not RECEIPT.fullmatch(receipt)):
                    raise ValueError
                async with runtime.rate_lock:
                    if (not user.is_admin or runtime.stopping.is_set() or runtime.history_reset is not reset
                            or getattr(entry, "runtime_data", None) is not runtime):
                        return self.response({"error": "unavailable"}, 409)
                    remote = runtime.remote
                    reference = (entry.options or entry.data).get("remote", {}).get("credential_id")
                    if (remote.credential_id if remote else None) != reference:
                        return self.response({"error": "unavailable"}, 409)
                    # Do not let a disconnected upload cancel the transaction's
                    # ownership or cause unload to release the writer prematurely.
                    job = self.hass.async_add_executor_job(
                        runtime.file_import.run, runtime.store, data["csv"], data["meter"],
                        remote.credentials.meter if remote else None, runtime.now(), user.id, receipt, filename,
                        data.get("correct", False),
                    )
                    try:
                        result = await asyncio.shield(job)
                    except asyncio.CancelledError:
                        result = await job
                        if result.get("imported"):
                            runtime.notify("days")
                        raise
                    if result.get("imported"):
                        runtime.notify("days")
                if receipt is not None and not result.get("stale"):
                    await runtime.refresh_imports()
                if (not user.is_admin or runtime.stopping.is_set() or runtime.history_reset is not reset
                        or getattr(entry, "runtime_data", None) is not runtime):
                    return self.response({"error": "unavailable"}, 409)
                return self.response(result, 409 if result.get("stale") else 200)
            except (ValueError, UnicodeError, OverflowError, csv.Error, RecursionError, TimeoutError):
                return self.response({"error": "invalid_file"}, 400)
            except (OSError, sqlite3.Error):
                return self.response({"error": "storage_unavailable"}, 503)
