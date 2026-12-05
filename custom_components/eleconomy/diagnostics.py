"""Minimal operational diagnostics; no sources, readings or timestamps."""


async def async_get_config_entry_diagnostics(hass, entry):
    runtime = getattr(entry, "runtime_data", None)
    if runtime is None or runtime.stopping.is_set():
        return {"mode": "local", "loaded": False}
    return {"loaded": True, **await runtime.diagnostic()}
