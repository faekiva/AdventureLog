/** The server's own places dataset: searching it outward from the map, and reading one place. */

import { apiErrorMessage } from '#lib/api/index.js';
import type { PlaceSearchResult } from '#lib/types.js';
import { searchPlaces, toPlaceResult } from './places.js';

type LatLng = { lat: number; lng: number };
/** What the map shows: west, south, east, north. */
export type MapView = [number, number, number, number];

export type OutwardSearch = {
	results: PlaceSearchResult[];
	/** Where to go on from for matches farther out, or null when there are no more. */
	nextStep: number | null;
};

/** Enough to choose from without asking for more. */
const ENOUGH = 20;

/**
 * Search the view, then rings around it, calling `onResults` as each area answers.
 *
 * Nearer matches never move: farther ones are added below. It stops once there are enough to choose
 * from; pass the last answer back as `from` to go farther. When the dataset has nothing within
 * reach, the map providers are asked instead.
 */
export async function searchOutward(
	query: string,
	near: LatLng,
	view: MapView | null,
	onResults: (found: OutwardSearch) => void,
	{ from, signal }: { from?: OutwardSearch; signal?: AbortSignal } = {}
): Promise<OutwardSearch> {
	let found: OutwardSearch = from ?? { results: [], nextStep: 0 };
	const goal = found.results.length + ENOUGH;

	while (found.nextStep !== null && found.results.length < goal) {
		const params = new URLSearchParams({
			q: query,
			near: `${near.lat},${near.lng}`,
			step: String(found.nextStep)
		});
		if (view) params.set('view', view.join(','));
		const response = await fetch(`/api/places/search-outward/?${params}`, { signal });
		const payload = await response.json();
		if (!response.ok) throw new Error(apiErrorMessage(payload, 'Place search failed'));

		const seen = new Set(found.results.map((place) => place.id));
		const added: PlaceSearchResult[] = [];
		for (const place of (payload.results as Record<string, unknown>[]).map(toPlaceResult)) {
			if (seen.has(place.id)) continue;
			seen.add(place.id);
			added.push(place);
		}
		found = { results: [...found.results, ...added], nextStep: payload.next_step };
		if (added.length) onResults(found);
	}

	if (found.results.length === 0) {
		const { results } = await searchPlaces(query, near, signal);
		found = { results, nextStep: null };
		onResults(found);
	}
	return found;
}

/** Everything the dataset knows about a place drawn on the map. */
export type LocalPlaceDetails = {
	address: string;
	website: string;
	phone: string;
	opening_hours: string;
	cuisine: string;
	wheelchair: string;
	layer: string;
};

export async function fetchLocalPlace(id: string): Promise<LocalPlaceDetails> {
	const response = await fetch(`/api/places/local/?id=${encodeURIComponent(id)}`);
	const payload = await response.json();
	if (!response.ok) throw new Error(apiErrorMessage(payload, 'Unable to fetch place details'));
	return payload;
}
