"""The one rule that names every place Rada shows an owner, whether it is an automatic zone or a learned place.

The order is fixed, best evidence first: the name passengers use, where staff approved one for the place
(`rada.fleet.named_stages`; the user reversed the 2026-11-04 "no owner naming" decision on 2026-12-03, because no
dataset holds those names), then the stage catalogue, then what the geocoder calls the point, then the named place
next to it, then what the place is when only the fleet knows (a night spot nobody is asked about is "Night parking
1"), and only then its coordinates. "Place 1" is never a name: a bare number tells an owner nothing about where their
vehicle stood, and two screens numbering the same place differently tells them less.

Each caller passes the hints it holds, so one rule serves both paths without either knowing about the other.
"""

from rada.adapters.geocoder.port import LANDMARK_KINDS, Place

NAME_MAX = 60
COORD_DP = 4
"""Four decimal places is about 11 m: enough to tell two places apart, short enough to read in an SMS."""


def name_for(
    *,
    passenger: str | None = None,
    stage: str | None = None,
    place: Place | None = None,
    near: str | None = None,
    label: str | None = None,
    point: tuple[float, float] | None = None,
    limit: int = NAME_MAX,
) -> str:
    """The best name the given hints support, or "" when they support none.

    `passenger` is the approved stage name whose radius holds the place, `stage` the catalogue stop within naming
    distance, `place` what the geocoder returned for the point, `near`
    an already-named place beside it, `label` what the fleet's own evidence says the place is, and `point` the
    coordinates to fall back on. A caller that can live without
    a name passes no `point` and treats "" as unnamed; a caller that must have one passes the point.
    """
    for hint in (passenger, stage, _from_place(place), _near(near), label, _coords(point)):
        text = (hint or "").strip()
        if text:
            return text[:limit].strip()
    return ""


def _from_place(place: Place | None) -> str:
    return place.name if place is not None and place.found else ""


def _near(near: str | None) -> str:
    name = (near or "").strip()
    return f"Near {name}" if name else ""


def _coords(point: tuple[float, float] | None) -> str:
    return "" if point is None else f"{point[0]:.{COORD_DP}f}, {point[1]:.{COORD_DP}f}"


def landmark(place: Place | None) -> bool:
    """Whether the geocoder named the place itself rather than the road or area around it."""
    return place is not None and place.found and place.kind in LANDMARK_KINDS
