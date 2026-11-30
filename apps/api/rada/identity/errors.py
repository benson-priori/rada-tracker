from rada.core.errors import Forbidden, RadaError, RateLimited


class StaffOnlyAccount(Forbidden):
    """An account that holds only the staff kind, at the owner or technician app. Told only after the code is right
    and spent, so it says nothing to someone who does not hold the email; staff sign in on the office site."""

    code = "staff_account"


class Unauthenticated(RadaError):
    http_status = 401
    code = "unauthenticated"


class PhoneRefused(Unauthenticated):
    """A phone that may not be used: unknown, another person's, a wrong secret, waiting for the office or locked. An
    SMS sign-in or PIN reset checks the phone only after the code is right and spent."""


class TooManyAttempts(RateLimited):
    code = "too_many_attempts"

    def __init__(self, retry_after: int = 60, code: str | None = None):
        super().__init__("", code, {"retry_after": retry_after})
        self.retry_after = retry_after


class Unavailable(RadaError):
    http_status = 503
    code = "unavailable"
