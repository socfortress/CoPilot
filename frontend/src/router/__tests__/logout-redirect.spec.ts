/**
 * `/logout` opens the login page. A lost session (the HTTP client's 401 handling) goes there naming
 * the page the user was on, and only that parameter is carried over, so signing in again returns to it.
 */

import type { RouteLocation, RouteLocationRaw } from "vue-router"
import { describe, expect, it, vi } from "vitest"
import { authRoutes } from "../routes/auth"

vi.mock("@/views/Auth.vue", () => ({ default: {} }))

const logout = authRoutes.find(r => r.name === "Logout")
const redirect = logout?.redirect as (to: RouteLocation) => RouteLocationRaw

describe("the Logout route", () => {
	it("carries the page to return to over to the login page", () => {
		const to = { query: { redirect: "/ai-analyst?tab=approvals", other: "x" } } as unknown as RouteLocation
		expect(redirect(to)).toEqual({ path: "/login", query: { redirect: "/ai-analyst?tab=approvals" } })
	})

	it("opens the plain login page otherwise", () => {
		expect(redirect({ query: {} } as unknown as RouteLocation)).toEqual({ path: "/login", query: {} })
	})
})
