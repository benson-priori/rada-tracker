"""One file from a multipart request, read without trusting what the client declares: the body is counted as it
streams and refused once it passes the cap, before the parser has spooled more than that; the only part admitted is
the named file, so no other field reaches a handler; and a declared length over the cap is refused unread."""

from collections.abc import AsyncGenerator, AsyncIterator, Callable

from fastapi import Request
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from rada.core.errors import RadaError

OVERHEAD = 16 * 1024
"""Room for the multipart boundary and part headers around the file."""


class _Overflow(MultiPartException):
    pass


async def _capped(stream: AsyncIterator[bytes], limit: int) -> AsyncGenerator[bytes]:
    seen = 0
    async for chunk in stream:
        seen += len(chunk)
        if seen > limit:
            raise _Overflow("the body is over the cap")
        yield chunk


async def one_file(
    request: Request, field: str, limit: int, too_large: Callable[[], RadaError], invalid: Callable[[], RadaError]
) -> bytes:
    """The bytes of part `field`, at most `limit` of them; `too_large` and `invalid` build what the caller refuses
    with."""
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise invalid()
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit + OVERHEAD:
        raise too_large()
    parser = MultiPartParser(request.headers, _capped(request.stream(), limit + OVERHEAD), max_files=1, max_fields=0)
    try:
        form = await parser.parse()
    except _Overflow:
        raise too_large() from None
    except MultiPartException:
        raise invalid() from None
    try:
        part = form.get(field)
        if not isinstance(part, UploadFile) or len(form.multi_items()) != 1:
            raise invalid()
        data = await part.read(limit + 1)
    finally:
        await form.close()
    if len(data) > limit:
        raise too_large()
    return data
