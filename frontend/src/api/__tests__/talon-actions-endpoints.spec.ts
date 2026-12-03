/**
 * The Talon v2 action endpoints (M5-11a, and talon-analyst AP-5's cards): the lists' query (an
 * alert's cards by `scope=alert` and its id), each path's encoded id, and a denial's body: an
 * investigation's card with its reason, a chat proposal's with none.
 */
import { beforeEach, describe, expect, it, vi } from "vitest"

const get = vi.fn()
const post = vi.fn()

vi.mock("../http-client", () => ({
	HttpClient: { get: (...a: unknown[]) => get(...a), post: (...a: unknown[]) => post(...a) }
}))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userToken: null }) }))

const { default: talonActions } = await import("../endpoints/talonActions")

describe("talon action endpoints", () => {
	beforeEach(() => {
		get.mockReset().mockResolvedValue({ data: {} })
		post.mockReset().mockResolvedValue({ data: {} })
	})

	it("lists by scope, and an alert's cards by scope=alert and the alert's id", () => {
		const signal = new AbortController().signal
		talonActions.list("pending", signal)
		expect(get).toHaveBeenLastCalledWith("/talon/actions", { params: { scope: "pending" }, signal })
		talonActions.listForAlert(840, signal)
		expect(get).toHaveBeenLastCalledWith("/talon/actions", { params: { scope: "alert", alert_id: 840 }, signal })
	})

	it("a proposal's id is one encoded path segment", () => {
		talonActions.get("a/b?c")
		expect(get).toHaveBeenLastCalledWith("/talon/actions/a%2Fb%3Fc", { signal: undefined })
		talonActions.approve("a/b")
		expect(post).toHaveBeenLastCalledWith("/talon/actions/a%2Fb/approve")
		talonActions.withdraw("a/b")
		expect(post).toHaveBeenLastCalledWith("/talon/actions/a%2Fb/withdraw")
	})

	it("a card's denial carries its reason; a chat proposal's sends no body", () => {
		talonActions.deny("c1", "NOT_NEEDED")
		expect(post).toHaveBeenLastCalledWith("/talon/actions/c1/deny", { reason: "NOT_NEEDED" })
		talonActions.deny("t1")
		expect(post.mock.calls.at(-1)).toEqual(["/talon/actions/t1/deny"])
	})
})
