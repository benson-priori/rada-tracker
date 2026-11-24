"""The query parameters numbered lists share."""

from typing import Annotated, Any

from fastapi import Query

OFFSET_MAX = 999_999_999
"""`core.page_offset` refuses more digits than this, so a huge offset is a 422 and never a failed cast."""

Offset = Annotated[int, Query(ge=0, le=OFFSET_MAX, description="Rows to skip, for a later page.")]


def search(longest: int, description: str) -> Any:
    """A list's search box: any text up to `longest`, compared literally, so `%` is no wildcard and simply finds
    nothing. Only control characters are refused, because a NUL cannot reach PostgreSQL."""
    return Annotated[str | None, Query(pattern=rf"^[^\x00-\x1f\x7f]{{1,{longest}}}$", description=description)]


PlateSearch = search(16, "Any part of the plate, any case, spaces ignored.")
TrackerSearch = search(16, "Any part of the plate or IMEI, any case, spaces ignored.")
