import hmac
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Header

from ..core.config import settings
from ..core.errors import Forbidden, Unauthorized
from ..upstream.client import Api, HttpApi


def require_service(x_service_token: Annotated[str | None, Header()] = None) -> None:
    expected = settings().service_token
    if x_service_token is None or not hmac.compare_digest(
        x_service_token.encode(), expected.encode()
    ):
        raise Unauthorized("This is only for Haulway services")


FINANCE_ROLES = {"finance", "admin"}


def user_roles(x_user_roles: Annotated[str | None, Header()] = None) -> set[str]:
    return {role.strip().lower() for role in (x_user_roles or "").split(",") if role.strip()}


def require_finance(roles: Annotated[set[str], Depends(user_roles)]) -> None:
    if not roles & FINANCE_ROLES:
        raise Forbidden("This is only for Finance and Admin")


@lru_cache
def get_api() -> Api:
    return HttpApi()


ApiDep = Annotated[Api, Depends(get_api)]
