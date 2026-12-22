import hmac
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Header

from ..core.config import settings
from ..core.errors import Unauthorized
from ..upstream.client import Api, HttpApi


def require_service(x_service_token: Annotated[str | None, Header()] = None) -> None:
    expected = settings().service_token
    if x_service_token is None or not hmac.compare_digest(
        x_service_token.encode(), expected.encode()
    ):
        raise Unauthorized("This is only for Haulway services")


@lru_cache
def get_api() -> Api:
    return HttpApi()


ApiDep = Annotated[Api, Depends(get_api)]
