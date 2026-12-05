"""Narrow Mesures V2 provider adapters, independent of HA and transport."""

import asyncio
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Protocol

from .curves import parse_v2_curve
from .model import TEMPO_ZONE, number
from .remote_metadata import parse_contract, parse_indexes
from .tariffs import date_value


class GatewayError(Exception):
    """Only fixed, non-sensitive labels cross the transport boundary."""

    def __init__(self, code, retry_after=None):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


class Transport(Protocol):
    async def get_json(self, url, *, headers, params):
        """Return (HTTP status, bounded Retry-After seconds or None, decoded JSON)."""


@dataclass(frozen=True)
class DailyMeasurement:
    day: date
    kwh: Decimal


def _parse(payload, meter, start, end, *, med=False):
    try:
        if not isinstance(payload, dict) or payload.get("idPrm") != meter:
            raise ValueError
        if payload.get("pas") != "P1D" or payload.get("etapeMetier", "BRUT" if med else None) not in ("BEST", "BRUT"):
            raise ValueError
        if payload.get("typeValeur", "GLOBALE") != "GLOBALE":
            raise ValueError
        measure, = payload["grandeur"]
        if (measure.get("grandeurMetier"), measure.get("grandeurPhysique"), measure.get("unite")) != (
            "CONS", "EA", "Wh",
        ):
            raise ValueError
        points = measure["points"]
        if not isinstance(points, list) or len(points) > (end-start).days:
            raise ValueError
        result = {}
        for point in points:
            raw = point["d"]
            if len(raw) == 10:
                day = date_value(raw)
            else:
                clock = datetime.fromisoformat(raw)
                local = clock if clock.tzinfo is None else clock.astimezone(TEMPO_ZONE)
                if local.time() != time.min:
                    raise ValueError
                day = local.date()
            val = point["v"]
            if isinstance(val, bool) or not isinstance(val, (str, int, Decimal)) or len(str(val)) > 40:
                raise ValueError
            kwh = number(val) / 1000
            if kwh < 0 or day in result or not start <= day < end:
                raise ValueError
            result[day] = kwh
        return tuple(DailyMeasurement(day, kwh) for day, kwh in sorted(result.items()))
    except (AttributeError, ArithmeticError, KeyError, TypeError, ValueError):
        raise GatewayError("invalid_payload") from None


@dataclass(frozen=True)
class Credentials:
    meter: str = field(repr=False)
    bearer: str = field(repr=False)

    def __post_init__(self):
        if (not isinstance(self.meter, str) or re.fullmatch(r"[0-9]{14}", self.meter) is None
                or not isinstance(self.bearer, str) or re.fullmatch(r"[!-~]{1,4096}", self.bearer) is None):
            raise ValueError("Invalid gateway credentials")


class DailyGateway:
    name: str
    max_days: int

    def __init__(self, transport: Transport, credentials: Credentials):
        self._transport = transport
        self._credentials = credentials

    async def read_days(self, start: date, end: date):
        return await self.read("daily", start, end)

    async def read(self, kind, start, end, *, historical=False):
        if not 0 < (end-start).days <= (self.max_days if kind == "daily" else 7):
            raise ValueError("Unsupported gateway date window")
        url, params, extra = self.request(start.isoformat(), end.isoformat(), kind, historical)
        try:
            status, wait, payload = await self._transport.get_json(url, params=params, headers={
                "Authorization": "Bearer " + self._credentials.bearer, "Accept": "application/json",
                "User-Agent": "Eleconomy (github.com/Moosketair/home-assistant-eleconomy)", **extra,
            })
        except GatewayError:
            raise
        except Exception:
            # HTTP client exception strings can contain credentials and request URLs.
            raise GatewayError("temporary") from None
        if status == 401:
            raise GatewayError("reauth")
        if status == 403:
            raise GatewayError("forbidden")  # Do not retry an IP block or consent refusal.
        if status == 429:
            raise GatewayError("limited", wait)
        if status == 404:
            raise GatewayError("unavailable")  # May denote no measure or an unavailable route.
        if status != 200:
            raise GatewayError("temporary" if 500 <= status < 600 else "unexpected_status")
        return await asyncio.to_thread(self._normalize, kind, payload, start, end)

    def _normalize(self, kind, payload, start, end):
        payload = self.unwrap(payload)
        meter = self._credentials.meter
        med = self.name == "myelectricaldata"
        try:
            if kind == "daily":
                return _parse(payload, meter, start, end, med=med)
            if kind == "curve":
                return parse_v2_curve(payload, meter, start, end, med=med)
            if kind == "index":
                return parse_indexes(payload, meter, start, end)
            if kind == "contract":
                return parse_contract(payload, meter)
        except (AttributeError, ArithmeticError, KeyError, TypeError, ValueError):
            raise GatewayError("invalid_payload") from None
        raise ValueError("Unsupported gateway operation")

    def unwrap(self, payload):
        return payload


class MyElectricalData(DailyGateway):
    name = "myelectricaldata"
    max_days = 31  # conservative window, not a provider quota

    def request(self, start, end, kind="daily", historical=False):
        path = {"daily": "consumption/daily", "curve": "consumption/detail", "contract": "contract"}[kind]
        # Fresh recent curves avoid reuse of the mixed legacy/day-key cache;
        # read old daily windows and ITC with the provider's recommended cache.
        params = {"use_cache": "true" if kind == "contract" or kind == "daily" and historical else "false"}
        if kind != "contract":
            params.update(start=start, end=end)
        return (
            f"https://www.v2.myelectricaldata.fr/api/enedis/{path}/{self._credentials.meter}",
            params,
            {"X-MED-Format": "2026"},
        )

    def unwrap(self, payload):
        if isinstance(payload, dict) and payload.get("success") is True and not payload.get("error"):
            return payload.get("data")
        err = payload.get("error") if isinstance(payload, dict) else None
        code = err.get("code") if isinstance(err, dict) else None
        if not isinstance(code, str):
            raise GatewayError("invalid_payload")
        label = {
            "RATE_LIMIT_EXCEEDED": "limited", "ENEDIS_RATE_LIMITED": "limited",
            "ENEDIS_ACCESS_DENIED": "forbidden", "NO_DATA": "unavailable",
            "ENEDIS_ERROR": "temporary", "DATE_TOO_OLD": "unavailable",
            "ADAM-ERR0123": "unavailable", "PARTIAL_DATA": "temporary",
        }.get(code, "invalid_payload")
        wait = None
        if label == "limited" or code == "PARTIAL_DATA":
            raw = err.get("retry_at")
            if isinstance(raw, str) and len(raw) < 50:
                try:
                    at = datetime.fromisoformat(raw)
                    if at.utcoffset() is not None:
                        wait = max(0, min(30*86400, int((at-datetime.now(UTC)).total_seconds())+1))
                except (ValueError, OverflowError):
                    pass
        raise GatewayError("limited" if code == "PARTIAL_DATA" and wait is not None else label, wait)


class ConsoAPI(DailyGateway):
    name = "conso_api"
    max_days = 7  # one small daily request; no bulk history assumption

    def request(self, start, end, kind="daily", historical=False):
        path = {"daily": "consommation_quotidienne", "curve": "courbe_de_charge_consommation",
                "index": "index_consommation"}[kind]
        return (
            f"https://conso.boris.sh/api/{path}",
            {"pointId": self._credentials.meter, "dateDebut": start, "dateFin": end},
            {},
        )
