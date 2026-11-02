from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class Position:
    seq: int
    time: datetime
    lat: float
    lon: float
    speed: int
    sats: int
    ignition: bool | None = None
    quarantined: bool = False
    hdop: float | None = None
    moving: bool | None = None
    can_speed: int | None = None
    can_odometer_m: int | None = None

    def __post_init__(self) -> None:
        if self.time.tzinfo is None:
            raise ValueError("position_time_naive")

    @property
    def has_fix(self) -> bool:
        return -90 <= self.lat <= 90 and -180 <= self.lon <= 180 and not (self.lat == 0 and self.lon == 0)
