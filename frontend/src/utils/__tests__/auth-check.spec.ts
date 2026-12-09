/**
 * The router's auth guard and the login page's `redirect`: a signed-out user opening a page (a
 * notification's link) is sent to sign in with that page named, and a signed-in user who lands on the
 * login page goes to the page it names.
 */

import type { RouteLocationNormalized } from "vue-router"
import { createPinia, setActivePinia } from "pinia"
import { beforeEach, describe, expect, it } from "vitest"
import { useAuthStore } from "@/stores/auth"
import { AuthUserRole } from "@/types/auth"
import { authCheck } from "../auth"

function route(fullPath: string, meta: Record<string, unknown>): RouteLocationNormalized {
	const url = new URL(fullPath, window.location.origin)
	return {
		fullPath,
		path: url.pathname,
		hash: url.hash,
		query: Object.fromEntries(url.searchParams),
		meta,
		params: {},
		matched: [],
		name: undefined,
		redirectedFrom: undefined
	} as unknown as RouteLocationNormalized
}

function signIn() {
	useAuthStore().user = { access_token: "t", username: "u", email: "", role: AuthUserRole.Admin }
}

const APPROVALS = "/ai-analyst?tab=approvals"

beforeEach(() => {
	setActivePinia(createPinia())
	window.history.replaceState(null, "", "/")
})

describe("authCheck", () => {
	it("sends a signed-out user to sign in, naming the page they opened", () => {
		// The guard also calls `window.location.replace`, which jsdom can't follow (it prints a notice);
		// what's checked is the guard's answer, the login URL.
		window.history.replaceState(null, "", APPROVALS)
		const target = authCheck(route(APPROVALS, { auth: true }))
		const url = new URL(String(target), window.location.origin)
		expect(url.pathname).toBe("/login")
		expect(url.searchParams.get("redirect")).toBe(APPROVALS)
	})

	it("sends a signed-in user on the login page to the page it names", () => {
		signIn()
		expect(authCheck(route(`/login?redirect=${encodeURIComponent(APPROVALS)}`, { checkAuth: true }))).toBe(
			APPROVALS
		)
	})

	it("sends them home otherwise, as before", () => {
		signIn()
		expect(authCheck(route("/login", { checkAuth: true }))).toBe("/")
		expect(
			authCheck(route(`/login?redirect=${encodeURIComponent("https://evil.example/")}`, { checkAuth: true }))
		).toBe("/")
		expect(authCheck(route("/login", { checkAuth: true, authRedirect: "/overview" }))).toBe("/overview")
	})

	it("lets a signed-in user through to the page", () => {
		signIn()
		expect(authCheck(route(APPROVALS, { auth: true }))).toBeUndefined()
	})
})
