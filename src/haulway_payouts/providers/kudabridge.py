"""Kudabridge: naira transfers. JSON, amounts in kobo, webhooks signed with HMAC-SHA512."""

import json
from datetime import date
from typing import Any

import httpx

from ..core.config import Settings
from ..core.errors import Unauthorized
from ..core.signing import matches, sign
from .base import (
    ProviderUnavailable,
    Statement,
    StatementRow,
    Transfer,
    TransferRefused,
    TransferRequest,
    TransferState,
    WebhookEvent,
)

STATES = {
    "PENDING": TransferState.ACCEPTED,
    "PROCESSING": TransferState.ACCEPTED,
    "SUCCESSFUL": TransferState.PAID,
    "FAILED": TransferState.FAILED,
    "REVERSED": TransferState.REVERSED,
}


class Kudabridge:
    name = "kudabridge"

    def __init__(self, config: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self.secret = config.kudabridge_webhook_secret
        self.http = httpx.Client(
            base_url=config.kudabridge_url,
            timeout=config.provider_timeout_seconds,
            headers={"authorization": f"Bearer {config.kudabridge_key}"},
            transport=transport,
        )

    def _call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self.http.request(method, path, **kwargs)
        except httpx.HTTPError as error:
            raise ProviderUnavailable(f"kudabridge: {error}") from error
        if response.status_code >= 500 or response.status_code == 429:
            raise ProviderUnavailable(f"kudabridge answered {response.status_code}")
        return response

    def send(self, request: TransferRequest) -> Transfer:
        response = self._call(
            "POST",
            "/v3/transfers",
            json={
                "reference": request.reference,
                "amount": request.amount_minor,
                "currency": request.currency,
                "narration": request.narration[:60],
                "destination": {
                    "bankCode": request.bank_code,
                    "accountNumber": request.account_number,
                    "accountName": request.account_name,
                },
            },
        )
        body = response.json()
        if response.status_code == 409:
            existing = self.find(request.reference)
            if existing is None:
                raise ProviderUnavailable("kudabridge knows the reference but not the transfer")
            return existing
        if not response.is_success:
            raise TransferRefused(body["error"]["code"], body["error"]["message"])
        return self._transfer(body["transfer"])

    def find(self, reference: str) -> Transfer | None:
        response = self._call("GET", f"/v3/transfers/{reference}")
        if response.status_code == 404:
            return None
        if not response.is_success:
            raise ProviderUnavailable(f"kudabridge answered {response.status_code}")
        return self._transfer(response.json()["transfer"])

    def read_webhook(self, headers: dict[str, str], body: bytes) -> WebhookEvent:
        if not matches(sign(self.secret, body, "sha512"), headers.get("x-kudabridge-signature")):
            raise Unauthorized("The signature does not match")
        event = json.loads(body)
        return WebhookEvent(event["id"], self._transfer(event["data"]))

    def statement(self, currency: str, day: date) -> Statement:
        response = self._call(
            "GET", "/v3/statements", params={"currency": currency, "date": day.isoformat()}
        )
        if not response.is_success:
            raise ProviderUnavailable(f"kudabridge answered {response.status_code}")
        body = response.json()
        return Statement(
            currency=currency,
            day=day,
            opening_minor=body["openingBalance"],
            closing_minor=body["closingBalance"],
            rows=[
                StatementRow(
                    row.get("reference"),
                    row["narration"],
                    row["amount"] if row["type"] == "CREDIT" else -row["amount"],
                )
                for row in body["entries"]
            ],
        )

    @staticmethod
    def _transfer(data: dict[str, Any]) -> Transfer:
        try:
            state = STATES[data["status"]]
        except KeyError as error:
            raise ProviderUnavailable(f"kudabridge sent status {data['status']}") from error
        return Transfer(
            reference=data["reference"],
            provider_ref=data["id"],
            state=state,
            error_code=data.get("failureCode"),
            error=data.get("failureReason"),
        )
