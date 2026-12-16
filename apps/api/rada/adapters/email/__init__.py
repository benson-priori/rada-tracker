from typing import TYPE_CHECKING

from rada.adapters.clock.port import Clock
from rada.adapters.email.decorators import HealthOnlyEmail, with_retry
from rada.adapters.email.fake import FakeEmailGateway, FakeEmailSend
from rada.adapters.email.port import (
    EmailError,
    EmailGateway,
    EmailIndeterminate,
    EmailPermanent,
    EmailResult,
    EmailServiceRefused,
    EmailTemporary,
    OtpPurpose,
    recipient_hash,
    render_no_app_access_email,
    render_otp_email,
    render_password_link_email,
)
from rada.adapters.email.ses import SesEmailGateway, ses_host, sign_aws_v4
from rada.adapters.errors import AdapterConfigError
from rada.adapters.registry import Registry
from rada.adapters.retry import RetryPolicy

if TYPE_CHECKING:
    from rada.core.settings import Settings

__all__ = [
    "EmailError",
    "EmailGateway",
    "EmailIndeterminate",
    "EmailPermanent",
    "EmailResult",
    "EmailServiceRefused",
    "EmailTemporary",
    "FakeEmailGateway",
    "FakeEmailSend",
    "HealthOnlyEmail",
    "OtpPurpose",
    "SesEmailGateway",
    "recipient_hash",
    "registry",
    "render_no_app_access_email",
    "render_otp_email",
    "render_password_link_email",
    "select",
    "ses_host",
    "sign_aws_v4",
    "with_retry",
]

registry: Registry[EmailGateway] = Registry("email", "RADA_EMAIL_GATEWAY")


def _secret(value: object) -> str | None:
    if value is None:
        return None
    getter = getattr(value, "get_secret_value", None)
    return str(getter()) if getter else str(value)


def _fake(settings: "Settings") -> EmailGateway:
    return FakeEmailGateway()


def _ses(settings: "Settings") -> EmailGateway:
    secret_key = _secret(settings.aws_secret_access_key)
    missing = [
        name
        for name, val in (
            ("RADA_AWS_REGION", settings.aws_region),
            ("RADA_AWS_ACCESS_KEY_ID", settings.aws_access_key_id),
            ("RADA_AWS_SECRET_ACCESS_KEY", secret_key),
            ("RADA_SES_SENDER_EMAIL", settings.ses_sender_email),
        )
        if not val
    ]
    if missing:
        raise AdapterConfigError(
            "missing_setting",
            f"{', '.join(missing)} required when RADA_EMAIL_GATEWAY=ses",
        )
    assert settings.aws_access_key_id is not None
    assert secret_key is not None
    assert settings.ses_sender_email is not None
    return SesEmailGateway(
        region=settings.aws_region,
        access_key_id=settings.aws_access_key_id,
        secret_access_key=secret_key,
        sender_email=settings.ses_sender_email,
        sender_name=settings.ses_sender_name,
    )


registry.add("fake", _fake)
registry.add("ses", _ses)


def select(
    settings: "Settings",
    *,
    health_only: bool = False,
    clock: Clock | None = None,
    retry: RetryPolicy | None = None,
) -> EmailGateway:
    adapter = registry.build(settings.email_gateway, settings)
    policy = retry or RetryPolicy(attempts=settings.ses_max_retries)
    wrapped = with_retry(adapter, policy, clock)
    return HealthOnlyEmail(wrapped) if health_only else wrapped
