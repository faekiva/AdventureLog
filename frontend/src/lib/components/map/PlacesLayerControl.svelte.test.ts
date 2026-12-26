import { afterEach, describe, expect, it } from 'vitest';
import { page } from 'vitest/browser';
import { render } from 'vitest-browser-svelte';
import { DEFAULT_PLACE_KINDS } from '#lib/map/placeKinds.js';
import '../../../app.css';
import PlacesLayerControl from './PlacesLayerControl.svelte';

/** Where the map page puts the button on a phone: under the navbar and the search bar. */
const BUTTON_TOP = 176;

async function openMenu(width: number, height: number) {
	await page.viewport(width, height);
	const { container } = await render(PlacesLayerControl, {
		visible: true,
		kinds: [...DEFAULT_PLACE_KINDS]
	});
	container.style.cssText = `position: fixed; top: ${BUTTON_TOP}px; left: 12px`;
	await page.getByRole('button', { name: 'Choose kinds of place' }).click();
	return page.getByRole('group', { name: 'Kinds of place' }).element() as HTMLElement;
}

afterEach(() => page.viewport(414, 896));

describe('the kinds of place menu', () => {
	it('ends above the bottom of a phone screen, so its last button can be scrolled to', async () => {
		// Given a phone screen too short for the whole list, when the menu is opened
		const menu = await openMenu(411, 640);

		// Then the menu stays on the screen
		expect(menu.getBoundingClientRect().bottom).toBeLessThanOrEqual(640);

		// And scrolling it to the end shows the last button
		menu.scrollTop = menu.scrollHeight;
		const last = page.getByRole('button', { name: 'Everything' }).element();
		expect(last.getBoundingClientRect().bottom).toBeLessThanOrEqual(640);
	});

	it('shrinks with the screen while it is open', async () => {
		// Given an open menu, when the screen gets shorter (the address bar slides in)
		const menu = await openMenu(411, 752);
		await page.viewport(411, 600);

		// Then the menu still ends on the screen
		await expect.poll(() => menu.getBoundingClientRect().bottom).toBeLessThanOrEqual(600);
	});

	it('shows the whole list without scrolling when there is room', async () => {
		const menu = await openMenu(1280, 1100);

		expect(menu.scrollHeight).toBeLessThanOrEqual(menu.clientHeight);
	});
});
