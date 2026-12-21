from datetime import datetime, time, timedelta, timezone as dt_timezone

from django.db.models import Q
from django.utils import timezone


def _visit_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        if timezone.is_naive(value):
            value = timezone.make_aware(value, dt_timezone.utc)
        return value.date()
    return value


def _started_cutoff():
    """The first instant that is no longer today (UTC): a visit dated earlier has started."""
    tomorrow = timezone.now().date() + timedelta(days=1)
    return datetime.combine(tomorrow, time.min, tzinfo=dt_timezone.utc)


def visited_visit_q():
    """
    Database filter for the visits that make their place visited.

    A visit counts once its start date (UTC) is today or earlier. A visit with no
    start date counts when it has no end date either, or its end date is today or
    earlier — "visited, date unknown". A visit dated in the future does not count.
    """
    cutoff = _started_cutoff()
    return (
        Q(start_date__lt=cutoff)
        | Q(start_date__isnull=True, end_date__isnull=True)
        | Q(start_date__isnull=True, end_date__lt=cutoff)
    )


def is_location_visited(location):
    """
    Check if a location has been visited based on its visits.

    Args:
        location: Location instance with visits relationship

    Returns:
        bool: True if location has been visited, False otherwise
    """
    current_date = timezone.now().date()

    for visit in location.visits.all():
        start_date = _visit_date(visit.start_date)
        end_date = _visit_date(visit.end_date)

        if start_date is not None:
            if start_date <= current_date:
                return True
        elif end_date is None or end_date <= current_date:
            # No start date: an undated visit counts, unless its end date is still ahead.
            return True

    return False
