"""Authentication against Govee's app API."""

from __future__ import annotations

import hashlib
import logging
import time
import uuid
from typing import Any

import aiohttp

from ..const import (
    APP_VERSION,
    AUTH_URL,
    USER_AGENT,
    VERIFICATION_URL,
)

_LOGGER = logging.getLogger(__name__)

# Govee answers HTTP 200 and puts this in the body when it wants an emailed code.
STATUS_VERIFICATION_REQUIRED = 454
VERIFICATION_TYPE_LOGIN = 8


class GoveeApiError(Exception):
    """Raised when the Govee API returns an error."""


class GoveeAuthError(Exception):
    """Raised when Govee rejects the credentials."""


class GoveeVerificationRequired(GoveeAuthError):
    """Raised when the login needs a code Govee sends by email."""


def _base_headers(client_id: str) -> dict[str, str]:
    return {
        "clientType": "1",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "iotVersion": "0",
        "clientId": client_id,
        "User-Agent": USER_AGENT,
        "appVersion": APP_VERSION,
        "timestamp": str(int(time.time() * 1000)),
    }


def generate_client_id() -> str:
    """Generate the client id the Govee app uses (md5 of a UUID and timestamp)."""
    seed = f"{uuid.uuid4()}{int(time.time() * 1000)}"
    return hashlib.md5(seed.encode(), usedforsecurity=False).hexdigest()


class GoveeAuth:
    """Owns the login lifecycle for one Govee account."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        email: str,
        password: str,
        client_id: str | None = None,
        access_token: str | None = None,
        account_id: str | None = None,
        account_topic: str | None = None,
    ) -> None:
        self._session = session
        self.email = email
        self.password = password
        self.client_id = client_id or generate_client_id()
        self.access_token = access_token
        self.account_id = account_id
        self.account_topic = account_topic

    @property
    def headers(self) -> dict[str, str]:
        """Return headers for an authenticated request."""
        headers = _base_headers(self.client_id)
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"
        return headers

    async def login(self, code: str | None = None) -> None:
        """Log in with the account's credentials and, if Govee asked, a code."""
        payload = {
            "email": self.email,
            "password": self.password,
            "client": self.client_id,
        }
        if code:
            payload["code"] = code
        async with self._session.post(
            AUTH_URL, json=payload, headers=_base_headers(self.client_id)
        ) as response:
            data = await _json(response)
        if response.status >= 500:
            raise GoveeApiError(f"Govee login is unavailable (HTTP {response.status})")
        message = str(data.get("message") or data.get("msg") or "Login failed")
        if data.get("status") == STATUS_VERIFICATION_REQUIRED:
            raise GoveeVerificationRequired(message)
        client = data.get("client") or data.get("data") or {}
        if response.status >= 400 or not client.get("token"):
            raise GoveeAuthError(message)
        self._apply_login(client)

    async def request_code(self) -> None:
        """Ask Govee to email the code a login needs."""
        async with self._session.post(
            VERIFICATION_URL,
            json={"type": VERIFICATION_TYPE_LOGIN, "email": self.email},
            headers=_base_headers(self.client_id),
        ) as response:
            data = await _json(response)
        if response.status >= 400:
            raise GoveeApiError(f"Govee did not send a code (HTTP {response.status})")
        if data.get("status") not in (None, 200):
            # An earlier code may still be valid, so let the user try it.
            _LOGGER.warning("Govee may not have sent a login code: %s", data.get("message"))

    async def ensure_valid(self) -> None:
        """Log in when there is no token.

        A stored token is used until Govee rejects it. Replacing it early would
        ask accounts with email verification for a new code each time.
        """
        if not self.access_token:
            await self.login()

    def _apply_login(self, client: dict[str, Any]) -> None:
        self.access_token = client["token"]
        # Govee sends the account id as a number; Home Assistant ids are strings.
        if client.get("accountId"):
            self.account_id = str(client["accountId"])
        self.account_topic = client.get("topic") or self.account_topic
        self.client_id = client.get("clientId") or self.client_id

    def token_data(self) -> dict[str, Any]:
        """Return the token fields to persist in the config entry."""
        return {
            "access_token": self.access_token,
            "client_id": self.client_id,
            "account_id": self.account_id,
            "account_topic": self.account_topic,
        }


async def _json(response: aiohttp.ClientResponse) -> dict[str, Any]:
    try:
        data = await response.json(content_type=None)
    except aiohttp.ContentTypeError, ValueError:
        return {}
    return data if isinstance(data, dict) else {}
