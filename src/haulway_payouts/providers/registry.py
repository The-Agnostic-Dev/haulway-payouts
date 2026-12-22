from functools import lru_cache

from ..core.config import settings
from ..core.errors import NotFound
from .base import BankProvider
from .kudabridge import Kudabridge
from .stanline import Stanline


@lru_cache
def all_providers() -> dict[str, BankProvider]:
    config = settings()
    return {"kudabridge": Kudabridge(config), "stanline": Stanline(config)}


def get_provider(name: str) -> BankProvider:
    try:
        return all_providers()[name]
    except KeyError as error:
        raise NotFound(f"There is no bank provider called {name}") from error


def route(currency: str, attempt: int, last_error: str | None) -> str:
    """The usual provider first. After a provider outage, the second route if there is one."""
    config = settings()
    fallback = config.fallback_for(currency)
    if attempt > 1 and last_error == "provider_unavailable" and fallback:
        return fallback
    return config.provider_for(currency)
