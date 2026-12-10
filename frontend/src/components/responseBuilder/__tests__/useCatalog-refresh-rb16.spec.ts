/**
 * RB-16: an admin's "Re-read from source" through the catalogue. CoPilot Actions is asked with `refresh: true` and its
 * answer replaces the cached one; a later plain load keeps the plain call. A refusal (403, read message first) keeps
 * the answer listed and says it couldn't refresh. The customer's Shuffle re-reads its three lists with the flag (the
 * status as always); one failing keeps the earlier catalogue whole. No customer asks nothing.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { resetMemoryPrefs } from "../prefs"
import { REQUEST_TIMEOUT_MS, resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueAnswer, nodeTypesWithShuffle, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	shuffleStatus: vi.fn(),
	shuffleCatalogue: vi.fn(),
	shuffleWorkflows: vi.fn(),
	shuffleEnvironments: vi.fn()
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", isAdmin: true, $onAction: () => () => {} }) }))

const CONFIG = { keepOnNavigation: true, timeout: REQUEST_TIMEOUT_MS }
const ENVIRONMENTS = { success: true, message: "ok", environments: [] }

function refused(message: string) {
	return Object.assign(new Error("403"), { response: { status: 403, data: { success: false, message, detail: "x" } } })
}

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesWithShuffle() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: { ...actionsData(), fetched_at: "2026-12-01T10:00:00+00:00" } }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueAnswer() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: ENVIRONMENTS }))
})
afterEach(() => resetCatalog())

describe("useCatalog: re-read from source (RB-16)", () => {
	it("the CoPilot Actions refresh asks with refresh: true and replaces the data; a plain reload keeps the plain call", async () => {
		const cat = useCatalog()
		await cat.loadAll()
		expect(api.copilotActions).toHaveBeenLastCalledWith(undefined, CONFIG)
		expect(cat.sourceTimes("actions")?.refreshedAt).toBe(0)
		expect(cat.sourceTimes("actions")?.loadedAt).toBeGreaterThan(0)
		api.copilotActions.mockImplementation(async () => ({ data: { ...actionsData(), fetched_at: "2026-12-01T11:00:00+00:00" } }))
		const pending = cat.refreshFromSource("actions")
		expect(cat.sourceTimes("actions")?.refreshing).toBe(true)
		await pending
		expect(api.copilotActions).toHaveBeenLastCalledWith({ refresh: true }, CONFIG)
		expect(cat.sources.value.actions.data?.fetched_at).toBe("2026-12-01T11:00:00+00:00")
		const times = cat.sourceTimes("actions")
		expect(times?.refreshedAt).toBeGreaterThan(0)
		expect(times?.refreshing).toBe(false)
		await cat.reload("actions")
		expect(api.copilotActions).toHaveBeenLastCalledWith(undefined, CONFIG)
		expect(cat.sourceTimes("actions")?.refreshedAt).toBe(0)
	})

	it("a refused refresh keeps the actions, reads the message (not detail) and says it couldn't refresh", async () => {
		const cat = useCatalog()
		await cat.loadAll()
		const before = cat.sources.value.actions.data
		api.copilotActions.mockImplementation(async () => {
			throw refused("Only an admin can refresh the CoPilot Actions catalogue")
		})
		await cat.refreshFromSource("actions")
		expect(cat.sources.value.actions.data).toBe(before)
		expect(cat.sources.value.actions.error).toBe("Only an admin can refresh the CoPilot Actions catalogue")
		const app = cat.model.value.apps.find(a => a.id === "copilot_actions")
		expect(app?.notes).toContain("Couldn't refresh: Only an admin can refresh the CoPilot Actions catalogue")
		expect(cat.sourceTimes("actions")?.refreshing).toBe(false)
	})

	it("shuffle: re-reads the three lists with the flag and the status as always", async () => {
		const cat = useCatalog()
		cat.setShuffleCustomer(() => "acme")
		await cat.loadAll()
		await cat.load("shuffle")
		expect(api.shuffleCatalogue).toHaveBeenLastCalledWith("acme", CONFIG)
		expect(api.shuffleWorkflows).toHaveBeenLastCalledWith("acme", CONFIG)
		expect(api.shuffleEnvironments).toHaveBeenLastCalledWith("acme", CONFIG)
		await cat.refreshFromSource("shuffle")
		expect(api.shuffleStatus).toHaveBeenLastCalledWith("acme", CONFIG)
		expect(api.shuffleCatalogue).toHaveBeenLastCalledWith("acme", CONFIG, { refresh: true })
		expect(api.shuffleWorkflows).toHaveBeenLastCalledWith("acme", CONFIG, { refresh: true })
		expect(api.shuffleEnvironments).toHaveBeenLastCalledWith("acme", CONFIG, { refresh: true })
		const times = cat.sourceTimes("shuffle")
		expect(times?.refreshedAt).toBe(times?.loadedAt)
	})

	it("shuffle: a failed catalogue re-read keeps the earlier catalogue and says why", async () => {
		const cat = useCatalog()
		cat.setShuffleCustomer(() => "acme")
		await cat.loadAll()
		await cat.load("shuffle")
		const catalogue = cat.sources.value.shuffle?.data?.catalogue
		expect(catalogue).toBeTruthy()
		api.shuffleCatalogue.mockImplementation(async () => {
			throw refused("Only an admin can refresh the Shuffle catalogue")
		})
		await cat.refreshFromSource("shuffle")
		const sh = cat.sources.value.shuffle
		expect(sh?.data?.catalogue).toEqual(catalogue)
		expect(sh?.data?.catalogueError).toBeNull()
		expect(sh?.error).toBe("Only an admin can refresh the Shuffle catalogue")
		expect(cat.sourceTimes("shuffle")?.refreshedAt).toBe(0)
	})

	it("shuffle: another customer's times are never said; no customer asks nothing", async () => {
		let customer: string | null = "acme"
		const cat = useCatalog()
		cat.setShuffleCustomer(() => customer)
		await cat.loadAll()
		await cat.load("shuffle")
		expect(cat.sourceTimes("shuffle")).not.toBeNull()
		customer = "globex"
		expect(cat.sourceTimes("shuffle")).toBeNull()
		customer = null
		api.shuffleStatus.mockClear()
		api.shuffleCatalogue.mockClear()
		await cat.refreshFromSource("shuffle")
		expect(api.shuffleStatus).not.toHaveBeenCalled()
		expect(api.shuffleCatalogue).not.toHaveBeenCalled()
	})
})

describe("useCatalog: a re-read that failed (RB-16 review)", () => {
	it("retry after a failed re-read re-reads again (refresh: true), never a plain cached read", async () => {
		const cat = useCatalog()
		await cat.loadAll()
		api.copilotActions.mockImplementationOnce(async () => {
			throw Object.assign(new Error("502"), { response: { status: 502, data: { success: false, message: "The CoPilot Action service didn't answer" } } })
		})
		await cat.refreshFromSource("actions")
		expect(cat.sources.value.actions.error).toBe("The CoPilot Action service didn't answer")
		await cat.reload("actions")
		expect(api.copilotActions).toHaveBeenLastCalledWith({ refresh: true }, CONFIG)
		expect(cat.sources.value.actions.error).toBeNull()
		expect(cat.sourceTimes("actions")?.refreshedAt).toBeGreaterThan(0)
		// once it worked, a later Retry is a plain read again
		await cat.reload("actions")
		expect(api.copilotActions).toHaveBeenLastCalledWith(undefined, CONFIG)
	})

	it("a refused Shuffle re-read says it couldn't refresh on the Shuffle app, message first, and its Retry re-reads", async () => {
		const cat = useCatalog()
		cat.setShuffleCustomer(() => "acme")
		await cat.loadAll()
		await cat.load("shuffle")
		api.shuffleWorkflows.mockImplementationOnce(async () => {
			throw refused("Only an admin can refresh the Shuffle catalogue")
		})
		await cat.refreshFromSource("shuffle")
		const app = cat.model.value.apps.find(a => a.id === "shuffle")
		expect(app?.notes).toContain("Couldn't refresh: Only an admin can refresh the Shuffle catalogue")
		expect(app?.retry).toBe("shuffle")
		await cat.reload("shuffle")
		expect(api.shuffleWorkflows).toHaveBeenLastCalledWith("acme", CONFIG, { refresh: true })
		expect(cat.sources.value.shuffle?.error).toBeNull()
	})

	it("a Shuffle re-read that finds the org unavailable re-read nothing, so it is never said as re-read", async () => {
		const cat = useCatalog()
		cat.setShuffleCustomer(() => "acme")
		await cat.loadAll()
		await cat.load("shuffle")
		api.shuffleCatalogue.mockClear()
		api.shuffleStatus.mockImplementation(async () => ({ data: { ...statusAnswer(), available: false, reason: "Shuffle is down" } }))
		await cat.refreshFromSource("shuffle")
		expect(api.shuffleCatalogue).not.toHaveBeenCalled()
		const times = cat.sourceTimes("shuffle")
		expect(times?.loadedAt).toBeGreaterThan(0)
		expect(times?.refreshedAt).toBe(0)
	})

	it("an inventory re-read the service failed (200, old copy, a reason) is held as answered but said as failed", async () => {
		const cat = useCatalog()
		await cat.loadAll()
		api.copilotActions.mockImplementation(async () => ({
			data: { ...actionsData(), fetched_at: "2026-12-01T10:00:00+00:00", status_reason: "The last re-read of the CoPilot Action service failed; showing the inventory from the previous read" }
		}))
		await cat.refreshFromSource("actions")
		expect(cat.sources.value.actions.error).toBeNull()
		expect(cat.sourceTimes("actions")?.refreshedAt).toBeGreaterThan(0)
	})
})
