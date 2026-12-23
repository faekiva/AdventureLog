/**
 * Which PMTiles files the Businesses and POIs layers read.
 *
 * The tiles volume publishes `/tiles/regions.json` once several regions are in the dataset; when
 * it is there the layers read the multi-region files, and when it is missing (today's Chicago-only
 * volume) they keep reading the legacy Chicago files.
 */

export type PlacesLayerFiles = {
	businesses: string;
	pois: string;
};

export const LEGACY_PLACES_LAYERS: PlacesLayerFiles = {
	businesses: '/tiles/chicago-businesses.pmtiles',
	pois: '/tiles/chicago-osm-pois.pmtiles'
};

export const REGION_PLACES_LAYERS: PlacesLayerFiles = {
	businesses: '/tiles/places-businesses.pmtiles',
	pois: '/tiles/places-pois.pmtiles'
};

export const REGIONS_MANIFEST_URL = '/tiles/regions.json';

export type RegionEntry = {
	id: string;
	name: string;
	bbox: [number, number, number, number];
	businesses?: number;
	pois?: number;
	built_at?: string;
};

export type RegionsManifest = {
	version: number;
	generated_at?: string;
	regions: RegionEntry[];
};

/** A manifest this frontend understands, or null for anything else. */
export function parseRegionsManifest(payload: unknown): RegionsManifest | null {
	if (!payload || typeof payload !== 'object') return null;
	const manifest = payload as Partial<RegionsManifest>;
	if (manifest.version !== 1 || !Array.isArray(manifest.regions)) return null;
	return manifest as RegionsManifest;
}

/** The files to read for a manifest: the multi-region pair when there is one, else the legacy pair. */
export function placesLayerFilesFor(manifest: RegionsManifest | null): PlacesLayerFiles {
	return manifest ? REGION_PLACES_LAYERS : LEGACY_PLACES_LAYERS;
}

type FetchLike = (
	input: string,
	init?: { cache?: string }
) => Promise<{
	ok: boolean;
	json: () => Promise<unknown>;
}>;

/** Read `/tiles/regions.json` and pick the tile files; any failure falls back to the legacy pair. */
export async function loadPlacesLayerFiles(
	fetchImpl: FetchLike = fetch as unknown as FetchLike
): Promise<PlacesLayerFiles> {
	try {
		const response = await fetchImpl(REGIONS_MANIFEST_URL, { cache: 'no-store' });
		if (!response.ok) return LEGACY_PLACES_LAYERS;
		return placesLayerFilesFor(parseRegionsManifest(await response.json()));
	} catch {
		return LEGACY_PLACES_LAYERS;
	}
}
