"""Only add the panel. Meter, tariffs and consent live on the Eleconomy page."""

from uuid import uuid4

from homeassistant.config_entries import ConfigFlow


class EleconomyFlow(ConfigFlow, domain="eleconomy"):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id("eleconomy-03")
        self._abort_if_unique_id_configured()
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")
        if self.hass.config.time_zone != "Europe/Paris":
            return self.async_abort(reason="timezone")
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title="Eleconomy", data={"candidate_03": uuid4().hex})
