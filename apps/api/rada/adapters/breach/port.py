import hashlib
from typing import Protocol

from rada.adapters.errors import AdapterError, HealthResult, Indeterminate, Permanent, Temporary
from rada.adapters.http import ErrorFamily

PREFIX_LENGTH = 5


class BreachCheckError(AdapterError):
    code = "breach_check_error"


class BreachCheckTemporary(BreachCheckError, Temporary):
    code = "breach_check_temporary"


class BreachCheckPermanent(BreachCheckError, Permanent):
    code = "breach_check_permanent"


class BreachCheckIndeterminate(BreachCheckError, Indeterminate):
    code = "breach_check_indeterminate"


ERRORS = ErrorFamily(BreachCheckTemporary, BreachCheckPermanent, BreachCheckIndeterminate)


class BreachedPasswordChecker(Protocol):
    name: str

    async def is_breached(self, password: str) -> bool: ...

    async def healthcheck(self) -> HealthResult: ...


def validate_password(password: object) -> str:
    if not isinstance(password, str) or not password:
        raise BreachCheckPermanent("empty_password", "password must be a non-empty string")
    return password


def sha1_prefix_suffix(password: str) -> tuple[str, str]:
    digest = hashlib.sha1(password.encode("utf-8")).hexdigest().upper()
    return digest[:PREFIX_LENGTH], digest[PREFIX_LENGTH:]
