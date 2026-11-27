"""The body of the vehicle-first scope route. It forbids unknown fields, so a caller cannot set what the route does
not name."""

from typing import Annotated
from uuid import UUID

from pydantic import Field

from rada.api.security.models import StrictModel

MEMBERS_MAX = 500
"""A fleet's team is far smaller than this; the bound keeps one request from naming a whole user table."""


class VehicleMembersIn(StrictModel):
    """`user_ids` is the whole answer, not a change to it: send the members this vehicle belongs to as they should be
    after the call. An empty list is a legitimate answer and means no member is scoped to this vehicle; members who
    see every vehicle, having no scope of their own, keep that whether they are named or not."""

    user_ids: Annotated[list[UUID], Field(max_length=MEMBERS_MAX)]
