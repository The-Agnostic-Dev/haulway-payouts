from collections.abc import Iterator, Sequence
from datetime import date
from typing import Any

from haulway_payouts.core.errors import Conflict, NotFound, UpstreamError
from haulway_payouts.upstream.models import (
    BankAccount,
    CityCalendar,
    Claim,
    Holiday,
    Payee,
    PayoutFrequency,
    SettlementLine,
)

TUESDAY = date(2026, 11, 10)


class FakeApi:
    """haulway-api in memory, with the same rules for claiming and giving back lines."""

    def __init__(self) -> None:
        self.lines: dict[str, SettlementLine] = {}
        self.claimed: dict[str, str] = {}
        self.payees: dict[str, Payee] = {}
        self.events: list[dict[str, Any]] = []
        self.holidays: list[Holiday] = []
        self.frequency_updates: list[tuple[str, str, str, PayoutFrequency]] = []
        self.down = False

    def add_payee(
        self,
        payee_id: str,
        account: str | None = "0123456789",
        payout_frequency: PayoutFrequency = "daily",
        **values: Any,
    ) -> None:
        bank = account and BankAccount(
            bank_code="058",
            bank_name="GTBank",
            account_number=account,
            account_name=payee_id.upper(),
            verified=values.pop("verified", True),
        )
        payee_type = "rider" if payee_id.startswith("rid") else "merchant"
        self.payees[payee_id] = Payee.model_validate(
            {
                "type": payee_type,
                "id": payee_id,
                "name": payee_id,
                "city": "lagos",
                "is_active": True,
                "payout_frequency": payout_frequency,
                "bank_account": bank or None,
                **values,
            }
        )

    def add_line(
        self, payee_id: str, amount: int, day: date = date(2026, 11, 9), currency: str = "NGN"
    ) -> str:
        if payee_id not in self.payees:
            self.add_payee(payee_id)
        line_id = f"stl_{len(self.lines):04d}"
        self.lines[line_id] = SettlementLine(
            id=line_id,
            payee_type=self.payees[payee_id].type,
            payee_id=payee_id,
            order_id=f"ord_{line_id}",
            kind="cod",
            currency=currency,
            amount_minor=amount,
            business_date=day,
        )
        return line_id

    def _check(self) -> None:
        if self.down:
            raise UpstreamError("haulway-api is not reachable")

    def open_lines(self, business_date: date, currency: str) -> Iterator[SettlementLine]:
        self._check()
        for line in list(self.lines.values()):
            if (
                line.id not in self.claimed
                and line.business_date <= business_date
                and line.currency == currency
            ):
                yield line

    def claim(self, payout_id: str, line_ids: Sequence[str]) -> Claim:
        self._check()
        if any(self.claimed.get(i, payout_id) != payout_id for i in line_ids):
            raise Conflict("Some lines belong to another payout")
        self.claimed |= {i: payout_id for i in line_ids}
        total = sum(self.lines[i].amount_minor for i in line_ids)
        return Claim(claimed=len(line_ids), total_minor=total)

    def payee(self, payee_type: str, payee_id: str, currency: str) -> Payee:
        self._check()
        if payee_id not in self.payees:
            raise NotFound("That payee does not exist")
        return self.payees[payee_id]

    def set_payout_frequency(
        self, payee_type: str, payee_id: str, currency: str, frequency: PayoutFrequency
    ) -> Payee:
        self._check()
        if payee_id not in self.payees:
            raise NotFound("That payee does not exist")
        payee = self.payees[payee_id].model_copy(update={"payout_frequency": frequency})
        self.payees[payee_id] = payee
        self.frequency_updates.append((payee_type, payee_id, currency, frequency))
        return payee

    def calendar(self, year: int) -> list[CityCalendar]:
        self._check()
        days = [h for h in self.holidays if h.day.year == year]
        return [
            CityCalendar(city="lagos", currency="NGN", timezone="Africa/Lagos", holidays=days),
            CityCalendar(city="accra", currency="GHS", timezone="Africa/Accra", holidays=[]),
            CityCalendar(city="nairobi", currency="KES", timezone="Africa/Nairobi", holidays=[]),
        ]

    def send_event(self, body: dict[str, Any]) -> bool:
        self._check()
        self.events.append(body)
        payout = body["payout"]
        if payout["status"] in ("failed", "reversed"):
            self.claimed = {k: v for k, v in self.claimed.items() if v != payout["id"]}
        return True

    def statuses(self, payout_id: str) -> list[str]:
        return [e["payout"]["status"] for e in self.events if e["payout"]["id"] == payout_id]
