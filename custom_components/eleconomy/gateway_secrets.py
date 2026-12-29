"""Private HA storage; flow results and config-entry representations carry no secrets."""

import re

from homeassistant.helpers.storage import Store


def _store(hass, reference):
    if not isinstance(reference, str) or re.fullmatch(r"[a-f0-9]{32}", reference) is None:
        raise ValueError("Invalid credential reference")
    return Store(hass, 1, f"eleconomy.gateway.{reference}", private=True, atomic_writes=True)


async def store_gateway(hass, reference, meter, bearer, *, client_id=None):
    data = {"meter": meter, "bearer": bearer} if client_id is None else {
        "meter": meter, "client_id": client_id, "client_secret": bearer}
    await _store(hass, reference).async_save(data)


async def load_gateway(hass, reference):
    return await _store(hass, reference).async_load()


async def remove_gateway(hass, reference):
    await _store(hass, reference).async_remove()
