import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import {
	clearSessionCookie,
	getSessionCookieOptions,
	hasDuplicateSessionCookies,
	resolveLegacySessionCookieDomain,
	resolveSessionCookieDomain,
	setSessionFromResponse
} from './session-cookies.js';
import { mockRequestEvent } from '#lib/test-utils/request-event.js';

const originalCookieDomain = process.env.COOKIE_DOMAIN;

beforeEach(() => {
	delete process.env.COOKIE_DOMAIN;
});

afterEach(() => {
	if (originalCookieDomain === undefined) {
		delete process.env.COOKIE_DOMAIN;
	} else {
		process.env.COOKIE_DOMAIN = originalCookieDomain;
	}
});

describe('resolveSessionCookieDomain', () => {
	it('given no COOKIE_DOMAIN, keeps the session cookie host-only', () => {
		expect(resolveSessionCookieDomain('adventurelog.example.com')).toBeUndefined();
	});

	it('given an empty COOKIE_DOMAIN, keeps the session cookie host-only', () => {
		process.env.COOKIE_DOMAIN = '';
		expect(resolveSessionCookieDomain('adventurelog.example.com')).toBeUndefined();
	});

	it('given a non-empty COOKIE_DOMAIN, opts into that parent domain', () => {
		process.env.COOKIE_DOMAIN = 'example.com';
		expect(resolveSessionCookieDomain('adventurelog.example.com')).toBe('.example.com');
	});

	it('given a COOKIE_DOMAIN with a leading dot, does not double it', () => {
		process.env.COOKIE_DOMAIN = '.example.com';
		expect(resolveSessionCookieDomain('adventurelog.example.com')).toBe('.example.com');
	});
});

describe('resolveLegacySessionCookieDomain', () => {
	it('given a multi-label host, derives the parent domain older builds used', () => {
		expect(resolveLegacySessionCookieDomain('adventurelog.example.com')).toBe('.example.com');
	});

	it('given localhost or an IP address, has no legacy domain', () => {
		expect(resolveLegacySessionCookieDomain('localhost')).toBeUndefined();
		expect(resolveLegacySessionCookieDomain('127.0.0.1')).toBeUndefined();
	});
});

describe('getSessionCookieOptions', () => {
	it('given a public host and no COOKIE_DOMAIN, omits the domain', () => {
		const event = { url: new URL('https://adventurelog.example.com/') };
		expect(getSessionCookieOptions(event).domain).toBeUndefined();
	});

	it('given a non-empty COOKIE_DOMAIN, sets the domain', () => {
		process.env.COOKIE_DOMAIN = 'example.com';
		const event = { url: new URL('https://adventurelog.example.com/') };
		expect(getSessionCookieOptions(event).domain).toBe('.example.com');
	});
});

describe('setSessionFromResponse', () => {
	const loginResponse = () =>
		new Response('{}', {
			status: 200,
			headers: { 'set-cookie': 'sessionid=fresh; Path=/; HttpOnly' }
		});

	it('given a Django login, sets host-only sessionid and expires the legacy domain cookies', () => {
		const {
			event,
			set,
			delete: del
		} = mockRequestEvent({
			url: 'https://adventurelog.example.com/login'
		});

		const applied = setSessionFromResponse(event, loginResponse());

		expect(applied).toBe(true);
		expect(set).toHaveBeenCalledWith('sessionid', 'fresh', expect.any(Object));
		expect(set.mock.calls[0][2].domain).toBeUndefined();
		expect(del).toHaveBeenCalledWith('sessionid', { path: '/', domain: '.example.com' });
		expect(del).toHaveBeenCalledWith('csrftoken', { path: '/', domain: '.example.com' });
	});

	it('given COOKIE_DOMAIN opting into the legacy domain, does not expire that cookie', () => {
		process.env.COOKIE_DOMAIN = 'example.com';
		const {
			event,
			set,
			delete: del
		} = mockRequestEvent({
			url: 'https://adventurelog.example.com/login'
		});

		setSessionFromResponse(event, loginResponse());

		expect(set.mock.calls[0][2].domain).toBe('.example.com');
		expect(del).not.toHaveBeenCalled();
	});
});

describe('clearSessionCookie', () => {
	it('given logout, clears host-only sessionid and the legacy domain copies', () => {
		const { event, delete: del } = mockRequestEvent({
			url: 'https://adventurelog.example.com/'
		});

		clearSessionCookie(event);

		expect(del).toHaveBeenCalledWith(
			'sessionid',
			expect.objectContaining({ path: '/', domain: undefined })
		);
		expect(del).toHaveBeenCalledWith('sessionid', { path: '/', domain: '.example.com' });
		expect(del).toHaveBeenCalledWith('csrftoken', { path: '/', domain: '.example.com' });
	});
});

describe('hasDuplicateSessionCookies', () => {
	it('given a single sessionid, reports no duplicate', () => {
		expect(hasDuplicateSessionCookies('sessionid=abc; csrftoken=x')).toBe(false);
	});

	it('given two sessionid cookies, reports a duplicate', () => {
		expect(hasDuplicateSessionCookies('sessionid=legacy; sessionid=host')).toBe(true);
	});

	it('given two csrftoken cookies, reports a duplicate', () => {
		expect(hasDuplicateSessionCookies('csrftoken=a; csrftoken=b')).toBe(true);
	});

	it('given an unrelated repeated cookie, reports no session duplicate', () => {
		expect(hasDuplicateSessionCookies('locale=fr; locale=en')).toBe(false);
	});
});
