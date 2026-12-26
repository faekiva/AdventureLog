"""Places search outward from the map: the view first, then rings around its centre.

Each step reads only ground no earlier step covered, so a caller can show the first answer in
milliseconds and append the rest as it arrives. A step with no match runs into the next one: the
caller is told where to go on, never handed an empty page to ask past.
"""

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from django.db.models import Q, QuerySet

from adventures.models import LocalPlace
from adventures.services.places import local_source
from adventures.services.places.local_queries import (
    Bounds,
    bounds_around,
    name_contains,
    name_index_finds,
    nearest_first,
    places_in,
)

RING_RADII_M = (2_000.0, 5_000.0, 12_000.0, 25_000.0, local_source.LOCAL_SEARCH_RADIUS_M)
RESULTS_PER_STEP = 20
# How many of a step's nearest matches are ranked by name.
RANKED_PER_STEP = 200


@dataclass(frozen=True)
class Step:
    """One area to read: a box, cut to a ring, without a box that was already read."""

    bounds: Bounds
    beyond_m: float = 0.0
    within_m: Optional[float] = None
    excluding: Optional[Bounds] = None
    # Too much ground to read row by row: only for names the name index can look up.
    needs_name_index: bool = False


@dataclass
class StepResults:
    results: List[Dict[str, Any]]
    next_step: Optional[int]


def _half_diagonal_m(near: Tuple[float, float], view: Bounds) -> float:
    """From the centre to the farthest corner of the view."""
    west, south, east, north = view
    return max(
        local_source._distance_m(near[0], near[1], lat, lon)
        for lat in (south, north) for lon in (west, east)
    )


def plan_steps(near: Tuple[float, float], view: Optional[Bounds]) -> List[Step]:
    """The view, then rings that reach past it. A view wider than the last ring is itself read
    from its centre outward, because "the whole of Japan" is no quick first step."""
    if view is None:
        covered, steps = 0.0, []
    elif (covered := _half_diagonal_m(near, view)) <= RING_RADII_M[-1]:
        steps = [Step(view)]
    else:
        middle, reach = 5_000.0, RING_RADII_M[-1]
        return [
            Step(bounds_around(*near, middle), 0.0, middle),
            Step(bounds_around(*near, reach), middle, reach),
            Step(view, reach, needs_name_index=True),
        ]

    inner = 0.0
    for radius in RING_RADII_M:
        # A ring that ends inside the view's corners adds only slivers; the next one has them.
        if radius <= covered:
            continue
        steps.append(Step(bounds_around(*near, radius), inner, radius, view))
        inner = radius
    return steps


def _matches(step: Step, near: Tuple[float, float], tokens: List[str]) -> QuerySet[LocalPlace]:
    places = name_contains(nearest_first(places_in(step.bounds), *near), tokens)
    if step.beyond_m:
        places = places.filter(metres__gt=step.beyond_m)
    if step.within_m is not None:
        places = places.filter(metres__lte=step.within_m)
    if step.excluding:
        west, south, east, north = step.excluding
        places = places.exclude(
            Q(longitude__gte=west, longitude__lte=east, latitude__gte=south, latitude__lte=north)
        )
    return places


def search_step(
    query: str, near: Tuple[float, float], view: Optional[Bounds] = None, step: int = 0
) -> StepResults:
    """The matches of the first step from ``step`` on that has any, best name first."""
    normalized = local_source.normalize_query(query)
    if not local_source.enabled() or not normalized:
        return StepResults([], None)
    tokens = normalized.split()
    indexed = any(name_index_finds(token) for token in tokens)
    steps = [s for s in plan_steps(near, view) if indexed or not s.needs_name_index]
    for number in range(step, len(steps)):
        places = list(_matches(steps[number], near, tokens)[:RANKED_PER_STEP])
        if not places:
            continue
        # Already nearest first; the sort is stable, so equal names stay that way.
        places.sort(key=lambda place: -local_source._search_score(place, normalized))
        results = [
            local_source._to_search_result(place, local_source._search_score(place, normalized))
            for place in places[:RESULTS_PER_STEP]
        ]
        return StepResults(results, number + 1 if number + 1 < len(steps) else None)
    return StepResults([], None)
