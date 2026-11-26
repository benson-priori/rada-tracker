"""The API's OpenAPI document, the one source the frontend generates its types from. It is built from the real app
offline: no database is opened, no SMS is sent and no configured key is read, so a test can rebuild it and fail on
any difference from the checked-in file."""

import base64
import copy
import json
import secrets
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from pydantic import SecretStr
from pydantic.json_schema import SkipJsonSchema

from rada.api.app import create_app
from rada.api.security.models import ResponseModel
from rada.core.db import Db
from rada.core.settings import ROOT, Settings

DOCUMENT = ROOT.parent / "frontend" / "packages" / "api-client" / "openapi.json"
REGENERATE = "radactl api openapi"
SCHEMAS = "#/components/schemas/"


class FieldError(ResponseModel):
    path: str
    type: str


class ErrorBody(ResponseModel):
    code: str
    status: int
    request_id: str
    fields: list[FieldError] | SkipJsonSchema[None] = None


class ErrorEnvelope(ResponseModel):
    """What every error answer carries (`rada.api.security.errors.envelope`): a 4xx `code` names the refusal, a 5xx
    is `internal` or `unavailable`, and `fields` lists the inputs a 400 `invalid` refused."""

    error: ErrorBody


class Unsent:
    """The SMS port of an app that is only read for its document, never served."""

    async def send(self, to_e164: str, body: str, idempotency_key: str) -> Any:
        raise RuntimeError("the OpenAPI build sends no SMS")


class UnsentEmail:
    """The email port of an app that is only read for its document, never served."""

    async def send(self, to_email: str, subject: str, body_text: str, body_html: str, idempotency_key: str) -> Any:
        raise RuntimeError("the OpenAPI build sends no email")


def offline_app() -> FastAPI:
    """The production app over an unopened pool, with keys made for this build only: the document does not depend
    on them and they are never stored."""
    s = Settings(
        _env_file=None,
        otp_pepper=SecretStr(secrets.token_urlsafe(24)),
        totp_key=SecretStr(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()),
    )
    return create_app(s, Db(None), otp_sms=Unsent(), notice_sms=Unsent(), email_sender=UnsentEmail())


def document(app: FastAPI) -> dict[str, Any]:
    """`app.openapi()` with the errors clients get. FastAPI advertises 422 `HTTPValidationError`, but the security
    handler answers a refused input with 400 `invalid`, and every other error carries the same envelope."""
    doc = copy.deepcopy(app.openapi())
    schemas = doc.setdefault("components", {}).setdefault("schemas", {})
    for name in ("HTTPValidationError", "ValidationError"):
        schemas.pop(name, None)
    envelope = ErrorEnvelope.model_json_schema(ref_template=SCHEMAS + "{model}")
    schemas.update(envelope.pop("$defs", {}))
    schemas[ErrorEnvelope.__name__] = envelope
    content = {"application/json": {"schema": {"$ref": SCHEMAS + ErrorEnvelope.__name__}}}
    for item in doc.get("paths", {}).values():
        for operation in item.values():
            responses = operation.setdefault("responses", {})
            if responses.pop("422", None) is not None:
                responses.setdefault("400", {"description": "An input was refused", "content": content})
            responses.setdefault("default", {"description": "An error", "content": content})
    return doc


def render(doc: dict[str, Any]) -> str:
    return json.dumps(doc, sort_keys=True, indent=2) + "\n"


def write(path: Path = DOCUMENT) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(render(document(offline_app())).encode())
    return path
