import type { PlaybookSettleOutcome } from "@/types/playbooks.d"
/**
 * The playbooks API wrapper's decision routes (D27-D29): every node-scoped path percent-encodes the node id (a
 * sub-playbook's inner id carries a slash, R10), withdraw POSTs to its own route, the approve query sends the
 * drift acknowledgement only together with a well-formed fingerprint, and the runs list takes an R13 scope.
 */
import { beforeEach, describe, expect, it, vi } from "vitest"
import playbooks, { approveParams, nodePath, runPath } from "@/api/endpoints/playbooks"

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() }))
vi.mock("@/api/http-client", () => ({ HttpClient: http }))

beforeEach(() => {
	for (const f of Object.values(http)) f.mockReset()
})

describe("node-scoped routes", () => {
	it("withdraw POSTs to the encoded node id's withdraw route", () => {
		playbooks.withdrawNode("r1", "sp/q")
		expect(http.post).toHaveBeenCalledWith("/playbooks/runs/r1/nodes/sp%2Fq/withdraw")
	})

	it("approve, deny and respond encode the node id too", () => {
		playbooks.approveNode("r1", "sp/q")
		expect(http.post.mock.calls[0][0]).toBe("/playbooks/runs/r1/nodes/sp%2Fq/approve")
		expect(http.post.mock.calls[0][2]).toEqual({ params: { self_approve: false } })
		playbooks.denyNode("r1", "sp/q")
		expect(http.post.mock.calls[1][0]).toBe("/playbooks/runs/r1/nodes/sp%2Fq/deny")
		playbooks.respondNode("r1", "sp/q", "Yes")
		expect(http.post.mock.calls[2]).toEqual(["/playbooks/runs/r1/nodes/sp%2Fq/respond", { option: "Yes" }])
	})
})

describe("approveParams", () => {
	it("always sends self_approve, and confirm_hostname only when typed", () => {
		expect(approveParams({})).toEqual({ self_approve: false })
		expect(approveParams({ selfApprove: true, confirmHostname: "  " })).toEqual({ self_approve: true })
		expect(approveParams({ confirmHostname: "dc01" })).toEqual({ self_approve: false, confirm_hostname: "dc01" })
	})

	it("sends the drift acknowledgement only as a pair with a 16-hex fingerprint", () => {
		expect(approveParams({ acknowledgeDrift: true })).toEqual({ self_approve: false })
		expect(approveParams({ acknowledgeDrift: true, driftFingerprint: "not-a-fingerprint" })).toEqual({ self_approve: false })
		expect(approveParams({ acknowledgeDrift: false, driftFingerprint: "0123456789abcdef" })).toEqual({ self_approve: false })
		expect(approveParams({ acknowledgeDrift: true, driftFingerprint: "0123456789abcdef" })).toEqual({
			self_approve: false,
			acknowledge_drift: true,
			drift_fingerprint: "0123456789abcdef"
		})
	})
})

describe("runHistory scope (R13)", () => {
	it("sends no scope by default, and the scope when asked", () => {
		playbooks.runHistory(30)
		expect(http.get).toHaveBeenCalledWith("/playbooks/runs", { params: { limit: 30 } })
		playbooks.runHistory(30, "decidable")
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/runs", { params: { limit: 30, scope: "decidable" } })
	})

	it("rB-18: sends the cursor as `before`, exactly as given, with the same scope", () => {
		playbooks.runHistory(30, "decidable", "abc_-1")
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/runs", { params: { limit: 30, scope: "decidable", before: "abc_-1" } })
		playbooks.runHistory(30, undefined, "xyz")
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/runs", { params: { limit: 30, before: "xyz" } })
	})
})

describe("node ids made only of dots", () => {
	it("are refused before any request: the URL parser would drop the segment and hit another route", () => {
		for (const id of [".", ".."]) {
			expect(() => playbooks.approveNode("r1", id)).toThrow()
			expect(() => playbooks.denyNode("r1", id)).toThrow()
			expect(() => playbooks.withdrawNode("r1", id)).toThrow()
			expect(() => playbooks.respondNode("r1", id, "Yes")).toThrow()
		}
		expect(http.post).not.toHaveBeenCalled()
		expect(nodePath("r1", "...")).toBe("/playbooks/runs/r1/nodes/...")
		expect(nodePath("r1", "sp/..")).toBe("/playbooks/runs/r1/nodes/sp%2F..")
	})
})

// --- D24: a nested sub-playbook's inner id is encoded whole
describe("nested inner ids (D24)", () => {
	it("respond encodes every slash of a nested inner id", () => {
		playbooks.respondNode("r1", "a/b/ask", "Skip")
		expect(http.post).toHaveBeenCalledWith("/playbooks/runs/r1/nodes/a%2Fb%2Fask/respond", { option: "Skip" })
	})
})

describe("cancel, resume and settle (D33/D34: R17, R18)", () => {
	it("cancel and resume POST to the run's own routes", () => {
		playbooks.cancelRun("r1")
		expect(http.post).toHaveBeenLastCalledWith("/playbooks/runs/r1/cancel")
		playbooks.resumeRun("r1")
		expect(http.post).toHaveBeenLastCalledWith("/playbooks/runs/r1/resume")
	})

	it("settle encodes an inner node id and sends only the outcome", () => {
		playbooks.settleNode("r1", "sp/w", "rerun")
		expect(http.post).toHaveBeenLastCalledWith("/playbooks/runs/r1/nodes/sp%2Fw/settle", { outcome: "rerun" })
		playbooks.settleNode("r1", "c1", "skip")
		expect(http.post).toHaveBeenLastCalledWith("/playbooks/runs/r1/nodes/c1/settle", { outcome: "skip" })
	})

	it("refuses a dot-only run or node id, and an outcome the backend doesn't take, before any request", () => {
		const bogus: string = "bogus"
		expect(() => playbooks.cancelRun("..")).toThrow()
		expect(() => playbooks.resumeRun(".")).toThrow()
		expect(() => playbooks.settleNode("r1", "..", "skip")).toThrow()
		expect(() => playbooks.settleNode("r1", "c1", bogus as PlaybookSettleOutcome)).toThrow()
		expect(http.post).not.toHaveBeenCalled()
	})

	it("runPath encodes the run id", () => {
		expect(runPath("a b")).toBe("/playbooks/runs/a%20b")
	})
})

describe("shuffle runners (SH4)", () => {
	it("gETs the customer's Shuffle environments with its code and the caller's config", () => {
		playbooks.shuffleEnvironments("acme", { timeout: 5 })
		expect(http.get).toHaveBeenCalledWith("/playbooks/shuffle/environments", { params: { customer_code: "acme" }, timeout: 5 })
	})
})

describe("listApprovals (D38 / R22)", () => {
	it("gETs the approvals queue with its scope, and passes a request config through", () => {
		playbooks.listApprovals("decidable")
		expect(http.get).toHaveBeenCalledWith("/playbooks/approvals", { params: { scope: "decidable" } })
		const signal = new AbortController().signal
		playbooks.listApprovals("mine", { signal })
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/approvals", { params: { scope: "mine" }, signal })
	})
})

describe("validateGraph (CF-D1)", () => {
	it("posts the graph with the launch context, so the server can run its Shuffle checks", () => {
		const graph = { nodes: [], edges: [] }
		playbooks.validateGraph(graph, { customer_code: "00001", alert_id: 7, entities: { ip: "10.0.0.5" } })
		expect(http.post).toHaveBeenCalledWith("/playbooks/validate", { customer_code: "00001", alert_id: 7, entities: { ip: "10.0.0.5" }, graph })
	})

	it("posts the graph alone when no context is given", () => {
		const graph = { nodes: [], edges: [] }
		playbooks.validateGraph(graph)
		expect(http.post).toHaveBeenCalledWith("/playbooks/validate", { graph })
	})
})

describe("shuffle library (SH8)", () => {
	it("gETs a page of the library with the customer, the query and the page; an empty query and the first page are left out", () => {
		playbooks.shuffleLibrary("acme", { q: "okta", page: 2 }, { timeout: 5 })
		expect(http.get).toHaveBeenCalledWith("/playbooks/shuffle/library", { params: { customer_code: "acme", q: "okta", page: 2 }, timeout: 5 })
		playbooks.shuffleLibrary("acme", { q: "", page: null })
		expect(http.get.mock.calls[1]).toEqual(["/playbooks/shuffle/library", { params: { customer_code: "acme", q: undefined, page: undefined } }])
	})

	it("pOSTs the activation to the encoded library id, with the customer as a query", () => {
		playbooks.shuffleLibraryActivate("lib/x?y#z", "acme", { timeout: 5 })
		expect(http.post).toHaveBeenCalledWith("/playbooks/shuffle/library/lib%2Fx%3Fy%23z/activate", {}, { params: { customer_code: "acme" }, timeout: 5 })
	})

	it("refuses an id the URL parser would remove", () => {
		expect(() => playbooks.shuffleLibraryActivate("..", "acme")).toThrow()
		expect(() => playbooks.shuffleLibraryActivate(".", "acme")).toThrow()
		expect(() => playbooks.shuffleLibraryActivate("", "acme")).toThrow()
		expect(http.post).not.toHaveBeenCalled()
	})
})

describe("shuffle library (SH9)", () => {
	it("sends a category and a label only when set; without them the params are as before", () => {
		playbooks.shuffleLibrary("acme", { q: "", page: null, category: "SIEM", label: "Isolate host" })
		expect(http.get.mock.calls[0]).toEqual([
			"/playbooks/shuffle/library",
			{ params: { customer_code: "acme", q: undefined, page: undefined, category: "SIEM", label: "Isolate host" } }
		])
		playbooks.shuffleLibrary("acme", { q: "x", page: 3, category: null, label: "" })
		expect(http.get.mock.calls[1][1].params).toEqual({ customer_code: "acme", q: "x", page: 3 })
		expect(Object.keys(http.get.mock.calls[1][1].params)).not.toContain("category")
		expect(Object.keys(http.get.mock.calls[1][1].params)).not.toContain("label")
	})

	it("gETs a preview at the encoded library id, with the customer as a query", () => {
		playbooks.shuffleLibraryPreview("lib/x", "acme", { timeout: 5 })
		expect(http.get).toHaveBeenCalledWith("/playbooks/shuffle/library/lib%2Fx", { params: { customer_code: "acme" }, timeout: 5 })
	})

	it("pOSTs a removal, sending force only when asked", () => {
		playbooks.shuffleLibraryDeactivate("lib/x", "acme", { force: true }, { timeout: 5 })
		expect(http.post).toHaveBeenCalledWith("/playbooks/shuffle/library/lib%2Fx/deactivate", {}, { params: { customer_code: "acme", force: true }, timeout: 5 })
		playbooks.shuffleLibraryDeactivate("lib-cs", "acme")
		expect(http.post.mock.calls[1]).toEqual(["/playbooks/shuffle/library/lib-cs/deactivate", {}, { params: { customer_code: "acme" } }])
	})

	it("the preview and the removal refuse an id the URL parser would remove", () => {
		for (const id of [".", "..", ""]) {
			expect(() => playbooks.shuffleLibraryPreview(id, "acme")).toThrow()
			expect(() => playbooks.shuffleLibraryDeactivate(id, "acme", { force: true })).toThrow()
		}
		expect(http.get).not.toHaveBeenCalled()
		expect(http.post).not.toHaveBeenCalled()
	})
})

describe("check in Shuffle (SB-3)", () => {
	it("pOSTs to the encoded node id's shuffle_outcome route, with no body", () => {
		playbooks.checkShuffleOutcome("r1", "sp/x")
		expect(http.post).toHaveBeenLastCalledWith("/playbooks/runs/r1/nodes/sp%2Fx/shuffle_outcome")
		playbooks.checkShuffleOutcome("r1", "s1")
		expect(http.post).toHaveBeenLastCalledWith("/playbooks/runs/r1/nodes/s1/shuffle_outcome")
	})

	it("refuses a dot-only run or node id before any request", () => {
		expect(() => playbooks.checkShuffleOutcome("r1", "..")).toThrow()
		expect(() => playbooks.checkShuffleOutcome(".", "s1")).toThrow()
		expect(http.post).not.toHaveBeenCalled()
	})
})

describe("the Shuffle datastore browse (SB-17D)", () => {
	it("lists the categories with the customer in the query string", () => {
		playbooks.shuffleDatastoreCategories("acme")
		expect(http.get).toHaveBeenCalledWith("/playbooks/shuffle/datastore/categories", { params: { customer_code: "acme" } })
		playbooks.shuffleDatastoreCategories("acme", { timeout: 5 })
		expect(http.get.mock.calls[1]).toEqual(["/playbooks/shuffle/datastore/categories", { params: { customer_code: "acme" }, timeout: 5 }])
	})

	it("lists a page of keys: the cursor and limit passed through as given, sent only when set", () => {
		playbooks.shuffleDatastoreKeys("acme", "copilot", { cursor: "tok_A=", limit: 10 })
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/shuffle/datastore/keys", {
			params: { customer_code: "acme", category: "copilot", cursor: "tok_A=", limit: 10 }
		})
		playbooks.shuffleDatastoreKeys("acme", "a b/c")
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/shuffle/datastore/keys", { params: { customer_code: "acme", category: "a b/c" } })
		playbooks.shuffleDatastoreKeys("acme", "copilot", { cursor: null, limit: null })
		const params = http.get.mock.calls[2][1].params
		expect(Object.keys(params)).toEqual(["customer_code", "category"])
	})
})

describe("the Shuffle notifications (SB-28D)", () => {
	it("reads them with the customer in the query string; the limit only when set; the config passed through", () => {
		playbooks.shuffleNotifications("acme")
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/shuffle/notifications", { params: { customer_code: "acme" } })
		playbooks.shuffleNotifications("acme", 50)
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/shuffle/notifications", { params: { customer_code: "acme", limit: 50 } })
		playbooks.shuffleNotifications("acme", null, { timeout: 5 })
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/shuffle/notifications", { params: { customer_code: "acme" }, timeout: 5 })
		expect(http.post).not.toHaveBeenCalled()
	})
})

describe("the Shuffle files (SB-26D)", () => {
	it("lists them with the customer, the namespace exactly as given and the limit only when set; GET only", () => {
		playbooks.listShuffleFiles("acme")
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/shuffle/files", { params: { customer_code: "acme" } })
		playbooks.listShuffleFiles("acme", { namespace: "Rapports-été", limit: 40 })
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/shuffle/files", { params: { customer_code: "acme", namespace: "Rapports-été", limit: 40 } })
		playbooks.listShuffleFiles("acme", { namespace: " spaced ", limit: null })
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/shuffle/files", { params: { customer_code: "acme", namespace: " spaced " } })
		playbooks.listShuffleFiles("acme", { namespace: null }, { timeout: 5 })
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/shuffle/files", { params: { customer_code: "acme" }, timeout: 5 })
		expect(http.post).not.toHaveBeenCalled()
		expect(http.put).not.toHaveBeenCalled()
		expect(http.delete).not.toHaveBeenCalled()
	})
})

describe("shuffleUsecases (SB-27D)", () => {
	it("gETs the use-case route with only the customer, and passes the config through", () => {
		const signal = new AbortController().signal
		playbooks.shuffleUsecases("acme")
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/shuffle/usecases", { params: { customer_code: "acme" } })
		playbooks.shuffleUsecases("acme", { signal, timeout: 7 })
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/shuffle/usecases", { params: { customer_code: "acme" }, signal, timeout: 7 })
		expect(http.post).not.toHaveBeenCalled()
		expect(http.put).not.toHaveBeenCalled()
		expect(http.delete).not.toHaveBeenCalled()
	})
})

describe("refresh from the source (RB-16)", () => {
	it("copilotActions sends refresh only when asked", () => {
		playbooks.copilotActions({ refresh: true })
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/copilot-actions", { params: { refresh: true } })
		playbooks.copilotActions()
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/copilot-actions", { params: undefined })
	})

	it("the three Shuffle lists send the customer only, and refresh: true only when asked", () => {
		const cases = [
			[playbooks.shuffleCatalogue, "/playbooks/shuffle/catalogue"],
			[playbooks.shuffleWorkflows, "/playbooks/shuffle/workflows"],
			[playbooks.shuffleEnvironments, "/playbooks/shuffle/environments"]
		] as const
		for (const [call, url] of cases) {
			call("acme")
			expect(http.get).toHaveBeenLastCalledWith(url, { params: { customer_code: "acme" } })
			call("acme", { timeout: 5 }, { refresh: false })
			expect(http.get).toHaveBeenLastCalledWith(url, { params: { customer_code: "acme" }, timeout: 5 })
			call("acme", undefined, { refresh: true })
			expect(http.get).toHaveBeenLastCalledWith(url, { params: { customer_code: "acme", refresh: true } })
		}
		expect(http.post).not.toHaveBeenCalled()
	})
})

// --- RB-10D: a Deny or Withdraw reason goes only when there is one
describe("decision reasons (RB-10D)", () => {
	it("deny and withdraw post {reason} only when it is non-empty, else no body at all", () => {
		playbooks.denyNode("r1", "q", "why")
		expect(http.post).toHaveBeenLastCalledWith("/playbooks/runs/r1/nodes/q/deny", { reason: "why" })
		playbooks.denyNode("r1", "q")
		expect(http.post.mock.calls.at(-1)).toEqual(["/playbooks/runs/r1/nodes/q/deny"])
		playbooks.denyNode("r1", "q", "")
		expect(http.post.mock.calls.at(-1)).toEqual(["/playbooks/runs/r1/nodes/q/deny"])
		playbooks.denyNode("r1", "q", null)
		expect(http.post.mock.calls.at(-1)).toEqual(["/playbooks/runs/r1/nodes/q/deny"])
		playbooks.withdrawNode("r1", "sp/q", "wrong host")
		expect(http.post).toHaveBeenLastCalledWith("/playbooks/runs/r1/nodes/sp%2Fq/withdraw", { reason: "wrong host" })
		playbooks.withdrawNode("r1", "sp/q")
		expect(http.post.mock.calls.at(-1)).toEqual(["/playbooks/runs/r1/nodes/sp%2Fq/withdraw"])
	})
})
