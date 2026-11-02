from enum import StrEnum

TRIP_CLOSED = "trips.trip_closed"


class CloseReason(StrEnum):
    ARRIVED = "arrived"
    SHORT_TURN = "short_turn"
    TURNED_BACK = "turned_back"
    LONG_STOP = "long_stop"
    GAP = "gap"
    RETURNED_TO_ORIGIN = "returned_to_origin"
    OFF_ROUTE_END = "off_route_end"
    TIMEOUT = "timeout"


class StateReset(StrEnum):
    UNKNOWN_SCHEMA = "unknown_schema"
    STATE_INVALID = "state_invalid"
