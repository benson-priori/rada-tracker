import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from rada.core.db import Db
from rada.trips.positions import Position

IGNITION_IO = "239"
HDOP_IO = "182"
MOVEMENT_IO = "240"
CAN_SPEED_IO = "81"
CAN_ODOMETER_IO = "87"


class PositionReader:
    """A device's stored positions, as the trip engine reads them (`rada_worker`)."""

    def __init__(self, db: Db):
        self.db = db

    async def since(
        self, imei: str, after: datetime, *, limit: int, until: datetime | None = None
    ) -> tuple[list[Position], bool]:
        """Positions with `after < time`, oldest first, at most `limit`, and the flag that more may follow (the page
        was full). With `until`, only `time < until`: the segment ends where the device left the vehicle, so a
        device moved to another vehicle never feeds the one it left."""
        rows = await self.db.call("telemetry.positions_since", imei, after, limit)
        full = len(rows) >= limit
        kept = [to_position(r) for r in rows if until is None or r["time"] < until]
        return kept, full and len(kept) == len(rows)


def to_position(row: Mapping[str, Any]) -> Position:
    """The FMB inputs arrive as unsigned integers: HDOP in tenths, the CAN odometer in metres. An input the device
    did not send, or one that is not a whole number, reads as None."""
    io = row["io"]
    if isinstance(io, str):
        io = json.loads(io)
    io = io or {}
    ign, hdop, moving = _whole(io, IGNITION_IO), _whole(io, HDOP_IO), _whole(io, MOVEMENT_IO)
    return Position(
        int(row["seq"]),
        row["time"],
        float(row["lat"]),
        float(row["lon"]),
        int(row["speed"] or 0),
        int(row["sats"] or 0),
        None if ign is None else bool(ign),
        bool(row["quarantined"]),
        None if hdop is None else hdop / 10,
        None if moving is None else bool(moving),
        _whole(io, CAN_SPEED_IO),
        _whole(io, CAN_ODOMETER_IO),
    )


def _whole(io: Mapping[str, Any], key: str) -> int | None:
    value = io.get(key)
    if isinstance(value, bool) or not isinstance(value, int | str):
        return None
    try:
        n = int(value)
    except ValueError:
        return None
    return n if n >= 0 else None
