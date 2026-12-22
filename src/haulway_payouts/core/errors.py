class PayoutsError(Exception):
    """Something the caller can act on. The HTTP layer turns it into an answer."""

    status = 400

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class NotFound(PayoutsError):
    status = 404


class Conflict(PayoutsError):
    status = 409


class Unauthorized(PayoutsError):
    status = 401


class Forbidden(PayoutsError):
    status = 403


class UpstreamError(PayoutsError):
    """haulway-api did not answer as agreed."""

    status = 502
