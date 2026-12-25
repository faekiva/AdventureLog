"""Which kind of place a ``LocalPlace`` row is, by the rules the map's Places layer uses.

``place_kind_rules.json`` is a copy of the frontend's ``src/lib/map/placeKindRules.json`` (the two
images build from separate directories); a frontend unit test keeps them identical.
"""

import json
from functools import cache
from pathlib import Path

RULES_FILE = Path(__file__).with_name('place_kind_rules.json')
FALLBACK_KIND = 'other'


@cache
def _rules() -> dict:
    return json.loads(RULES_FILE.read_text(encoding='utf-8'))


def place_kind(category_group: str, category: str) -> str:
    rule = _rules()['groups'].get(category_group)
    if rule is None:
        return FALLBACK_KIND
    for kind, categories in rule.get('except', {}).items():
        if category in categories:
            return kind
    return rule['default']


def is_everyday_place(category_group: str, category: str) -> bool:
    """Whether the map hides this kind of place unless asked: offices, clinics, errands, roads."""
    return place_kind(category_group, category) not in _rules()['trip']
