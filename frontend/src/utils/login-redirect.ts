/**
 * Returning to the page that sent a user to the login page, once they have signed in: a link from a
 * notification email (an alert, the AI Analyst page's Approvals tab, an ops finding) opened in a
 * browser that isn't signed in, or whose session has expired.
 *
 * The page travels as the login page's `redirect` query parameter. An SSO sign-in leaves for the
 * identity provider and comes back to `/sso-callback` without it, so the page is kept in this tab's
 * `sessionStorage` for that trip. Only a path on this origin is ever followed, so a crafted link
 * can't send someone who signs in to another site.
 *
 * No imports on purpose: the router's guard and the HTTP client both use it.
 */

/** The login page's query parameter naming the page to return to. */
export const LOGIN_REDIRECT_PARAM = "redirect"

/** Where an SSO sign-in keeps that page while the browser is at the identity provider. */
export const SSO_REDIRECT_KEY = "copilot.login-redirect"

/**
 * How long a kept page stays good. An SSO round trip takes seconds; one the user gave up on shouldn't
 * steer a sign-in in the same tab much later.
 */
export const SSO_REDIRECT_TTL_MS = 15 * 60 * 1000

const AUTH_PAGES = new Set(["/login", "/logout", "/sso-callback"])
const MAX_LENGTH = 2048

/**
 * `value` as a page of this app to return to, or null. Accepted: a path on this origin, with its query
 * and fragment. Refused: anything that resolves to another origin (`//host`, `/\host`, a full URL),
 * the home page (where a sign-in goes anyway), the auth pages (a loop), and a page whose query or
 * fragment carries a `token`, so an SSO token is never written back into the address bar or history.
 * A query value given twice (`?redirect=a&redirect=b`) counts by its first.
 */
export function safeRedirect(value: unknown): string | null {
	const raw = Array.isArray(value) ? value[0] : value
	if (typeof raw !== "string" || !raw.startsWith("/") || raw.startsWith("//") || raw.length > MAX_LENGTH) {
		return null
	}
	let url: URL
	try {
		url = new URL(raw, window.location.origin)
	} catch {
		return null
	}
	// The parser drops tabs and newlines and reads `\` as `/`, so this is checked after it.
	if (url.origin !== window.location.origin) return null
	const page = url.pathname.toLowerCase().replace(/\/+$/, "")
	if (page === "" || AUTH_PAGES.has(page)) return null
	if (url.searchParams.has("token") || new URLSearchParams(url.hash.slice(1)).has("token")) return null
	return `${url.pathname}${url.search}${url.hash}`
}

function redirectInUrl(): string | null {
	return safeRedirect(new URLSearchParams(window.location.search).getAll(LOGIN_REDIRECT_PARAM))
}

/**
 * The login page's URL for a user sent there from `target` (the route's `fullPath`). The current query
 * string is kept, as before, and `redirect` is added when `target` is a page to return to.
 */
export function loginUrl(target?: string | null): string {
	const params = new URLSearchParams(window.location.search)
	const page = safeRedirect(target)
	if (page) params.set(LOGIN_REDIRECT_PARAM, page)
	const query = params.toString()
	return query ? `/login?${query}` : "/login"
}

/**
 * Where a lost session goes: `/logout`, which signs out and opens the login page, naming the page the
 * user is on so that signing in again returns to it.
 */
export function logoutUrl(): string {
	const page = safeRedirect(`${window.location.pathname}${window.location.search}${window.location.hash}`)
	return page ? `/logout?${LOGIN_REDIRECT_PARAM}=${encodeURIComponent(page)}` : "/logout"
}

/** Before an SSO sign-in leaves for the identity provider: keep the login page's `redirect`. */
export function keepRedirectForSso(): void {
	const page = redirectInUrl()
	try {
		if (page) {
			sessionStorage.setItem(SSO_REDIRECT_KEY, JSON.stringify({ page, at: Date.now() }))
		} else {
			sessionStorage.removeItem(SSO_REDIRECT_KEY)
		}
	} catch {
		// No storage (blocked, or over quota): the SSO sign-in opens the home page, as before.
	}
}

function takeKeptForSso(): string | null {
	try {
		const raw = sessionStorage.getItem(SSO_REDIRECT_KEY)
		sessionStorage.removeItem(SSO_REDIRECT_KEY)
		if (!raw) return null
		const kept = JSON.parse(raw) as { page?: unknown; at?: unknown }
		const age = typeof kept.at === "number" ? Date.now() - kept.at : Number.NaN
		return age >= 0 && age <= SSO_REDIRECT_TTL_MS ? safeRedirect(kept.page) : null
	} catch {
		return null
	}
}

/**
 * Where to go once signed in: the login page's `redirect`, else the page an SSO sign-in kept, else the
 * home page. It clears the kept page, so it steers one sign-in at most.
 */
export function takeLoginRedirect(): string {
	const kept = takeKeptForSso()
	return redirectInUrl() ?? kept ?? "/"
}
