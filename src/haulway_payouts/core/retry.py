import random
from datetime import datetime, timedelta


def backoff(attempt: int, *, first: float, factor: float = 2, cap: float = 3600) -> float:
    """Seconds before the next try, after `attempt` tries. With some jitter, within the cap."""
    base = min(cap, first * factor ** max(0, attempt - 1))
    return min(cap, base * random.uniform(0.95, 1.05))


def next_try(now: datetime, attempt: int, *, first: float, cap: float = 3600) -> datetime:
    return now + timedelta(seconds=backoff(attempt, first=first, cap=cap))
