<script lang="ts">
	import { onMount } from 'svelte';
	import * as maplibregl from 'maplibre-gl';
	import { Protocol } from 'pmtiles';
	import { loadPlacesLayerFiles, type PlacesLayerFiles } from '#lib/map/placesLayers.js';
	import {
		DEFAULT_PLACE_KINDS,
		placeColorExpression,
		placeFilterExpression,
		type PlaceKindId
	} from '#lib/map/placeKinds.js';

	export type BusinessPlace = {
		id: string;
		name: string;
		category: string;
		category_group?: string;
		address: string;
		website: string;
		phone?: string;
		hours?: string;
		cuisine?: string;
		wheelchair?: string;
		source?: string;
		unverified?: boolean;
		kind?: 'business' | 'poi';
		lat: number;
		lng: number;
	};

	interface Props {
		map?: any;
		visible?: boolean;
		variant?: 'business' | 'poi';
		/** The kinds of place to draw; the rest stay in the tiles, hidden. */
		kinds?: readonly PlaceKindId[];
		onselect?: (place: BusinessPlace) => void;
	}

	let {
		map = undefined,
		visible = false,
		variant = 'business',
		kinds = DEFAULT_PLACE_KINDS,
		onselect
	}: Props = $props();

	const variants = {
		business: {
			source: 'chicago-businesses',
			dots: 'businesses-dots',
			labels: 'businesses-labels',
			sourceLayer: 'places',
			minzoom: 11,
			radius: [11, 2.2, 14, 3.2, 16, 5.2, 18, 6.8],
			attribution: 'Foursquare, Overture Maps, OpenStreetMap (CDLA-Permissive-2.0, ODbL)'
		},
		poi: {
			source: 'chicago-osm-pois',
			dots: 'osm-pois-dots',
			labels: 'osm-pois-labels',
			sourceLayer: 'pois',
			minzoom: 12,
			radius: [12, 2, 14, 3, 16, 4.6, 18, 6],
			attribution: 'OpenStreetMap (ODbL)'
		}
	};

	// The tile files come from /tiles/regions.json: the multi-region pair when it is published, the
	// legacy Chicago pair when it is not. Nothing is added until that resolves, so the layer never
	// starts on the wrong file.
	let layerFiles: PlacesLayerFiles | null = $state(null);

	// Derived from the variant prop: the component is instantiated once per layer.
	let conf = $derived.by(() => {
		const base = variants[variant];
		const pmtiles =
			layerFiles === null ? null : variant === 'poi' ? layerFiles.pois : layerFiles.businesses;
		return { ...base, pmtiles };
	});
	let layerIds = $derived([conf.dots, conf.labels]);

	let protocolReady = false;
	function registerProtocol() {
		if (protocolReady || typeof window === 'undefined') return;
		const existing = (maplibregl as any).getProtocol?.('pmtiles');
		if (!existing) {
			const protocol = new Protocol();
			(maplibregl as any).addProtocol('pmtiles', protocol.tile);
		}
		protocolReady = true;
	}

	function sourceUrl(): string {
		return `pmtiles://${window.location.origin}${conf.pmtiles}`;
	}

	function setVisibility(m: any) {
		const value = visible ? 'visible' : 'none';
		for (const id of layerIds) {
			if (m.getLayer(id)) m.setLayoutProperty(id, 'visibility', value);
		}
	}

	function addLayers(m: any) {
		if (!m || typeof m.addSource !== 'function') return;
		if (!m.isStyleLoaded?.()) return;
		if (!conf.pmtiles) return;
		if (!m.getSource(conf.source)) {
			m.addSource(conf.source, {
				type: 'vector',
				url: sourceUrl(),
				attribution: conf.attribution
			});
		}
		if (!m.getLayer(conf.dots)) {
			m.addLayer({
				id: conf.dots,
				type: 'circle',
				source: conf.source,
				'source-layer': conf.sourceLayer,
				minzoom: conf.minzoom,
				layout: { visibility: visible ? 'visible' : 'none' },
				filter: placeFilterExpression(kinds),
				paint: {
					'circle-radius': ['interpolate', ['linear'], ['zoom'], ...conf.radius],
					'circle-color': placeColorExpression(),
					'circle-opacity': ['case', ['==', ['get', 'unverified'], 1], 0.38, 0.92],
					'circle-stroke-color': '#ffffff',
					'circle-stroke-width': ['interpolate', ['linear'], ['zoom'], 11, 0.5, 15, 1.4]
				}
			});
		}
		if (!m.getLayer(conf.labels)) {
			m.addLayer({
				id: conf.labels,
				type: 'symbol',
				source: conf.source,
				'source-layer': conf.sourceLayer,
				minzoom: 15,
				filter: placeFilterExpression(kinds),
				layout: {
					visibility: visible ? 'visible' : 'none',
					'text-field': ['get', 'name'],
					'text-font': ['Noto Sans Regular'],
					'text-size': ['interpolate', ['linear'], ['zoom'], 15, 10, 17, 12],
					'text-max-width': 9,
					'text-anchor': 'top',
					'text-offset': [0, 0.9],
					'text-optional': true,
					'symbol-sort-key': ['case', ['==', ['get', 'unverified'], 1], 0, 1]
				},
				paint: {
					'text-color': ['case', ['==', ['get', 'unverified'], 1], '#6b7280', '#1f2937'],
					'text-halo-color': '#ffffff',
					'text-halo-width': 1.3
				}
			});
		}
		setVisibility(m);
	}

	function handleClick(e: any) {
		const m = map;
		if (!m || !visible) return;
		const available = layerIds.filter((id) => m.getLayer(id));
		if (available.length === 0) return;
		let features: any[] = [];
		try {
			features = m.queryRenderedFeatures(e.point, { layers: available });
		} catch {
			features = [];
		}
		if (!features.length) return;
		const f = features[0];
		const p = f.properties || {};
		const coords = f.geometry?.coordinates || [];
		if (p.name == null || coords.length < 2) return;
		onselect?.({
			id: String(p.id ?? ''),
			name: String(p.name),
			category: String(p.category ?? ''),
			category_group: String(p.category_group ?? ''),
			address: String(p.address ?? ''),
			website: String(p.website ?? ''),
			phone: String(p.phone ?? ''),
			hours: String(p.hours ?? ''),
			cuisine: String(p.cuisine ?? ''),
			wheelchair: String(p.wheelchair ?? ''),
			source: String(p.source ?? ''),
			unverified: Number(p.unverified ?? 0) === 1,
			kind: variant,
			lng: Number(coords[0]),
			lat: Number(coords[1])
		});
	}

	// Two of these layers share one canvas: only the one that set the pointer clears it.
	let ownsCursor = false;

	function handleMouseMove(e: any) {
		const m = map;
		if (!m || !visible) return;
		const canvas = m.getCanvas?.();
		if (!canvas) return;
		const available = layerIds.filter((id) => m.getLayer(id));
		let hit = false;
		if (available.length) {
			try {
				hit = m.queryRenderedFeatures(e.point, { layers: available }).length > 0;
			} catch {
				hit = false;
			}
		}
		if (hit) canvas.style.cursor = 'pointer';
		else if (ownsCursor) canvas.style.cursor = '';
		ownsCursor = hit;
	}

	onMount(() => {
		registerProtocol();
		void loadPlacesLayerFiles().then((files) => {
			layerFiles = files;
		});
	});

	$effect(() => {
		const m = map;
		const cfg = conf;
		if (!m) return;
		registerProtocol();
		const attach = () => addLayers(m);
		if (m.isStyleLoaded?.()) attach();
		m.on('style.load', attach);
		m.on('styledata', attach);
		m.on('load', attach);
		m.on('click', handleClick);
		m.on('mousemove', handleMouseMove);
		return () => {
			m.off('style.load', attach);
			m.off('styledata', attach);
			m.off('load', attach);
			m.off('click', handleClick);
			m.off('mousemove', handleMouseMove);
			void cfg;
		};
	});

	$effect(() => {
		const m = map;
		const isVisible = visible;
		const cfg = conf;
		if (!m) return;
		if (!m.getLayer(cfg.dots)) return;
		const value = isVisible ? 'visible' : 'none';
		for (const id of [cfg.dots, cfg.labels]) {
			if (m.getLayer(id)) m.setLayoutProperty(id, 'visibility', value);
		}
	});

	$effect(() => {
		const m = map;
		const filter = placeFilterExpression(kinds);
		const cfg = conf;
		if (!m) return;
		for (const id of [cfg.dots, cfg.labels]) {
			if (m.getLayer(id)) m.setFilter(id, filter);
		}
	});
</script>
