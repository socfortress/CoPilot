/**
 * Signing in returns to the page that sent the user to the login page: a notification's link (an
 * alert, the AI Analyst page's Approvals tab) opened while signed out, or after the session expired.
 * Only a path on this origin is ever followed.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import {
	keepRedirectForSso,
	LOGIN_REDIRECT_PARAM,
	loginUrl,
	logoutUrl,
	safeRedirect,
	SSO_REDIRECT_KEY,
	SSO_REDIRECT_TTL_MS,
	takeLoginRedirect
} from "../login-redirect"

/** Puts the browser on `url` (a path on this origin) without a navigation. */
function at(url: string) {
	window.history.replaceState(null, "", url)
}

const APPROVALS = "/ai-analyst?tab=approvals"
const LOGIN_FROM_APPROVALS = `/login?${LOGIN_REDIRECT_PARAM}=${encodeURIComponent(APPROVALS)}`

beforeEach(() => {
	sessionStorage.clear()
	at("/")
})

afterEach(() => {
	vi.useRealTimers()
})

describe("safeRedirect", () => {
	it("accepts a page of this app, with its query and fragment", () => {
		expect(safeRedirect(APPROVALS)).toBe(APPROVALS)
		expect(safeRedirect("/incident-management/alerts/917")).toBe("/incident-management/alerts/917")
		expect(safeRedirect("/ai-analyst?tab=ops&finding=1207#top")).toBe("/ai-analyst?tab=ops&finding=1207#top")
	})

	it("takes the first of a repeated query value", () => {
		expect(safeRedirect([APPROVALS, "/settings"])).toBe(APPROVALS)
		expect(safeRedirect([])).toBeNull()
	})

	it.each([
		["another site", "https://evil.example/login"],
		["a protocol-relative URL", "//evil.example/x"],
		["a backslash the parser reads as a slash", "/\\evil.example/x"],
		["a tab the parser drops", "/\t/evil.example/x"],
		["a script URL", "javascript:alert(1)"],
		["a relative path", "ai-analyst"],
		["the home page", "/"],
		["the login page", "/login?redirect=%2Fsettings"],
		["the login page, any case or trailing slash", "/Login/"],
		["the logout page", "/logout"],
		["the SSO callback", "/sso-callback"],
		["a token in the query", "/somewhere?token=abc"],
		["a token in the fragment", "/somewhere#token=abc&requires_2fa=false"],
		["something too long", `/${"a".repeat(2048)}`],
		["an empty string", ""]
	])("refuses %s", (_what, value) => {
		expect(safeRedirect(value)).toBeNull()
	})

	it("refuses anything but a string", () => {
		for (const value of [undefined, null, 42, { path: APPROVALS }]) {
			expect(safeRedirect(value)).toBeNull()
		}
	})
})

describe("loginUrl", () => {
	it("names the page to return to and keeps the current query, as before", () => {
		at(APPROVALS)
		const url = new URL(loginUrl(APPROVALS), window.location.origin)
		expect(url.pathname).toBe("/login")
		expect(url.searchParams.get(LOGIN_REDIRECT_PARAM)).toBe(APPROVALS)
		expect(url.searchParams.get("tab")).toBe("approvals")
	})

	it("names nothing for a page it won't return to", () => {
		expect(loginUrl("https://evil.example/")).toBe("/login")
		expect(loginUrl("/")).toBe("/login")
		expect(loginUrl(undefined)).toBe("/login")
	})
})

describe("logoutUrl", () => {
	it("names the page the session was lost on", () => {
		at("/incident-management/alerts/917?x=1#notes")
		expect(logoutUrl()).toBe(
			`/logout?${LOGIN_REDIRECT_PARAM}=${encodeURIComponent("/incident-management/alerts/917?x=1#notes")}`
		)
	})

	it("is plain on the home page", () => {
		at("/")
		expect(logoutUrl()).toBe("/logout")
	})
})

describe("takeLoginRedirect", () => {
	it("returns to the login page's redirect", () => {
		at(LOGIN_FROM_APPROVALS)
		expect(takeLoginRedirect()).toBe(APPROVALS)
	})

	it("goes home without one, or with one it won't follow", () => {
		at("/login")
		expect(takeLoginRedirect()).toBe("/")
		at(`/login?${LOGIN_REDIRECT_PARAM}=${encodeURIComponent("https://evil.example/")}`)
		expect(takeLoginRedirect()).toBe("/")
		at(`/login?${LOGIN_REDIRECT_PARAM}=${encodeURIComponent("//evil.example")}`)
		expect(takeLoginRedirect()).toBe("/")
	})

	it("returns to the page an SSO sign-in kept, once", () => {
		at(LOGIN_FROM_APPROVALS)
		keepRedirectForSso()
		// Back from the identity provider: the callback's URL has no redirect.
		at("/sso-callback")
		expect(takeLoginRedirect()).toBe(APPROVALS)
		expect(sessionStorage.getItem(SSO_REDIRECT_KEY)).toBeNull()
		expect(takeLoginRedirect()).toBe("/")
	})

	it("forgets what SSO kept when the login page had no redirect", () => {
		at(LOGIN_FROM_APPROVALS)
		keepRedirectForSso()
		at("/login")
		keepRedirectForSso()
		at("/sso-callback")
		expect(takeLoginRedirect()).toBe("/")
	})

	it("ignores a kept page that is too old, or not one it would follow", () => {
		vi.useFakeTimers()
		at(LOGIN_FROM_APPROVALS)
		keepRedirectForSso()
		vi.advanceTimersByTime(SSO_REDIRECT_TTL_MS + 1)
		at("/sso-callback")
		expect(takeLoginRedirect()).toBe("/")

		sessionStorage.setItem(SSO_REDIRECT_KEY, JSON.stringify({ page: "https://evil.example/", at: Date.now() }))
		expect(takeLoginRedirect()).toBe("/")
		sessionStorage.setItem(SSO_REDIRECT_KEY, "not json")
		expect(takeLoginRedirect()).toBe("/")
		expect(sessionStorage.getItem(SSO_REDIRECT_KEY)).toBeNull()
	})

	it("prefers the login page's redirect, and still clears what SSO kept", () => {
		at(`/login?${LOGIN_REDIRECT_PARAM}=${encodeURIComponent("/settings")}`)
		keepRedirectForSso()
		at(LOGIN_FROM_APPROVALS)
		expect(takeLoginRedirect()).toBe(APPROVALS)
		expect(sessionStorage.getItem(SSO_REDIRECT_KEY)).toBeNull()
	})

	it("goes home when the browser refuses storage", () => {
		const getItem = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
			throw new Error("blocked")
		})
		at("/sso-callback")
		expect(takeLoginRedirect()).toBe("/")
		getItem.mockRestore()
	})
})
