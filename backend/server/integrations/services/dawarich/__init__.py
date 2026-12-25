"""Dawarich: read raw points, detect stops, and import them as AdventureLog visits.

``client`` calls Dawarich, ``stops`` detects stops in raw points, ``places`` builds the picker's
candidate list and initial guess, ``confirm`` creates Locations and Visits, ``scan`` keeps the
pending review queue, ``day`` lists what is already known about one day.
"""

from .client import DawarichClient, normalize_server_url, normalize_point, validate_dawarich_connection
from .daily import (
    DAILY_PLACE_MIN_PRESENCE_S,
    DAILY_PLACE_RADIUS_M,
    DAILY_PLACE_SILENCE_BRIDGE_S,
    DailyPlaceDay,
    absorbed_by_daily_place,
    claims_for_scan,
    create_daily_place_visits,
    daily_place_days,
    daily_places_for,
)
from .day import day_entries
from .confirm import (
    CHOICES,
    CHOICE_IGNORE,
    CHOICE_LOCAL,
    CHOICE_LOCATION,
    CHOICE_NEW,
    CHOICE_SKIP,
    ConfirmResult,
    StopConfirmError,
    StopDuplicateError,
    confirm_stop,
    create_location_via_quick_add,
)
from .places import (
    DEFAULT_RADIUS_M,
    VISITED_GUESS_RADIUS_M,
    WIDENED_RADIUS_M,
    candidates_response,
    clamp_radius,
    find_existing_location_for_place,
    initial_guess,
    nearby_candidates,
    parse_limit,
    pick_initial_guess,
    search_candidates,
)
from .scan import (
    SCAN_OVERLAP,
    STOP_CLOSED_RADIUS_M,
    confirm_all_preselected,
    is_stop_closed,
    list_pending_stops,
    pending_stop_review_count,
    pending_stops_for_user,
    scan_integration,
    sync_connected_integrations,
    sync_integration,
)
from .stops import (
    ACCURACY_MARGIN_MAX_M,
    CLUSTER_MIN_DURATION_S,
    CLUSTER_RADIUS_M,
    GAP_MAX_DISTANCE_M,
    GAP_MIN_DURATION_S,
    TrackPoint,
    accuracy_margin,
    detect_stops,
    distance_m,
)

__all__ = [
    'ACCURACY_MARGIN_MAX_M', 'CHOICES', 'CHOICE_IGNORE', 'CHOICE_LOCAL', 'CHOICE_LOCATION', 'CHOICE_NEW',
    'CHOICE_SKIP', 'CLUSTER_MIN_DURATION_S', 'CLUSTER_RADIUS_M', 'ConfirmResult',
    'DAILY_PLACE_MIN_PRESENCE_S', 'DAILY_PLACE_RADIUS_M', 'DAILY_PLACE_SILENCE_BRIDGE_S',
    'DEFAULT_RADIUS_M', 'DailyPlaceDay', 'DawarichClient', 'GAP_MAX_DISTANCE_M',
    'GAP_MIN_DURATION_S', 'StopConfirmError', 'StopDuplicateError', 'TrackPoint',
    'VISITED_GUESS_RADIUS_M', 'WIDENED_RADIUS_M', 'absorbed_by_daily_place', 'accuracy_margin',
    'candidates_response', 'claims_for_scan', 'clamp_radius', 'confirm_all_preselected',
    'confirm_stop', 'create_daily_place_visits', 'create_location_via_quick_add', 'daily_place_days', 'day_entries',
    'daily_places_for', 'detect_stops', 'distance_m', 'find_existing_location_for_place',
    'initial_guess', 'list_pending_stops', 'nearby_candidates', 'normalize_point', 'normalize_server_url',
    'parse_limit', 'pending_stop_review_count', 'pending_stops_for_user', 'pick_initial_guess', 'scan_integration',
    'search_candidates', 'SCAN_OVERLAP', 'STOP_CLOSED_RADIUS_M', 'is_stop_closed',
    'sync_connected_integrations', 'sync_integration', 'validate_dawarich_connection',
]
