import type { Cookies, RequestEvent } from '@sveltejs/kit';
// @ts-ignore — psl has no bundled types in this project
import psl from 'psl';

export type SessionCookieOptions = {
	path: '/';
	httpOnly: true;
	sameSite: 'lax';
	secure: boolean;
	domain?: string;
	expires?: Date;
};

/**
 * Cookie domain for session cookies: host-only by default, matching Django's
 * `COOKIE_DOMAIN=""`. A non-empty `COOKIE_DOMAIN` opts into that parent domain.
 */
export function resolveSessionCookieDomain(_hostname: string): string | undefined {
	const configured = process.env['COOKIE_DOMAIN']?.trim().replace(/^\.+/, '');
	return configured ? `.${configured}` : undefined;
}

/** Parent domain older builds derived from the hostname; used only to expire that cookie. */
export function resolveLegacySessionCookieDomain(hostname: string): string | undefined {
	const isIPAddress = /^\d{1,3}(\.\d{1,3}){3}$/.test(hostname);
	const isLocalhost = hostname === 'localhost';
	const isSingleLabel = hostname.split('.').length === 1;

	if (isIPAddress || isLocalhost || isSingleLabel) {
		return undefined;
	}

	const parsed = psl.parse(hostname);
	if (parsed && 'domain' in parsed && parsed.domain) {
		return `.${parsed.domain}`;
	}

	return undefined;
}

/**
 * Expire cookies on the legacy parent domain when it differs from the configured domain:
 * a parent-domain cookie beside our host-only one makes Django read the wrong sessionid.
 */
export function clearLegacySessionCookies(event: Pick<RequestEvent, 'cookies' | 'url'>): void {
	const legacyDomain = resolveLegacySessionCookieDomain(event.url.hostname);
	if (!legacyDomain || legacyDomain === resolveSessionCookieDomain(event.url.hostname)) {
		return;
	}

	for (const name of ['sessionid', 'csrftoken']) {
		event.cookies.delete(name, { path: '/', domain: legacyDomain });
	}
}

/** True when the Cookie header repeats sessionid or csrftoken (legacy domain cookie present). */
export function hasDuplicateSessionCookies(cookieHeader: string): boolean {
	const seen = new Set<string>();
	for (const part of cookieHeader.split(';')) {
		const name = part.split('=', 1)[0]?.trim();
		if (!name) continue;
		if (seen.has(name) && (name === 'sessionid' || name === 'csrftoken')) {
			return true;
		}
		seen.add(name);
	}
	return false;
}

export function getSessionCookieOptions(event: Pick<RequestEvent, 'url'>): SessionCookieOptions {
	return {
		path: '/',
		httpOnly: true,
		sameSite: 'lax',
		secure: event.url.protocol === 'https:',
		domain: resolveSessionCookieDomain(event.url.hostname)
	};
}

function getSetCookieHeaders(response: Response): string[] {
	if ('getSetCookie' in response.headers && typeof response.headers.getSetCookie === 'function') {
		return response.headers.getSetCookie();
	}

	const raw = response.headers.get('Set-Cookie');
	if (!raw) {
		return [];
	}

	return raw.split(/,\s*(?=\w+=)/);
}

/** Extract sessionid value from Set-Cookie headers on a Django response. */
export function extractSessionIdFromResponse(response: Response): string | null {
	const setCookieHeaders = getSetCookieHeaders(response);
	const sessionCookie = setCookieHeaders.find((cookie) => cookie.startsWith('sessionid='));
	if (!sessionCookie) {
		return null;
	}

	const sessionIdMatch = sessionCookie.match(/sessionid=([^;]+)/);
	return sessionIdMatch ? sessionIdMatch[1] : null;
}

/** Apply sessionid from a Django Set-Cookie response onto the SvelteKit cookie jar. */
export function setSessionFromResponse(
	event: Pick<RequestEvent, 'cookies' | 'url'>,
	response: Response
): boolean {
	const setCookieHeaders = getSetCookieHeaders(response);
	const sessionCookie = setCookieHeaders.find((cookie) => cookie.startsWith('sessionid='));
	if (!sessionCookie) {
		return false;
	}

	const sessionIdMatch = sessionCookie.match(/sessionid=([^;]+)/);
	if (!sessionIdMatch) {
		return false;
	}

	const expiresMatch = sessionCookie.match(/expires=([^;]+)/i);
	const baseOptions = getSessionCookieOptions(event);

	event.cookies.set('sessionid', sessionIdMatch[1], {
		...baseOptions,
		...(expiresMatch ? { expires: new Date(expiresMatch[1]) } : {})
	});
	clearLegacySessionCookies(event);

	return true;
}

/** Remove sessionid using the same domain/path options as set, and the legacy domain copy. */
export function clearSessionCookie(event: Pick<RequestEvent, 'cookies' | 'url'>): void {
	const options = getSessionCookieOptions(event);
	event.cookies.delete('sessionid', options);
	clearLegacySessionCookies(event);
}

/** Build Cookie header value for csrftoken + optional sessionid. */
export function buildAuthCookieHeader(csrfToken: string, sessionId?: string | null): string {
	const parts = [`csrftoken=${csrfToken}`];
	if (sessionId) {
		parts.push(`sessionid=${sessionId}`);
	}
	return parts.join('; ');
}
