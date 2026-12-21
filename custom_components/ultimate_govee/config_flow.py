"""Config and options flows for the Ultimate Govee integration."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api.auth import (
    GoveeApiError,
    GoveeAuth,
    GoveeAuthError,
    GoveeVerificationRequired,
    generate_client_id,
)
from .api.cloud import GoveeCloud
from .const import (
    CONF_CLIENT_ID,
    CONF_CODE,
    CONF_EMAIL,
    CONF_ENABLE_BLE,
    CONF_ENABLE_EFFECTS,
    CONF_ENABLE_IOT,
    CONF_ENABLE_LAN,
    CONF_ENABLE_TAP_TO_RUNS,
    CONF_IGNORED_DEVICES,
    CONF_LAN_SCAN_INTERVAL,
    CONF_PASSWORD,
    CONF_POLL_INTERVAL,
    DOMAIN,
    MAX_POLL_INTERVAL,
    MIN_POLL_INTERVAL,
)
from .options import GoveeOptions

_LOGGER = logging.getLogger(__name__)

VERIFICATION_REQUIRED = "verification_required"


class UltimateGoveeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Log in to a Govee account."""

    VERSION = 1

    _auth: GoveeAuth

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Ask for the account credentials."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._auth = GoveeAuth(
                async_get_clientsession(self.hass),
                email=user_input[CONF_EMAIL],
                password=user_input[CONF_PASSWORD],
                client_id=generate_client_id(),
            )
            error = await self._async_login()
            if error is None:
                return await self._async_finish()
            if error == VERIFICATION_REQUIRED:
                return await self.async_step_verify()
            errors["base"] = error

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_EMAIL): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> FlowResult:
        """Start reauthentication after a rejected token."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Ask for the password again."""
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        if entry is None:
            return self.async_abort(reason="reauth_failed")
        errors: dict[str, str] = {}
        if user_input is not None:
            self._auth = GoveeAuth(
                async_get_clientsession(self.hass),
                email=entry.data[CONF_EMAIL],
                password=user_input[CONF_PASSWORD],
                # Govee remembers a verified client, so keep the same id.
                client_id=entry.data.get(CONF_CLIENT_ID),
            )
            error = await self._async_login()
            if error is None:
                return await self._async_finish()
            if error == VERIFICATION_REQUIRED:
                return await self.async_step_verify()
            errors["base"] = error

        return self.async_show_form(
            step_id="reauth_confirm",
            description_placeholders={CONF_EMAIL: entry.data[CONF_EMAIL]},
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            errors=errors,
        )

    async def async_step_verify(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Ask for the login code Govee emailed."""
        errors: dict[str, str] = {}
        if user_input is not None:
            error = await self._async_login(user_input[CONF_CODE].strip())
            if error is None:
                return await self._async_finish()
            errors["base"] = error

        return self.async_show_form(
            step_id="verify",
            description_placeholders={CONF_EMAIL: self._auth.email},
            data_schema=vol.Schema({vol.Required(CONF_CODE): str}),
            errors=errors,
        )

    async def _async_login(self, code: str | None = None) -> str | None:
        """Log in and check the token works; return an error key on failure."""
        try:
            # A code works once. Keep the token it bought if a later call failed.
            if not self._auth.access_token:
                await self._auth.login(code)
            await GoveeCloud(async_get_clientsession(self.hass), self._auth).get_devices()
        except GoveeVerificationRequired:
            return "invalid_code" if code is not None else await self._async_request_code()
        except GoveeAuthError:
            return "invalid_code" if code is not None else "invalid_auth"
        except GoveeApiError, aiohttp.ClientError, TimeoutError:
            return "cannot_connect"
        except Exception:
            _LOGGER.exception("Unexpected error validating Govee credentials")
            return "unknown"
        return None

    async def _async_request_code(self) -> str:
        """Have Govee email a code; return the error key that describes the result."""
        try:
            await self._auth.request_code()
        except GoveeApiError, aiohttp.ClientError, TimeoutError:
            return "cannot_connect"
        return VERIFICATION_REQUIRED

    async def _async_finish(self) -> FlowResult:
        """Create the entry, or update the one being reauthenticated."""
        data = {CONF_PASSWORD: self._auth.password, **self._auth.token_data()}
        if self.source == SOURCE_REAUTH:
            entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
            if entry is None:
                return self.async_abort(reason="reauth_failed")
            account_id = self._auth.account_id
            if entry.unique_id and account_id and str(entry.unique_id) != account_id:
                return self.async_abort(reason="wrong_account")
            self.hass.config_entries.async_update_entry(entry, data={**entry.data, **data})
            await self.hass.config_entries.async_reload(entry.entry_id)
            return self.async_abort(reason="reauth_successful")

        await self.async_set_unique_id(self._auth.account_id)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=self._auth.account_id or self._auth.email,
            data={CONF_EMAIL: self._auth.email, **data},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return UltimateGoveeOptionsFlow()


class UltimateGoveeOptionsFlow(OptionsFlow):
    """Tune transport and polling behaviour."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Show the options form."""
        if user_input is not None:
            normalized = GoveeOptions.from_mapping(user_input).as_dict()
            return self.async_create_entry(title="", data=normalized)

        options = GoveeOptions.from_entry(self.config_entry)
        ignored = sorted(options.ignored_devices)
        coordinator = getattr(self.config_entry, "runtime_data", None)
        devices = getattr(coordinator, "devices", {})
        device_options = [
            selector.SelectOptionDict(
                value=device.device_id,
                label=f"{device.name} ({device.sku})",
            )
            for device in sorted(devices.values(), key=lambda item: item.name.lower())
        ]
        known_ids = {option["value"] for option in device_options}
        device_options.extend(
            selector.SelectOptionDict(value=device_id, label=f"{device_id} (ignored)")
            for device_id in ignored
            if device_id not in known_ids
        )
        schema = vol.Schema(
            {
                vol.Optional(CONF_IGNORED_DEVICES, default=ignored): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=device_options,
                        multiple=True,
                        custom_value=True,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_ENABLE_EFFECTS,
                    default=options.enable_effects,
                ): bool,
                vol.Optional(
                    CONF_ENABLE_TAP_TO_RUNS,
                    default=options.enable_tap_to_runs,
                ): bool,
                vol.Optional(
                    CONF_ENABLE_BLE,
                    default=options.enable_ble,
                ): bool,
                vol.Optional(
                    CONF_ENABLE_LAN,
                    default=options.enable_lan,
                ): bool,
                vol.Optional(
                    CONF_ENABLE_IOT,
                    default=options.enable_iot,
                ): bool,
                vol.Optional(
                    CONF_POLL_INTERVAL,
                    default=options.poll_interval,
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=MIN_POLL_INTERVAL,
                        max=MAX_POLL_INTERVAL,
                        mode=selector.NumberSelectorMode.BOX,
                        unit_of_measurement="s",
                    )
                ),
                vol.Optional(
                    CONF_LAN_SCAN_INTERVAL,
                    default=options.lan_scan_interval,
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=MIN_POLL_INTERVAL,
                        max=MAX_POLL_INTERVAL,
                        mode=selector.NumberSelectorMode.BOX,
                        unit_of_measurement="s",
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
