<script lang="ts" module>
	/** What a place's tile carries: enough to draw and name it. The rest is read when it is picked. */
	export type MapPlace = {
		id: string;
		name: string;
		category: string;
		unverified: boolean;
		lat: number;
		lng: number;
	};
</script>

<script lang="ts">
	import * as maplibregl from 'maplibre-gl';
	import type { Map as MapLibreMap, MapMouseEvent } from 'maplibre-gl';
	import { Protocol } from 'pmtiles';
	import { loadPlaceTiles, type PlaceTiles } from '#lib/map/placesLayers.js';
	import { PLACE_KINDS, type PlaceKindId } from '#lib/map/placeKinds.js';

	interface Props {
		map?: MapLibreMap;
		visible?: boolean;
		/** The kinds of place to draw. The others are not even fetched. */
		kinds: readonly PlaceKindId[];
		onselect?: (place: MapPlace) => void;
	}

	let { map, visible = false, kinds, onselect }: Props = $props();

	const ATTRIBUTION = 'Foursquare, Overture Maps, OpenStreetMap (CDLA-Permissive-2.0, ODbL)';
	const MIN_ZOOM = 11;
	const LABEL_MIN_ZOOM = 15;
	const UNVERIFIED: any = ['==', ['get', 'unverified'], 1];

	const dotsId = (kind: PlaceKindId) => `places-${kind}-dots`;
	const labelsId = (kind: PlaceKindId) => `places-${kind}-labels`;

	// Nothing is asked of the server until the layer is first switched on.
	let tiles: PlaceTiles | null = $state(null);
	let requested = false;
	$effect(() => {
		if (!visible || requested) return;
		requested = true;
		void loadPlaceTiles().then((loaded) => (tiles = loaded));
	});

	function registerProtocol() {
		const lib = maplibregl as any;
		if (!lib.getProtocol?.('pmtiles')) lib.addProtocol('pmtiles', new Protocol().tile);
	}

	function addKind(m: MapLibreMap, kind: PlaceKindId, color: string, path: string) {
		const source = `places-${kind}`;
		if (!m.getSource(source)) {
			m.addSource(source, {
				type: 'vector',
				url: `pmtiles://${window.location.origin}${path}`,
				attribution: ATTRIBUTION
			});
		}
		if (!m.getLayer(dotsId(kind))) {
			// Under every label, or one kind's dots would cover another kind's names.
			const firstLabels = PLACE_KINDS.map((k) => labelsId(k.id)).find((id) => m.getLayer(id));
			m.addLayer(
				{
					id: dotsId(kind),
					type: 'circle',
					source,
					'source-layer': 'places',
					minzoom: MIN_ZOOM,
					paint: {
						'circle-radius': [
							'interpolate',
							['linear'],
							['zoom'],
							...[11, 2.2, 14, 3.2, 16, 5.2, 18, 6.8]
						] as any,
						'circle-color': color,
						'circle-opacity': ['case', UNVERIFIED, 0.38, 0.92],
						'circle-stroke-color': '#ffffff',
						'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 11, 0.5, 15, 1.4]
					}
				},
				firstLabels
			);
		}
		if (!m.getLayer(labelsId(kind))) {
			m.addLayer({
				id: labelsId(kind),
				type: 'symbol',
				source,
				'source-layer': 'places',
				minzoom: LABEL_MIN_ZOOM,
				layout: {
					'text-field': ['get', 'name'],
					'text-font': ['Noto Sans Regular'],
					'text-size': ['interpolate', ['linear'], ['zoom'], 15, 10, 17, 12],
					'text-max-width': 9,
					'text-anchor': 'top',
					'text-offset': [0, 0.9],
					'text-optional': true,
					'symbol-sort-key': ['case', UNVERIFIED, 1, 0]
				},
				paint: {
					'text-color': ['case', UNVERIFIED, '#6b7280', '#1f2937'],
					'text-halo-color': '#ffffff',
					'text-halo-width': 1.3
				}
			});
		}
	}

	/** Make the map draw exactly the chosen kinds. A hidden layer's tiles are not fetched. */
	function sync(m: MapLibreMap, files: PlaceTiles, shown: readonly PlaceKindId[]) {
		for (const { id, color } of PLACE_KINDS) {
			const path = files[id];
			const on = shown.includes(id);
			if (on && path) addKind(m, id, color, path);
			const visibility = on ? 'visible' : 'none';
			for (const layer of [dotsId(id), labelsId(id)]) {
				if (m.getLayer(layer) && m.getLayoutProperty(layer, 'visibility') !== visibility) {
					m.setLayoutProperty(layer, 'visibility', visibility);
				}
			}
		}
	}

	$effect(() => {
		const m = map;
		const files = tiles;
		const shown = visible ? [...kinds] : [];
		if (!m || !files) return;
		registerProtocol();
		// A basemap switch drops every layer added here, and layers cannot be added before the new
		// style has loaded; both cases are met again at the next of these events.
		const apply = () => {
			try {
				sync(m, files, shown);
			} catch (error) {
				if (!/style is not done loading/i.test(String(error))) throw error;
			}
		};
		apply();
		const events = ['load', 'style.load', 'styledata'] as const;
		for (const event of events) m.on(event, apply);
		return () => {
			for (const event of events) m.off(event, apply);
		};
	});

	function placeAt(m: MapLibreMap, event: MapMouseEvent) {
		const layers = PLACE_KINDS.flatMap(({ id }) => [dotsId(id), labelsId(id)]).filter((id) =>
			m.getLayer(id)
		);
		return layers.length ? m.queryRenderedFeatures(event.point, { layers })[0] : undefined;
	}

	$effect(() => {
		const m = map;
		if (!m || !visible) return;

		const pick = (event: MapMouseEvent) => {
			const feature = placeAt(m, event);
			if (feature?.geometry.type !== 'Point') return;
			const [lng, lat] = feature.geometry.coordinates;
			const { id, name, category, unverified } = feature.properties;
			onselect?.({
				id: String(id),
				name: String(name),
				category: String(category ?? ''),
				unverified: Number(unverified) === 1,
				lat,
				lng
			});
		};
		// Other layers set the pointer too: only clear it when it was set here.
		let ownsCursor = false;
		const hover = (event: MapMouseEvent) => {
			const hit = Boolean(placeAt(m, event));
			if (hit) m.getCanvas().style.cursor = 'pointer';
			else if (ownsCursor) m.getCanvas().style.cursor = '';
			ownsCursor = hit;
		};
		m.on('click', pick);
		m.on('mousemove', hover);
		return () => {
			m.off('click', pick);
			m.off('mousemove', hover);
			if (ownsCursor) m.getCanvas().style.cursor = '';
		};
	});
</script>
