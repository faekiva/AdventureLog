"""Places search that, when it finds little or nothing, tries the way the place is written locally.

"Mitsui Shopping Center LaLaport" matches no name, because the table and OpenStreetMap hold it as
ららぽーと. A language model knows that; see ``adventures.providers.places.llm``.
"""

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from adventures.providers.places import llm
from adventures.services.places import local_source
from adventures.services.places.search import (
    ProviderSearchResult,
    _merge_search_results,
    _query_looks_like_coordinates,
    search_places,
)

FEW_RESULTS = 3


def _is_enough(found: ProviderSearchResult, query: str) -> bool:
    """Whether the plain search answered. One or two local places that only mention the text (a shop
    in the mall that was searched for) do not; a place whose name starts with it does."""
    if not found.results:
        return False
    if found.provider_used != 'local' or len(found.results) >= FEW_RESULTS:
        return True
    wanted = local_source.normalize_query(query)
    return any(local_source.normalize_query(place['name']).startswith(wanted) for place in found.results)


def _search_locally(text: str, limit: int, near: Optional[Tuple[float, float]]) -> List[Dict[str, Any]]:
    """Around the map first, then anywhere, because the text may name a place far from it."""
    return (
        (near and local_source.search_places(text, limit, *near))
        or local_source.search_landmarks(text, limit)
        or local_source.search_addresses(text, limit)
    )


def _search_providers(text: str, limit: int) -> List[Dict[str, Any]]:
    """What the map providers call exactly that. Nominatim answers a name it does not know with one
    that looks like it, and a guess about a guess is not an answer. Asked without a language, so the
    names come back as they are written locally, like the text."""
    wanted = local_source.normalize_query(text)
    return [
        place for place in search_places(text, limit).results
        if wanted in local_source.normalize_query(f"{place['name']} {place['display_name']}")
    ]


def _first_match(
    texts: List[str], limit: int, near: Optional[Tuple[float, float]]
) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    """The first text that finds something, because a later one is a vaguer guess. Only the best text
    goes to the providers: Nominatim asks for one request a second."""
    for number, text in enumerate(texts):
        if local_source.enabled() and (places := _search_locally(text, limit, near)):
            return 'local', places
        if number == 0 and (places := _search_providers(text, limit)):
            return places[0]['provider'], places
    return None, []


def _sounds(text: str) -> Set[str]:
    """The romanized words of a text, alone and run together (Higashi Naka, Higashinaka), with long
    vowels short, because Ōhori, Oohori and Ohori are one name."""
    words = [word for word in local_source.normalize_query(text).split() if word.isascii() and word.isalpha()]
    joined = {''.join(words[start:end]) for start in range(len(words)) for end in range(start + 1, start + 4)}
    return {re.sub('ou|oo', 'o', word).replace('uu', 'u') for word in joined}


def _real_address(query: str, texts: List[str]) -> Optional[str]:
    """The address the query means, when the model wrote its district with the wrong characters."""
    for text in texts:
        ward, addresses = local_source.same_block_elsewhere(text)
        if addresses:
            readings = llm.read_districts(ward, list(addresses)).data or {}
            typed = _sounds(query)
            return next((addresses[name] for name, reading in readings.items() if _sounds(reading) & typed), None)
    return None


def search_with_suggestions(
    query: str,
    max_results: int = 20,
    language: Optional[str] = None,
    near: Optional[Tuple[float, float]] = None,
) -> ProviderSearchResult:
    query = query.strip()
    found = search_places(query, max_results, language, near)
    if not llm.enabled() or _query_looks_like_coordinates(query) or _is_enough(found, query):
        return found

    texts = llm.suggest_searches(query).data or []
    provider, places = _first_match(texts, max_results, near)
    if not places and local_source.enabled() and (address := _real_address(query, texts)):
        provider, places = 'local', local_source.search_addresses(address, max_results)
    if not places:
        return found
    return ProviderSearchResult(
        provider, [*found.providers_attempted, 'llm'], _merge_search_results(places, found.results, max_results),
    )
