"""Login tests that run the real Govee clients through the flow and entry setup.

Only HTTP is faked. The responses use the shapes Govee's API returns, including
errors sent as HTTP 200 with the real status in the body.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from custom_components.ultimate_govee.const import DOMAIN

API = "https://app2.govee.com"
LOGIN_URL = f"{API}/account/rest/account/v2/login"
CODE_URL = f"{API}/account/rest/account/v1/verification"
DEVICES_URL = f"{API}/device/rest/devices/v1/list"
CERTIFICATE_URL = f"{API}/app/v1/account/iot/key"
CREDENTIALS = {"email": "user@example.com", "password": "secret"}


class FakeGovee:
    """Govee's account API, with switches for the states a login can meet."""

    def __init__(self, mocker: AiohttpClientMocker) -> None:
        self.password = "secret"
        self.code: str | None = None
        self.token = "token-1"
        self.http_status = 200
        self.logins: list[dict[str, Any]] = []
        self.codes_sent = 0
        mocker.post(LOGIN_URL, side_effect=self._login)
        mocker.post(CODE_URL, side_effect=self._send_code)
        mocker.post(DEVICES_URL, side_effect=self._devices)
        mocker.get(CERTIFICATE_URL, json={"status": 200, "data": {}})
        self._mocker = mocker

    def _reply(self, method: str, url: Any, body: dict[str, Any]) -> AiohttpClientMockResponse:
        return AiohttpClientMockResponse(method, url, status=self.http_status, json=body)

    async def _login(self, method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        self.logins.append(data)
        if self.http_status != 200:
            return self._reply(method, url, {})
        if data["password"] != self.password:
            return self._reply(
                method, url, {"status": 400, "message": "Incorrect user name or password"}
            )
        if self.code is not None and data.get("code") != self.code:
            return self._reply(method, url, {"status": 454, "message": "verification required"})
        client = {"token": self.token, "accountId": 1234567, "topic": "GA/topic"}
        return self._reply(method, url, {"status": 200, "client": client})

    async def _send_code(self, method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        assert data == {"type": 8, "email": CREDENTIALS["email"]}
        self.codes_sent += 1
        return self._reply(method, url, {"status": 200})

    async def _devices(self, method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        headers = self._mocker.mock_calls[-1][3]
        if headers["Authorization"] != f"Bearer {self.token}":
            return self._reply(method, url, {"status": 401, "message": "please login"})
        return self._reply(method, url, {"status": 200, "devices": []})


@pytest.fixture
def govee(aioclient_mock: AiohttpClientMocker) -> FakeGovee:
    """Serve Govee's account API from memory."""
    return FakeGovee(aioclient_mock)


@pytest.fixture(autouse=True)
def no_lan() -> Iterator[None]:
    """Keep setup from binding the real LAN discovery sockets."""
    with patch(
        "custom_components.ultimate_govee.api.lan.GoveeLan.async_start",
        side_effect=OSError("no network in tests"),
    ):
        yield


def _entry(**overrides: Any) -> MockConfigEntry:
    values: dict[str, Any] = {
        "domain": DOMAIN,
        "unique_id": "1234567",
        "data": {**CREDENTIALS, "access_token": "token-1", "client_id": "client-1"},
    }
    values.update(overrides)
    return MockConfigEntry(**values)


async def _submit_credentials(hass: Any, password: str = "secret") -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**CREDENTIALS, "password": password}
    )
    await hass.async_block_till_done()
    return result


async def test_login_creates_an_entry_that_sets_up(hass: Any, govee: FakeGovee) -> None:
    result = await _submit_credentials(hass)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    # Govee sends the account id as a number; Home Assistant requires a string.
    assert entry.unique_id == "1234567"


async def test_login_asks_for_the_emailed_code(hass: Any, govee: FakeGovee) -> None:
    govee.code = "123456"

    result = await _submit_credentials(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "verify"
    assert govee.codes_sent == 1

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": "000000"})
    assert result["step_id"] == "verify"
    assert result["errors"] == {"base": "invalid_code"}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": " 123456 "})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].state is ConfigEntryState.LOADED
    assert govee.codes_sent == 1
    # Govee ties the verification to the client id, so it must not change.
    assert {login["client"] for login in govee.logins} == {result["data"]["client_id"]}


@pytest.mark.parametrize(
    ("password", "http_status", "error"),
    [("wrong", 200, "invalid_auth"), ("secret", 503, "cannot_connect")],
)
async def test_login_failures_name_the_cause(
    hass: Any, govee: FakeGovee, password: str, http_status: int, error: str
) -> None:
    govee.http_status = http_status

    result = await _submit_credentials(hass, password)

    assert result["step_id"] == "user"
    assert result["errors"] == {"base": error}


async def test_expired_token_logs_in_again(hass: Any, govee: FakeGovee) -> None:
    govee.token = "token-2"
    entry = _entry()
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.data["access_token"] == "token-2"


async def test_expired_token_that_needs_a_code_starts_reauth(hass: Any, govee: FakeGovee) -> None:
    govee.token = "token-2"
    govee.code = "123456"
    entry = _entry()
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    # A background retry must not email a code nobody asked for.
    assert govee.codes_sent == 0
    [flow] = hass.config_entries.flow.async_progress()
    assert flow["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"password": "secret"})
    assert result["step_id"] == "verify"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"code": "123456"})
    await hass.async_block_till_done()

    assert result["reason"] == "reauth_successful"
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data["access_token"] == "token-2"
    assert {login["client"] for login in govee.logins} == {"client-1"}


async def test_setup_retries_when_govee_is_down(hass: Any, govee: FakeGovee) -> None:
    govee.http_status = 503
    entry = _entry(data=CREDENTIALS)
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)

    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_numeric_unique_id_is_repaired(hass: Any, govee: FakeGovee) -> None:
    entry = _entry(unique_id=1234567)
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    assert entry.unique_id == "1234567"

    result = await _submit_credentials(hass)
    assert result["reason"] == "already_configured"
