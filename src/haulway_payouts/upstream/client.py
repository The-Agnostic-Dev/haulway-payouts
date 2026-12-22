"""Everything we ask of haulway-api. The other side is src/modules/settlements/routes.ts there."""

import json
import logging
from collections.abc import Iterator, Sequence
from datetime import date
from typing import Any, Protocol

import httpx

from ..core.config import Settings, settings
from ..core.errors import Conflict, NotFound, UpstreamError
from ..core.signing import service_headers
from .models import CityCalendar, Claim, Payee, PayoutFrequency, SettlementLine

log = logging.getLogger(__name__)


class Api(Protocol):
    def open_lines(self, business_date: date, currency: str) -> Iterator[SettlementLine]: ...
    def claim(self, payout_id: str, line_ids: Sequence[str]) -> Claim: ...
    def payee(self, payee_type: str, payee_id: str, currency: str) -> Payee: ...
    def set_payout_frequency(
        self, payee_type: str, payee_id: str, currency: str, frequency: PayoutFrequency
    ) -> Payee: ...
    def calendar(self, year: int) -> list[CityCalendar]: ...
    def send_event(self, body: dict[str, Any]) -> bool: ...


class HttpApi:
    def __init__(
        self, config: Settings | None = None, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.config = config or settings()
        self.http = httpx.Client(
            base_url=self.config.api_url,
            timeout=self.config.api_timeout_seconds,
            headers={"x-service-token": self.config.service_token},
            transport=transport,
        )

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = self.http.request(method, path, **kwargs)
        except httpx.HTTPError as error:
            raise UpstreamError(f"haulway-api is not reachable: {error}") from error
        if response.is_success:
            body: dict[str, Any] = response.json()
            return body
        message = _message(response)
        if response.status_code == 404:
            raise NotFound(message)
        if response.status_code == 409:
            raise Conflict(message)
        raise UpstreamError(f"haulway-api answered {response.status_code}: {message}")

    def open_lines(self, business_date: date, currency: str) -> Iterator[SettlementLine]:
        cursor: str | None = None
        while True:
            params = {
                "business_date": business_date.isoformat(),
                "currency": currency,
                "limit": str(self.config.api_page_size),
            }
            if cursor:
                params["cursor"] = cursor
            page = self._request("GET", "/internal/settlements/lines", params=params)
            yield from (SettlementLine.model_validate(line) for line in page["data"])
            cursor = page["page"]["next_cursor"]
            if cursor is None:
                return

    def claim(self, payout_id: str, line_ids: Sequence[str]) -> Claim:
        body = {"payout_id": payout_id, "line_ids": list(line_ids)}
        answer = self._request("POST", "/internal/settlements/claim", json=body)
        return Claim.model_validate(answer["data"])

    def payee(self, payee_type: str, payee_id: str, currency: str) -> Payee:
        answer = self._request(
            "GET", f"/internal/payees/{payee_type}/{payee_id}", params={"currency": currency}
        )
        return Payee.model_validate(answer["data"])

    def set_payout_frequency(
        self, payee_type: str, payee_id: str, currency: str, frequency: PayoutFrequency
    ) -> Payee:
        answer = self._request(
            "PATCH",
            f"/internal/payees/{payee_type}/{payee_id}",
            params={"currency": currency},
            json={"payout_frequency": frequency},
        )
        return Payee.model_validate(answer["data"])

    def calendar(self, year: int) -> list[CityCalendar]:
        answer = self._request("GET", "/internal/calendar", params={"year": str(year)})
        return [CityCalendar.model_validate(city) for city in answer["data"]]

    def send_event(self, body: dict[str, Any]) -> bool:
        raw = json.dumps(body, separators=(",", ":")).encode()
        answer = self._request(
            "POST",
            "/internal/payouts/events",
            content=raw,
            headers={
                "content-type": "application/json",
                **service_headers(self.config.payouts_signing_secret, raw),
            },
        )
        return bool(answer["data"]["applied"])


def _message(response: httpx.Response) -> str:
    try:
        return str(response.json()["error"]["message"])
    except (ValueError, KeyError, TypeError):
        return response.text[:200]
