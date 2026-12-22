<script lang="ts">
	import { onMount } from 'svelte';
	import { MapLibre, Marker } from 'svelte-maplibre';
	import { getBasemapUrl } from '#lib';
	import { configureMapLibreWorker } from '#lib/map/maplibreWorker.js';

	interface CandidatePin {
		key: string;
		latitude: number | null;
		longitude: number | null;
		name: string;
	}

	interface Props {
		latitude: number;
		longitude: number;
		candidates?: CandidatePin[];
		selectedKey?: string | null;
	}

	let { latitude, longitude, candidates = [], selectedKey = null }: Props = $props();
	let host: HTMLDivElement | null = $state(null);
	let visible = $state(false);
	const style = getBasemapUrl('default');

	configureMapLibreWorker();

	onMount(() => {
		if (!host || typeof IntersectionObserver === 'undefined') {
			visible = true;
			return;
		}
		const observer = new IntersectionObserver(
			(entries) => {
				if (entries.some((entry) => entry.isIntersecting)) {
					visible = true;
					observer.disconnect();
				}
			},
			{ rootMargin: '200px' }
		);
		observer.observe(host);
		return () => observer.disconnect();
	});

	const pins = $derived(
		candidates.filter(
			(c): c is CandidatePin & { latitude: number; longitude: number } =>
				c.latitude !== null &&
				c.longitude !== null &&
				(Math.abs(c.latitude - latitude) > 1e-5 || Math.abs(c.longitude - longitude) > 1e-5)
		)
	);
</script>

<div bind:this={host} class="h-32 w-full overflow-hidden rounded-lg border border-base-300 bg-base-200">
	{#if visible}
		<MapLibre
			{style}
			center={[longitude, latitude]}
			zoom={15}
			standardControls={false}
			zoomLevelsToOverscale={null}
			class="h-full w-full"
		>
			{#each pins as pin (pin.key)}
				<Marker lngLat={[pin.longitude, pin.latitude]}>
					<div
						class="h-2.5 w-2.5 rounded-full border-2 border-white shadow {pin.key === selectedKey
							? 'bg-primary'
							: 'bg-base-content/50'}"
						title={pin.name}
					></div>
				</Marker>
			{/each}
			<Marker lngLat={[longitude, latitude]}>
				<div
					class="grid h-6 w-6 place-items-center rounded-full border-2 border-white bg-red-500 text-xs shadow-lg"
					title="Stop"
				>
					•
				</div>
			</Marker>
		</MapLibre>
	{/if}
</div>
