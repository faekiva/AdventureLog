<script lang="ts">
	import {
		formatDuration,
		formatStopDate,
		formatStopTime,
		type DawarichCandidate,
		type DawarichStop
	} from '#lib/dawarich.js';

	interface Props {
		stops: DawarichStop[];
		guesses: Record<string, DawarichCandidate | null>;
		/** Stop under the pointer, shared with the map. */
		hoveredKey?: string | null;
		onopenstop?: (stopId: string) => void;
	}

	let { stops, guesses, hoveredKey = $bindable(null), onopenstop }: Props = $props();
</script>

<ol class="space-y-0.5 overflow-y-auto p-2">
	{#each stops as stop, index (stop.id)}
		{#if index === 0 || stops[index - 1].date !== stop.date}
			<li class="px-3 pt-3 pb-1 text-xs font-semibold text-base-content/60">
				{formatStopDate(stop.date)}
			</li>
		{/if}
		<li>
			<button
				type="button"
				class="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left {hoveredKey === stop.id
					? 'bg-base-200'
					: ''}"
				onclick={() => onopenstop?.(stop.id)}
				onmouseenter={() => (hoveredKey = stop.id)}
				onmouseleave={() => (hoveredKey = null)}
			>
				<span
					class="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-red-500 text-xs font-bold text-white"
				>
					{index + 1}
				</span>
				<span class="min-w-0 flex-1">
					<span class="block truncate font-medium">
						{guesses[stop.id]?.name ?? 'No place found nearby'}
					</span>
					<span class="block text-xs text-base-content/70">
						{formatStopTime(stop.start_at)} – {formatStopTime(stop.end_at)} · {formatDuration(
							stop.duration_seconds
						)}
					</span>
				</span>
			</button>
		</li>
	{/each}
</ol>
