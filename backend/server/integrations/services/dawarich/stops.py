"""Stop detection over Dawarich's raw points.

The phone uploads every 2-5 minutes while moving and goes silent while parked, so a stop
looks like either a cluster of points at one place or a gap between two points that are
close together. Fixes inside a large building are often ~100 m off, so a point's reported
accuracy widens how far from a place it may still be counted: two noisy fixes can belong
to the same stay even when they are hundreds of metres apart. Thresholds are module
constants; callers can pass overrides.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

EARTH_RADIUS_M = 6371000.0

# A cluster: points staying within ~60 m of each other for at least 10 minutes.
CLUSTER_RADIUS_M = 60.0
CLUSTER_MIN_DURATION_S = 600
# A gap-stop: >= 10 minutes of silence where the points either side are within 100 m.
GAP_MIN_DURATION_S = 600
GAP_MAX_DISTANCE_M = 100.0
# An isolated point that leaves the cluster and comes back within this window is GPS jitter.
JITTER_MAX_GAP_S = 600
# Overlapping/nearby detections of the same stay are one stop.
MERGE_MAX_DISTANCE_M = 100.0
MERGE_MAX_GAP_S = 600
# A fix's own accuracy (up to this much) extends the distance it may match a place or another fix.
ACCURACY_MARGIN_MAX_M = 150.0


@dataclass(frozen=True)
class TrackPoint:
    timestamp: datetime
    latitude: float
    longitude: float
    accuracy: float | None = None


@dataclass
class DetectedStop:
    start_at: datetime
    end_at: datetime
    latitude: float
    longitude: float
    point_count: int
    accuracy: float | None = None

    @property
    def duration_s(self) -> float:
        return (self.end_at - self.start_at).total_seconds()


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def accuracy_margin(accuracy) -> float:
    """How far a fix may be from its true place because of its own reported accuracy."""
    try:
        value = float(accuracy)
    except (TypeError, ValueError):
        return 0.0
    if value <= 0 or math.isnan(value):
        return 0.0
    return min(value, ACCURACY_MARGIN_MAX_M)


def _average_accuracy(values) -> float | None:
    known = [float(v) for v in values if v is not None]
    if not known:
        return None
    return sum(known) / len(known)


def _centroid(points: list[TrackPoint]) -> tuple[float, float]:
    count = len(points)
    return (
        sum(p.latitude for p in points) / count,
        sum(p.longitude for p in points) / count,
    )


def ordered_points(points) -> list[TrackPoint]:
    valid = []
    for point in points:
        try:
            lat = float(point.latitude)
            lon = float(point.longitude)
        except (AttributeError, TypeError, ValueError):
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        if getattr(point, 'timestamp', None) is None:
            continue
        valid.append(TrackPoint(point.timestamp, lat, lon, getattr(point, 'accuracy', None)))
    valid.sort(key=lambda p: p.timestamp)
    return valid


def _clusters(points: list[TrackPoint], radius_m: float, jitter_max_gap_s: float) -> list[list[TrackPoint]]:
    clusters: list[list[TrackPoint]] = []
    n = len(points)
    i = 0
    while i < n:
        cluster = [points[i]]
        i += 1
        while i < n:
            point = points[i]
            center_lat, center_lon = _centroid(cluster)
            if distance_m(center_lat, center_lon, point.latitude, point.longitude) <= (
                radius_m + accuracy_margin(point.accuracy)
            ):
                cluster.append(point)
                i += 1
                continue
            # A single jitter spike: the next point returns to the cluster soon enough.
            if i + 1 < n:
                nxt = points[i + 1]
                gap = (nxt.timestamp - cluster[-1].timestamp).total_seconds()
                if (
                    gap <= jitter_max_gap_s
                    and distance_m(center_lat, center_lon, nxt.latitude, nxt.longitude)
                    <= radius_m + accuracy_margin(nxt.accuracy)
                ):
                    i += 1
                    continue
            break
        clusters.append(cluster)
    return clusters


def _merge_stops(
    stops: list[DetectedStop],
    max_distance_m: float,
    max_gap_s: float,
) -> list[DetectedStop]:
    if not stops:
        return []
    ordered = sorted(stops, key=lambda s: (s.start_at, s.end_at))
    merged = [ordered[0]]
    for stop in ordered[1:]:
        current = merged[-1]
        gap_s = (stop.start_at - current.end_at).total_seconds()
        reach = (
            max_distance_m
            + accuracy_margin(current.accuracy)
            + accuracy_margin(stop.accuracy)
        )
        if (
            gap_s <= max_gap_s
            and distance_m(current.latitude, current.longitude, stop.latitude, stop.longitude) <= reach
        ):
            weight_a, weight_b = max(current.point_count, 1), max(stop.point_count, 1)
            total = weight_a + weight_b
            current.latitude = (
                current.latitude * weight_a + stop.latitude * weight_b
            ) / total
            current.longitude = (
                current.longitude * weight_a + stop.longitude * weight_b
            ) / total
            current.start_at = min(current.start_at, stop.start_at)
            current.end_at = max(current.end_at, stop.end_at)
            current.point_count = total
            if current.accuracy is None:
                current.accuracy = stop.accuracy
            elif stop.accuracy is not None:
                current.accuracy = (
                    current.accuracy * weight_a + stop.accuracy * weight_b
                ) / total
            continue
        merged.append(stop)
    return merged


def detect_stops(
    points,
    *,
    cluster_radius_m: float = CLUSTER_RADIUS_M,
    cluster_min_duration_s: int = CLUSTER_MIN_DURATION_S,
    gap_min_duration_s: int = GAP_MIN_DURATION_S,
    gap_max_distance_m: float = GAP_MAX_DISTANCE_M,
    jitter_max_gap_s: int = JITTER_MAX_GAP_S,
    merge_max_distance_m: float = MERGE_MAX_DISTANCE_M,
    merge_max_gap_s: int = MERGE_MAX_GAP_S,
) -> list[DetectedStop]:
    """Detect stops in a trace of points, newest or oldest first."""
    ordered = ordered_points(points)
    if len(ordered) < 2:
        return []

    detected: list[DetectedStop] = []

    for cluster in _clusters(ordered, cluster_radius_m, jitter_max_gap_s):
        if len(cluster) < 2:
            continue
        duration = (cluster[-1].timestamp - cluster[0].timestamp).total_seconds()
        if duration < cluster_min_duration_s:
            continue
        lat, lon = _centroid(cluster)
        detected.append(
            DetectedStop(
                start_at=cluster[0].timestamp,
                end_at=cluster[-1].timestamp,
                latitude=lat,
                longitude=lon,
                point_count=len(cluster),
                accuracy=_average_accuracy(p.accuracy for p in cluster),
            )
        )

    for before, after in zip(ordered, ordered[1:]):
        gap = (after.timestamp - before.timestamp).total_seconds()
        if gap < gap_min_duration_s:
            continue
        reach = (
            gap_max_distance_m
            + accuracy_margin(before.accuracy)
            + accuracy_margin(after.accuracy)
        )
        if distance_m(before.latitude, before.longitude, after.latitude, after.longitude) > reach:
            continue
        detected.append(
            DetectedStop(
                start_at=before.timestamp,
                end_at=after.timestamp,
                latitude=(before.latitude + after.latitude) / 2,
                longitude=(before.longitude + after.longitude) / 2,
                point_count=2,
                accuracy=_average_accuracy([before.accuracy, after.accuracy]),
            )
        )

    return _merge_stops(detected, merge_max_distance_m, merge_max_gap_s)
