import { describe, expect, it } from 'vitest';
import {
	LEGACY_PLACES_LAYERS,
	REGION_PLACES_LAYERS,
	REGIONS_MANIFEST_URL,
	loadPlacesLayerFiles,
	parseRegionsManifest,
	placesLayerFilesFor
} from './placesLayers.js';

const MANIFEST = {
	version: 1,
	generated_at: '2027-01-03T10:12:00Z',
	regions: [
		{
			id: 'chicago',
			name: 'Chicago',
			bbox: [-87.94, 41.64, -87.52, 42.03],
			businesses: 79469,
			pois: 2595,
			built_at: '2027-01-03T10:05:00Z'
		}
	]
};

function respond(ok: boolean, body?: unknown) {
	return async () => ({ ok, json: async () => body });
}

describe('the places layer files', () => {
	it('reads the multi-region files when /tiles/regions.json is published', async () => {
		// Given the tiles volume serves a version 1 regions.json
		const asked: string[] = [];
		const files = await loadPlacesLayerFiles(async (url) => {
			asked.push(url);
			return { ok: true, json: async () => MANIFEST };
		});

		// When the layer asks which files to read
		// Then it reads the multi-region pair from the manifest url
		expect(asked).toEqual([REGIONS_MANIFEST_URL]);
		expect(files).toEqual(REGION_PLACES_LAYERS);
		expect(files).toEqual({
			businesses: '/tiles/places-businesses.pmtiles',
			pois: '/tiles/places-pois.pmtiles'
		});
	});

	it('keeps the legacy Chicago files when regions.json is not there yet', async () => {
		// Given a tiles volume without regions.json
		const files = await loadPlacesLayerFiles(respond(false));

		// Then the layers read today's Chicago files
		expect(files).toEqual(LEGACY_PLACES_LAYERS);
		expect(files).toEqual({
			businesses: '/tiles/chicago-businesses.pmtiles',
			pois: '/tiles/chicago-osm-pois.pmtiles'
		});
	});

	it('falls back to the legacy files when the manifest cannot be read', async () => {
		// Given regions.json that fails to fetch or does not parse
		const networkError = async () => {
			throw new Error('offline');
		};
		const brokenJson = async () => ({
			ok: true,
			json: async () => {
				throw new SyntaxError('unexpected token');
			}
		});

		// Then the legacy files are used either way
		expect(await loadPlacesLayerFiles(networkError)).toEqual(LEGACY_PLACES_LAYERS);
		expect(await loadPlacesLayerFiles(brokenJson)).toEqual(LEGACY_PLACES_LAYERS);
	});

	it('accepts only a version 1 manifest with a regions list', () => {
		// Given payloads this frontend does not understand
		for (const payload of [
			null,
			'regions',
			{},
			{ version: 2, regions: [] },
			{ version: 1, regions: 'chicago' }
		]) {
			// Then they are not a manifest and the legacy files stay
			expect(parseRegionsManifest(payload)).toBeNull();
			expect(placesLayerFilesFor(parseRegionsManifest(payload))).toEqual(LEGACY_PLACES_LAYERS);
		}
		expect(parseRegionsManifest(MANIFEST)).toEqual(MANIFEST);
		expect(placesLayerFilesFor(parseRegionsManifest(MANIFEST))).toEqual(REGION_PLACES_LAYERS);
	});
});
