"""The body cap is `api_body_max_bytes` everywhere but the one route `create_app` widens, and only for its method and
its whole path: a lookalike path, another method or a path with a suffix keeps the normal cap."""

from uuid import uuid4

import pytest

from rada.api.routers.install import PHOTO_BODY
from rada.api.security.headers import SecurityMiddleware

JOB = uuid4()
NORMAL = 262144


def cap(method: str, path: str) -> int:
    return SecurityMiddleware(None, NORMAL, (PHOTO_BODY,)).body_cap({"method": method, "path": path})


def test_the_photo_upload_alone_gets_the_wider_cap():
    assert cap("POST", f"/jobs/{JOB}/photos") == PHOTO_BODY.max_bytes > NORMAL


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", f"/jobs/{JOB}/photos"),
        ("PUT", f"/jobs/{JOB}/photos"),
        ("POST", f"/jobs/{JOB}/photos/"),
        ("POST", f"/jobs/{JOB}/photos/extra"),
        ("POST", f"/x/jobs/{JOB}/photos"),
        ("POST", f"/jobs/{JOB}/scan"),
        ("POST", "/jobs/not-a-job-id-but-thirty-six-chars!/photos"),
        ("POST", "/auth/otp/send"),
    ],
)
def test_every_other_route_keeps_the_normal_cap(method, path):
    assert cap(method, path) == NORMAL
