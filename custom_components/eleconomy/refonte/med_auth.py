"""Client credentials for MyElectricalData V2. Access tokens stay in memory."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from math import ceil
import re
import time

from ..engine.gateways import Credentials, GatewayError

API = "https://www.v2.myelectricaldata.fr/api"
LAST_TIMESTAMP = int(datetime(9999, 12, 30, tzinfo=timezone.utc).timestamp())
DEFAULT_TOKEN_TTL = 3600  # The documented response may omit expires_in.


@dataclass(frozen=True)
class Account:
    meter: str = field(repr=False)
    client_secret: str = field(repr=False)
    client_id: str = field(default="", repr=False)

    def __post_init__(self):
        if not isinstance(self.meter, str) or not re.fullmatch(r"[0-9]{14}", self.meter):
            raise ValueError("meter")
        if not isinstance(self.client_id, str) or not re.fullmatch(r"[!-~]{0,256}", self.client_id):
            raise ValueError("identity")
        if not isinstance(self.client_secret, str) or not re.fullmatch(r"[!-~]{1,4096}", self.client_secret):
            raise ValueError("identity")

    @property
    def binding(self):
        return sha256(self.meter.encode("ascii")).hexdigest()

    @classmethod
    def restore(cls, raw):
        if not raw:
            return None
        return cls(raw.get("meter"), raw.get("client_secret", raw.get("bearer")), raw.get("client_id", ""))


def configured_account(form, previous):
    if form.get("consent") is not True:
        raise ValueError("consent")
    # Omitted fields use the private store. No credential is read back by the browser.
    meter = form.get("meter") or (previous.meter if previous else "")
    secret = form.get("client_secret") or (previous.client_secret if previous else "")
    identifier = form.get("client_id") or (previous.client_id if previous else "")
    if not identifier:
        raise ValueError("client_required")
    if not secret:
        raise ValueError("secret_required")
    return Account(meter, secret, identifier)


def retry_delay(raw, now):
    if isinstance(raw, str) and 0 < len(raw) < 80:
        try:
            if raw.isascii() and raw.isdigit():
                seconds = min(int(raw), LAST_TIMESTAMP - int(now))
            else:
                value = parsedate_to_datetime(raw)
                if value.utcoffset() is None:
                    return None
                seconds = ceil(value.timestamp()) - int(now)
            return max(0, seconds)
        except (ValueError, TypeError, OverflowError):
            return None
    return None


def retry_at(error, now):
    raw = error.get("retry_at")
    if isinstance(raw, str) and len(raw) < 50:
        try:
            value = datetime.fromisoformat(raw)
            if value.utcoffset() is not None:
                return max(0, ceil(value.timestamp()) - int(now))
        except (ValueError, OverflowError):
            pass
    return None


def provider_wait(wait, payload, now):
    """Do not renew a token or retry a curve before either deadline."""
    data = payload if isinstance(payload, dict) else {}
    error = data.get("error")
    nested = retry_at(error, now) if isinstance(error, dict) else None
    return max(wait or 0, nested or 0, retry_at(data, now) or 0) or None


class Session:
    """One memory-only token per validated account, used by the serialized remote flow."""

    def __init__(self, transport, *, clock=time.time, monotonic=time.monotonic):
        self.transport = transport
        self.clock = clock
        self.monotonic = monotonic
        self.clear()

    def clear(self):
        self.account = self.token = None
        self.token_until = 0

    async def authorization(self, account):
        if not account.client_id:
            raise GatewayError("client_required")
        if self.account == account and self.token and self.monotonic() < self.token_until:
            return self.token
        started = self.monotonic()
        try:
            status, wait, payload = await self.transport.post_token(
                API+"/accounts/token", {"grant_type": "client_credentials",
                                        "client_id": account.client_id, "client_secret": account.client_secret})
        except GatewayError:
            raise
        except Exception:
            raise GatewayError("temporary") from None
        wait = provider_wait(wait, payload, self.clock())
        if status in (400, 401, 403, 422):
            raise GatewayError("identity", wait)
        if status == 429 or (status == 200 and wait):
            raise GatewayError("limited", wait)
        if status != 200:
            raise GatewayError("temporary", wait)
        if not isinstance(payload, dict) or str(payload.get("token_type")).casefold() != "bearer":
            raise GatewayError("invalid_payload")
        try:
            token = Credentials(account.meter, payload.get("access_token")).bearer
        except ValueError:
            raise GatewayError("invalid_payload") from None
        raw_ttl = payload.get("expires_in")
        ttl = (min(int(raw_ttl), 86400)
               if re.fullmatch(r"[1-9][0-9]{0,8}", str(raw_ttl)) else DEFAULT_TOKEN_TTL)
        self.account, self.token = account, token
        self.token_until = started + ttl - min(30, ttl/10)
        return token

    async def get(self, account, url, *, params=None, headers=None):
        for attempt in range(2):
            token = await self.authorization(account)
            try:
                status, wait, payload = await self.transport.get_json(
                    url, params=params or {}, headers={"Accept": "application/json",
                                                      **(headers or {}), "Authorization": "Bearer " + token})
            except GatewayError:
                raise
            except Exception:
                raise GatewayError("temporary") from None
            if status != 401:
                return status, wait, payload
            self.clear()
            wait = provider_wait(wait, payload, self.clock())
            if wait or attempt:
                raise GatewayError("identity" if not wait else "limited", wait)
        raise AssertionError("unreachable")

    async def verify_meter(self, account):
        """Check account ownership without reading consumption or importing anything."""
        status, wait, payload = await self.get(account, API+"/pdl")
        wait = provider_wait(wait, payload, self.clock())
        if status == 429:
            raise GatewayError("limited", wait)
        if status in (403, 404):
            raise GatewayError("forbidden", wait)
        if status != 200:
            raise GatewayError("temporary", wait)
        rows = payload.get("data") if isinstance(payload, dict) and payload.get("success") is True else None
        if not isinstance(rows, list):
            raise GatewayError("invalid_payload")
        row = next((p for p in rows if isinstance(p, dict) and p.get("usage_point_id") == account.meter), None)
        if row is None or row.get("is_active") is False:
            raise GatewayError("forbidden")
