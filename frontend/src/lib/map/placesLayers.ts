/**
 * Where the map's Places layer reads each kind of place from.
 *
 * The tiles volume holds one PMTiles file per kind, named in `/tiles/regions.json`. The map fetches
 * only the kinds that are switched on, and each file was thinned against its own kind alone, so a
 * rare place is not dropped to make room for the offices around it.
 */

import type { PlaceKindId } from './placeKinds.js';

export const REGIONS_MANIFEST_URL = '/tiles/regions.json';

export type PlaceTiles = Partial<Record<PlaceKindId, string>>;

type Manifest = { generated_at?: string; kinds?: Record<string, string> };

/** A path per kind; the publish time in it lets the browser keep a file until the next publish. */
export function placeTilesFor(manifest: unknown): PlaceTiles {
	const { generated_at = '', kinds } = (manifest ?? {}) as Manifest;
	if (!kinds || typeof kinds !== 'object') return {};
	const version = encodeURIComponent(generated_at);
	return Object.fromEntries(
		Object.entries(kinds).map(([kind, file]) => [kind, `/tiles/${file}?v=${version}`])
	);
}

type FetchLike = (
	input: string,
	init?: { cache?: RequestCache }
) => Promise<{ ok: boolean; json: () => Promise<unknown> }>;

/** No files when the manifest is missing: the layer then draws nothing. */
export async function loadPlaceTiles(fetchImpl: FetchLike = fetch): Promise<PlaceTiles> {
	try {
		const response = await fetchImpl(REGIONS_MANIFEST_URL, { cache: 'no-cache' });
		return response.ok ? placeTilesFor(await response.json()) : {};
	} catch {
		return {};
	}
}
