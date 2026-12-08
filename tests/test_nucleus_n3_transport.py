"""Opt-in acceptance probe: native HA socket, disposable synthetic nucleus."""

import asyncio
import json
import os
from functools import partial

import pytest

pytest.importorskip("homeassistant")

from aiohttp import ClientSession, WSMsgType
from aiohttp._websocket.writer import WebSocketWriter
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components import websocket_api as ws

from custom_components.eleconomy.nucleus.store import Stale
from tests import test_ha
from tests.test_nucleus_n2 import J, Lab

setup_ha = test_ha.setup_ha
pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.ha,
    pytest.mark.skipif(os.environ.get("ELECONOMY_N3_TRANSPORT") != "1",
                       reason="Opt-in N3 acceptance gate for the native transport"),
]


async def test_native_websocket_does_not_send_a_queued_response_after_cut(
        setup_ha, tmp_path, monkeypatch):
    hass, url = await setup_ha()
    access = await test_ha.token(hass, "Synthetic transport administrator", GROUP_ID_ADMIN)
    lab = Lab(tmp_path / "transport.sqlite")

    def seed():
        lab.price()
        lab.put([(0, 24, 5)])
        lab.close()
        return lab.store.prepared_read("grid", J)

    prepared = await hass.async_add_executor_job(seed)
    stalled, resume, queued, rejected = (asyncio.Event() for _ in range(4))
    handoffs = []
    cut_committed = False
    send_frame = WebSocketWriter.send_frame

    async def observe_frame(writer, message, opcode, *args, **kwargs):
        frame = json.loads(message) if opcode == WSMsgType.TEXT else {}
        if frame.get("type") == "pong" and frame.get("id") == 2:
            stalled.set()
            await resume.wait()
        if frame.get("type") == "result" and frame.get("id") in (1, 3) and frame["success"]:
            handoffs.append((frame["id"], cut_committed))
        await send_frame(writer, message, opcode, *args, **kwargs)

    # Test instrumentation at aiohttp frame handoff only. Core's queue,
    # writer, command dispatch, auth and socket all run unmodified.
    monkeypatch.setattr(WebSocketWriter, "send_frame", observe_frame)

    @ws.websocket_command({"type": "eleconomy/n3_transport_probe"})
    @ws.async_response
    async def probe(_hass, connection, msg):
        ws.require_admin(connection)
        serial = msg["id"]
        try:
            # Synchronous test fixture, not a proposed HA runtime adapter.
            lab.store.deliver(prepared, lambda report: connection.send_result(
                serial, {"synthetic_kwh": str(report.view.kwh)}))
        except Stale:
            connection.send_error(serial, "stale", "Synthetic cutoff committed")
            rejected.set()
        else:
            if serial == 3:
                queued.set()

    ws.async_register_command(hass, probe)
    async with ClientSession() as session, asyncio.timeout(10):
        async with session.ws_connect(f"{url}/api/websocket") as socket:
            assert (await socket.receive_json())["type"] == "auth_required"
            await socket.send_json({"type": "auth", "access_token": access})
            assert (await socket.receive_json())["type"] == "auth_ok"
            await socket.send_json({"type": "eleconomy/n3_transport_probe", "id": 1})
            assert (await socket.receive_json())["result"] == {"synthetic_kwh": "5"}

            try:
                await socket.send_json({"type": "ping", "id": 2})
                await stalled.wait()
                await socket.send_json({"type": "eleconomy/n3_transport_probe", "id": 3})
                await queued.wait()
                assert handoffs == [(1, False)]

                await hass.async_add_executor_job(partial(lab.store.simulate_erase, lab.at(24), era=0))
                cut_committed = True
                assert (await hass.async_add_executor_job(lab.store.read, "grid", J)).view.kwh is None
                await socket.send_json({"type": "eleconomy/n3_transport_probe", "id": 4})
                await rejected.wait()
            finally:
                resume.set()

            assert (await socket.receive_json())["type"] == "pong"
            response = await socket.receive_json()
            if response["id"] == 3:
                after_cut = await socket.receive_json()
            else:
                after_cut = response
            assert after_cut["id"] == 4 and after_cut["error"]["code"] == "stale"
            assert (3, True) not in handoffs, "Core sent an old response still queued at the erase commit"
