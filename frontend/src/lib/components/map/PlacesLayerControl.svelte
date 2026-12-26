<script lang="ts">
	import { DEFAULT_PLACE_KINDS, PLACE_KINDS, type PlaceKindId } from '#lib/map/placeKinds.js';
	import StoreIcon from '~icons/mdi/storefront-outline';
	import ChevronDownIcon from '~icons/mdi/chevron-down';

	interface Props {
		visible: boolean;
		kinds: PlaceKindId[];
	}

	let { visible = $bindable(), kinds = $bindable() }: Props = $props();

	const sections = [
		{ title: 'For a trip', kinds: PLACE_KINDS.filter((k) => DEFAULT_PLACE_KINDS.includes(k.id)) },
		{ title: 'Everyday', kinds: PLACE_KINDS.filter((k) => !DEFAULT_PLACE_KINDS.includes(k.id)) }
	];
	const allKinds = PLACE_KINDS.map((k) => k.id);

	let open = $state(false);
	let root: HTMLDivElement | undefined = $state();
	let screenHeight = $state(0);

	// The map page clips whatever runs past the screen, so the menu gets the room below the button.
	// innerHeight, not vh: vh ignores a phone browser's address bar.
	const MENU_MARGIN = 16;
	const MENU_MIN_HEIGHT = 160;
	let menuMaxHeight = $derived(
		open && root
			? Math.max(MENU_MIN_HEIGHT, screenHeight - root.getBoundingClientRect().bottom - MENU_MARGIN)
			: MENU_MIN_HEIGHT
	);

	// Choosing kinds is asking to see them, so it also turns the layer on.
	function choose(next: PlaceKindId[]) {
		kinds = allKinds.filter((id) => next.includes(id));
		visible = true;
	}

	function toggle(id: PlaceKindId) {
		choose(kinds.includes(id) ? kinds.filter((k) => k !== id) : [...kinds, id]);
	}
</script>

<svelte:window
	bind:innerHeight={screenHeight}
	onclick={(e) => {
		if (open && !root?.contains(e.target as Node)) open = false;
	}}
	onkeydown={(e) => {
		if (e.key === 'Escape') open = false;
	}}
/>

<div bind:this={root} class="relative pointer-events-auto">
	<div class="join shadow-md">
		<button
			type="button"
			class="join-item btn btn-sm gap-1 border-base-300 {visible
				? 'btn-primary'
				: 'bg-base-100/90'}"
			onclick={() => (visible = !visible)}
			aria-pressed={visible}
		>
			<StoreIcon class="w-4 h-4" />
			Places
		</button>
		<button
			type="button"
			class="join-item btn btn-sm px-1.5 border-base-300 {visible
				? 'btn-primary'
				: 'bg-base-100/90'}"
			onclick={() => (open = !open)}
			aria-expanded={open}
			aria-label="Choose kinds of place"
		>
			<ChevronDownIcon class="w-4 h-4" />
		</button>
	</div>

	{#if open}
		<div
			class="absolute top-full mt-1 left-0 lg:left-auto lg:right-0 z-[100] w-72 max-w-[calc(100vw-1.5rem)] overflow-y-auto overscroll-contain bg-base-100 rounded-xl border border-base-300 shadow-xl p-2"
			style:max-height="{menuMaxHeight}px"
			role="group"
			aria-label="Kinds of place"
		>
			{#each sections as section (section.title)}
				<p
					class="px-2 pt-2 pb-1 text-[11px] font-semibold uppercase tracking-wide text-base-content/50"
				>
					{section.title}
				</p>
				{#each section.kinds as kind (kind.id)}
					<label
						class="flex items-center gap-2.5 px-2 py-1.5 rounded-md cursor-pointer hover:bg-base-200/80"
					>
						<input
							type="checkbox"
							class="checkbox checkbox-sm checkbox-primary shrink-0"
							checked={kinds.includes(kind.id)}
							onchange={() => toggle(kind.id)}
							aria-label={kind.label}
						/>
						<span
							class="w-2.5 h-2.5 rounded-full shrink-0"
							style="background-color: {kind.color}"
							aria-hidden="true"
						></span>
						<span class="min-w-0">
							<span class="block text-sm leading-tight">{kind.label}</span>
							<span class="block text-xs leading-tight text-base-content/60">{kind.hint}</span>
						</span>
					</label>
				{/each}
			{/each}
			<div class="flex gap-2 border-t border-base-300/80 mt-2 pt-2">
				<button
					type="button"
					class="btn btn-ghost btn-xs"
					onclick={() => choose([...DEFAULT_PLACE_KINDS])}
				>
					Trip places only
				</button>
				<button type="button" class="btn btn-ghost btn-xs" onclick={() => choose(allKinds)}>
					Everything
				</button>
			</div>
		</div>
	{/if}
</div>
