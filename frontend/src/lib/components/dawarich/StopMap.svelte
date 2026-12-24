<script lang="ts">
	import { untrack } from 'svelte';
	import { page } from '$app/state';
	import { CircleLayer, GeoJSON, LineLayer, Marker, SymbolLayer } from 'svelte-maplibre';
	import { getIsDarkMode, normalizeBasemapType } from '#lib';
	import FullMap from '#lib/components/map/FullMap.svelte';
	import MapNearbyRadiusLayer from '#lib/components/map/MapNearbyRadiusLayer.svelte';
	import { safeMapResize } from '#lib/map/renderGuard.js';
	import {
		candidateGeoJson,
		dayPins,
		formatStopTime,
		placedEntries,
		queueBounds,
		stopBounds,
		type DawarichCandidate,
		type DawarichDayEntry,
		type DawarichStop
	} from '#lib/dawarich.js';

	interface Props {
		stops: DawarichStop[];
		/** The stop under review, or null to show the whole queue. */
		stop?: DawarichStop | null;
		candidates?: DawarichCandidate[];
		selected?: DawarichCandidate | null;
		radiusM?: number;
		/** The rest of the day the stop is on. */
		dayEntries?: DawarichDayEntry[];
		/** Entry of that day to show together with the stop, or 'day' for all of them. */
		focus?: string | null;
		/** Candidate key or stop id under the pointer, shared with the list beside the map. */
		hoveredKey?: string | null;
		/** Changes when the page gives the map a different size, so the view is fitted again. */
		sizeKey?: unknown;
		onselect?: (candidate: DawarichCandidate) => void;
		onopenstop?: (stopId: string) => void;
	}

	let {
		stops,
		stop = null,
		candidates = [],
		selected = null,
		radiusM = 250,
		dayEntries = [],
		focus = null,
		hoveredKey = $bindable(null),
		sizeKey = null,
		onselect,
		onopenstop
	}: Props = $props();

	const PLACES_SOURCE = 'dawarich-candidates';
	const DOTS = 'dawarich-candidate-dots';
	const LABELS = 'dawarich-candidate-labels';
	// Fingers need a bigger target than the dots; the nearest place inside it wins.
	const TAP_RADIUS_PX = 18;
	const HOVER_RADIUS_PX = 8;

	let map: any = $state(undefined);
	/** The whole day is about the order of its stops; the places around one of them step aside. */
	const wholeDay = $derived(focus === 'day');
	let basemapType = $state(normalizeBasemapType(page.data.user?.map_style));
	let hasGlyphs = $state(false);
	let dark = $state(false);
	let ownColor = $state('#3e6b57');

	// The selected place is drawn as its own marker with a name tag, not as a dot as well.
	const data = $derived(
		candidateGeoJson(stop && !wholeDay ? candidates.filter((c) => c.key !== selected?.key) : [])
	);
	const hovered = $derived(
		hoveredKey && hoveredKey !== selected?.key
			? (candidates.find((c) => c.key === hoveredKey) ?? null)
			: null
	);
	const farSelection = $derived(selected && (selected.distance_m ?? 0) > radiusM ? selected : null);
	const day = $derived(placedEntries(dayEntries).filter((e) => !e.all_day));
	const pins = $derived(stop ? dayPins(dayEntries.filter((e) => e.stop_id !== stop.id)) : []);
	const focused = $derived(wholeDay ? day : day.filter((e) => e.key === focus));
	const target = $derived.by(() => {
		if (!stop) return queueBounds(stops);
		if (focused.length > 0) return queueBounds([stop, ...focused]);
		return stopBounds(stop, radiusM, farSelection);
	});
	const dayLine = $derived({
		type: 'Feature' as const,
		properties: {},
		geometry: {
			type: 'LineString' as const,
			coordinates: day.map((e) => [e.longitude, e.latitude])
		}
	});
	const initialBounds = untrack(() => target ?? undefined);

	// Follow the review, not every render: only a different stop, circle, far-away pick or map
	// size moves the camera, so panning around by hand is left alone.
	const targetKey = $derived(JSON.stringify([target, sizeKey]));
	let fittedKey = '';

	$effect(() => {
		const key = targetKey;
		if (!map || key === fittedKey) return;
		const first = fittedKey === '';
		fittedKey = key;
		const bounds = untrack(() => target);
		if (!bounds) return;
		const frame = requestAnimationFrame(() => {
			safeMapResize(map);
			const narrow = map.getContainer().clientWidth < 640;
			// Pins can sit right at the edge of an overview: keep them clear of the controls above
			// and the attribution below.
			const overview = !stop || focused.length > 0;
			map.fitBounds(bounds, {
				padding: overview ? { top: 72, bottom: 72, left: 48, right: 48 } : narrow ? 24 : 48,
				maxZoom: 17,
				duration: first ? 0 : 700
			});
		});
		return () => cancelAnimationFrame(frame);
	});

	/** The theme's primary colour as rgb. Themes mix hex and oklch, and MapLibre cannot read oklch. */
	function primaryColor(): string | null {
		const context = document.createElement('canvas').getContext('2d');
		const color = getComputedStyle(document.documentElement).getPropertyValue('--color-primary');
		if (!context || !CSS.supports('color', color.trim())) return null;
		context.fillStyle = color.trim();
		context.fillRect(0, 0, 1, 1);
		const [red, green, blue] = context.getImageData(0, 0, 1, 1).data;
		return `rgb(${red}, ${green}, ${blue})`;
	}

	// Raster basemaps carry no fonts, so text layers cannot draw on them.
	$effect(() => {
		if (!map) return;
		const readStyle = () => {
			hasGlyphs = Boolean(map.getStyle()?.glyphs);
			dark = getIsDarkMode();
			ownColor = primaryColor() ?? ownColor;
		};
		if (map.isStyleLoaded()) readStyle();
		map.on('style.load', readStyle);
		return () => map.off('style.load', readStyle);
	});

	function candidateAt(point: { x: number; y: number }, reach: number): DawarichCandidate | null {
		const byKey = (key: unknown) => candidates.find((c) => c.key === key) ?? null;
		if (map.getLayer(LABELS)) {
			const label = map.queryRenderedFeatures([point.x, point.y], { layers: [LABELS] })[0];
			if (label) return byKey(label.properties.key);
		}
		if (!map.getLayer(DOTS)) return null;
		const box = [
			[point.x - reach, point.y - reach],
			[point.x + reach, point.y + reach]
		];
		let best: DawarichCandidate | null = null;
		let bestDistance = Infinity;
		for (const feature of map.queryRenderedFeatures(box, { layers: [DOTS] })) {
			const at = map.project(feature.geometry.coordinates);
			const distance = Math.hypot(at.x - point.x, at.y - point.y);
			if (distance < bestDistance) {
				bestDistance = distance;
				best = byKey(feature.properties.key);
			}
		}
		return best;
	}

	$effect(() => {
		if (!map) return;
		const handleClick = (event: any) => {
			const candidate = candidateAt(event.point, TAP_RADIUS_PX);
			if (candidate) onselect?.(candidate);
		};
		const handleMove = (event: any) => {
			const key = candidateAt(event.point, HOVER_RADIUS_PX)?.key ?? null;
			hoveredKey = key;
			map.getCanvas().style.cursor = key ? 'pointer' : '';
		};
		const handleLeave = () => (hoveredKey = null);
		map.on('click', handleClick);
		map.on('mousemove', handleMove);
		map.on('mouseout', handleLeave);
		return () => {
			map.off('click', handleClick);
			map.off('mousemove', handleMove);
			map.off('mouseout', handleLeave);
		};
	});
</script>

<!-- The tag sits on the side facing away from the stop, so it never covers the stop itself. -->
{#snippet nameTag(candidate: DawarichCandidate, tone: string)}
	{@const below = stop !== null && (candidate.latitude ?? 0) < stop.latitude}
	<div
		class="pointer-events-none absolute left-1/2 max-w-56 -translate-x-1/2 truncate rounded-lg px-2 py-1 text-xs font-semibold whitespace-nowrap shadow-lg {below
			? 'top-full mt-1.5'
			: 'bottom-full mb-1.5'} {tone}"
	>
		{candidate.name}
	</div>
{/snippet}

<!-- Outside its marker's box, so the pin itself stays on the point. -->
{#snippet timeTag(text: string)}
	<span
		class="pointer-events-none absolute top-full left-1/2 mt-0.5 -translate-x-1/2 rounded bg-base-100 px-1 text-[11px] font-semibold whitespace-nowrap text-base-content shadow"
	>
		{text}
	</span>
{/snippet}

<FullMap
	bind:map
	bind:basemapType
	bounds={initialBounds}
	mapClickEnabled={false}
	mapClass="h-full w-full"
>
	{#snippet overlays()}
		{#if stop}
			<MapNearbyRadiusLayer
				visible={!wholeDay}
				center={{ lng: stop.longitude, lat: stop.latitude }}
				radiusMeters={radiusM}
			/>
			{#if wholeDay && day.length > 1}
				<!-- The order of the day, not the route taken: Dawarich's points are not read here. -->
				<GeoJSON id="dawarich-day-line" data={dayLine}>
					<LineLayer
						paint={{
							'line-color': ownColor,
							'line-width': 2.5,
							'line-opacity': 0.7,
							'line-dasharray': [2, 2]
						}}
					/>
				</GeoJSON>
			{/if}
			<GeoJSON id={PLACES_SOURCE} {data}>
				<CircleLayer
					id={DOTS}
					interactive={false}
					layout={{ 'circle-sort-key': ['-', ['get', 'rank']] }}
					paint={{
						'circle-radius': [
							'interpolate',
							['linear'],
							['zoom'],
							12,
							['case', ['get', 'own'], 5, 2.5],
							16,
							['case', ['get', 'own'], 8, 5.5],
							18,
							['case', ['get', 'own'], 10, 8]
						],
						'circle-color': ['case', ['get', 'own'], ownColor, dark ? '#cbd5e1' : '#475569'],
						'circle-stroke-color': dark ? '#0f172a' : '#ffffff',
						'circle-stroke-width': 1.5
					}}
				/>
				{#if hasGlyphs}
					<SymbolLayer
						id={LABELS}
						interactive={false}
						minzoom={14.5}
						layout={{
							'text-field': ['get', 'name'],
							'text-font': ['Noto Sans Regular'],
							'text-size': ['interpolate', ['linear'], ['zoom'], 15, 11, 18, 14],
							'text-max-width': 9,
							'text-variable-anchor': ['top', 'bottom', 'left', 'right'],
							'text-radial-offset': 0.8,
							'text-justify': 'auto',
							'symbol-sort-key': ['get', 'rank']
						}}
						paint={{
							'text-color': dark ? '#f1f5f9' : '#1f2937',
							'text-halo-color': dark ? '#0f172a' : '#ffffff',
							'text-halo-width': 1.5
						}}
					/>
				{/if}
			</GeoJSON>

			<Marker
				lngLat={[stop.longitude, stop.latitude]}
				interactive={false}
				class="pointer-events-none"
			>
				<div class="relative grid h-6 w-6 place-items-center" title="Where you stopped">
					<span class="absolute inset-0 rounded-full bg-red-500/30 motion-safe:animate-ping"></span>
					<span class="h-4 w-4 rounded-full border-[3px] border-white bg-red-500 shadow-lg"></span>
					{#if wholeDay}{@render timeTag(formatStopTime(stop.start_at))}{/if}
				</div>
			</Marker>

			{#each pins as pin (pin[0].key)}
				{@const [first] = pin}
				{@const active = pin.some((e) => e.key === hoveredKey || e.key === focus)}
				<Marker
					lngLat={[first.longitude, first.latitude]}
					class={[
						active ? 'map-pin-active' : '',
						first.status !== 'pending' && 'pointer-events-none'
					]
						.filter(Boolean)
						.join(' ')}
				>
					<div class="relative">
						{#if first.status === 'pending' && first.stop_id}
							{@const stopId = first.stop_id}
							<button
								type="button"
								class="h-5 w-5 cursor-pointer rounded-full border-2 border-white bg-red-500 text-xs font-bold text-white shadow-lg {active
									? 'scale-125'
									: ''}"
								aria-label="Review the stop at {formatStopTime(first.start_at)}"
								onclick={() => onopenstop?.(stopId)}
								onmouseenter={() => (hoveredKey = first.key)}
								onmouseleave={() => (hoveredKey = null)}
							>
								?
							</button>
						{:else}
							<span
								class="grid h-5 w-5 place-items-center rounded-full border-2 border-white text-[10px] text-white shadow-lg {first.status ===
								'visited'
									? 'bg-primary'
									: 'bg-neutral'} {active ? 'scale-125' : ''}"
							>
								{first.status === 'visited' ? '✓' : '–'}
							</span>
						{/if}
						{@render timeTag(
							`${active && first.name ? `${first.name} · ` : ''}${pin
								.map((e) => (e.all_day ? 'All day' : formatStopTime(e.start_at)))
								.join(', ')}`
						)}
					</div>
				</Marker>
			{/each}

			{#if hovered && hovered.latitude !== null && hovered.longitude !== null}
				<Marker
					lngLat={[hovered.longitude, hovered.latitude]}
					interactive={false}
					class="map-pin-active pointer-events-none"
				>
					<div class="relative h-4 w-4 rounded-full border-2 border-white bg-neutral shadow-lg">
						{@render nameTag(hovered, 'bg-neutral text-neutral-content')}
					</div>
				</Marker>
			{/if}

			{#if !wholeDay && selected && selected.latitude !== null && selected.longitude !== null}
				<Marker
					lngLat={[selected.longitude, selected.latitude]}
					interactive={false}
					class="map-pin-active pointer-events-none"
				>
					<div
						class="relative grid h-6 w-6 place-items-center rounded-full border-2 border-white bg-primary text-xs text-primary-content shadow-lg"
					>
						✓
						{@render nameTag(selected, 'bg-primary text-primary-content')}
					</div>
				</Marker>
			{/if}
		{:else}
			{#each stops as item, index (item.id)}
				<Marker
					lngLat={[item.longitude, item.latitude]}
					class={hoveredKey === item.id ? 'map-pin-active' : ''}
				>
					<button
						type="button"
						class="grid h-8 w-8 cursor-pointer place-items-center rounded-full border-2 border-white text-xs font-bold text-white shadow-lg transition-transform hover:scale-110 {hoveredKey ===
						item.id
							? 'scale-110 bg-primary'
							: 'bg-red-500'}"
						aria-label="Review stop {index + 1}"
						onclick={() => onopenstop?.(item.id)}
						onmouseenter={() => (hoveredKey = item.id)}
						onmouseleave={() => (hoveredKey = null)}
					>
						{index + 1}
					</button>
				</Marker>
			{/each}
		{/if}
	{/snippet}
</FullMap>
