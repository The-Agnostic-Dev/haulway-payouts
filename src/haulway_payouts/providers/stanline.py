"""Stanline: Ghana, Kenya, and the second route for naira.

An older API. Amounts are decimal strings, success is a response code of "00", and the callback
is a form post with a hash of the fields in it. Statements are CSV files.
"""

import csv
import io
from datetime import date
from typing import Any
from urllib.parse import parse_qsl

import httpx

from ..core.config import Settings
from ..core.errors import Unauthorized
from ..core.money import from_major, to_major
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

ACCEPTED = {"00", "01"}
STATES = {
    "QUEUED": TransferState.ACCEPTED,
    "SENT": TransferState.ACCEPTED,
    "SETTLED": TransferState.PAID,
    "REJECTED": TransferState.FAILED,
    "RETURNED": TransferState.REVERSED,
}
SIGNED_FIELDS = ("event_ref", "client_ref", "trace_no", "state", "amount")


def callback_hash(secret: str, fields: dict[str, str]) -> str:
    return sign(secret, "|".join(fields.get(name, "") for name in SIGNED_FIELDS).encode())


class Stanline:
    name = "stanline"

    def __init__(self, config: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self.secret = config.stanline_secret
        self.http = httpx.Client(
            base_url=config.stanline_url,
            timeout=config.provider_timeout_seconds,
            auth=(config.stanline_client, config.stanline_secret),
            transport=transport,
        )

    def _call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self.http.request(method, path, **kwargs)
        except httpx.HTTPError as error:
            raise ProviderUnavailable(f"stanline: {error}") from error
        if response.status_code >= 400 and response.status_code != 404:
            raise ProviderUnavailable(f"stanline answered {response.status_code}")
        return response

    def send(self, request: TransferRequest) -> Transfer:
        body = self._call(
            "POST",
            "/api/payments/credit",
            json={
                "client_ref": request.reference,
                "amount": to_major(request.amount_minor),
                "ccy": request.currency,
                "beneficiary_bank": request.bank_code,
                "beneficiary_account": request.account_number,
                "beneficiary_name": request.account_name[:35],
                "remarks": request.narration[:30],
            },
        ).json()
        code = body["response_code"]
        if code == "26":
            # Duplicate reference: we asked before and did not hear the answer.
            existing = self.find(request.reference)
            if existing is None:
                raise ProviderUnavailable("stanline knows the reference but not the payment")
            return existing
        if code == "96":
            raise ProviderUnavailable("stanline: system malfunction")
        if code not in ACCEPTED:
            raise TransferRefused(code, body["response_text"])
        return Transfer(request.reference, body["trace_no"], TransferState.ACCEPTED)

    def find(self, reference: str) -> Transfer | None:
        response = self._call("GET", "/api/payments/status", params={"client_ref": reference})
        if response.status_code == 404:
            return None
        return self._transfer(response.json())

    def read_webhook(self, headers: dict[str, str], body: bytes) -> WebhookEvent:
        fields = dict(parse_qsl(body.decode(), keep_blank_values=True))
        if not matches(callback_hash(self.secret, fields), fields.get("hash")):
            raise Unauthorized("The hash does not match")
        return WebhookEvent(fields["event_ref"], self._transfer(fields))

    def statement(self, currency: str, day: date) -> Statement:
        response = self._call(
            "GET", "/api/statements.csv", params={"ccy": currency, "day": day.strftime("%d%m%Y")}
        )
        if response.status_code == 404:
            raise ProviderUnavailable("stanline has no statement for that day yet")
        return parse_statement(response.text, currency, day)

    @staticmethod
    def _transfer(data: dict[str, Any]) -> Transfer:
        try:
            state = STATES[data["state"]]
        except KeyError as error:
            raise ProviderUnavailable(f"stanline sent state {data['state']}") from error
        return Transfer(
            reference=data["client_ref"],
            provider_ref=data["trace_no"],
            state=state,
            error_code=data.get("reject_code") or None,
            error=data.get("reject_text") or None,
        )


def parse_statement(text: str, currency: str, day: date) -> Statement:
    """First line opening balance, last line closing balance, movements between them."""
    lines = list(csv.reader(io.StringIO(text)))
    if len(lines) < 3 or lines[0][0] != "OPENING" or lines[-1][0] != "CLOSING":
        raise ValueError("not a Stanline statement")
    rows = []
    for _, client_ref, remarks, debit, credit in lines[2:-1]:
        amount = from_major(credit) if credit else -from_major(debit)
        rows.append(StatementRow(client_ref or None, remarks, amount))
    return Statement(currency, day, from_major(lines[0][1]), from_major(lines[-1][1]), rows)
