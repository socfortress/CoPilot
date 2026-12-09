/**
 * SH2: the customer's Shuffle as the catalogue's fifth source. Never part of loadAll; asked for on demand, for the
 * builder's customer only: the status first, then the catalogue and the workflows (only when available). No
 * customer asks nothing; another customer's answer never reaches the model; a superseded answer is dropped.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ref } from "vue"
import { NO_SHUFFLE_CUSTOMER } from "../catalog"
import { resetMemoryPrefs } from "../prefs"
import { REQUEST_TIMEOUT_MS, resetCatalog, SHUFFLE_TTL_MS, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueAnswer, nodeTypesWithShuffle, READ_KEY, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	shuffleStatus: vi.fn(),
	shuffleCatalogue: vi.fn(),
	shuffleWorkflows: vi.fn()
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", $onAction: () => () => {} }) }))

const CONFIG = { keepOnNavigation: true, timeout: REQUEST_TIMEOUT_MS }
const flush = () => new Promise(r => setTimeout(r, 0))

function deferred<T>() {
	let resolve: (v: T) => void = () => {}
	const promise = new Promise<T>(res => {
		resolve = res
	})
	return { promise, resolve }
}

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesWithShuffle() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueAnswer() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
})
afterEach(() => resetCatalog())

describe("useCatalog: Shuffle", () => {
	it("loadAll never asks Shuffle", async () => {
		const cat = useCatalog()
		cat.setShuffleCustomer(() => "acme")
		await cat.loadAll()
		expect(api.shuffleStatus).not.toHaveBeenCalled()
		expect(api.shuffleCatalogue).not.toHaveBeenCalled()
		const app = cat.model.value.apps.find(a => a.id === "shuffle")
		expect(app?.status).toBe("idle")
	})

	it("asks the status, then the catalogue and the workflows, for the customer", async () => {
		const cat = useCatalog()
		cat.setShuffleCustomer(() => "acme")
		await cat.loadAll()
		await cat.load("shuffle")
		expect(api.shuffleStatus).toHaveBeenCalledWith("acme", CONFIG)
		expect(api.shuffleCatalogue).toHaveBeenCalledWith("acme", CONFIG)
		expect(api.shuffleWorkflows).toHaveBeenCalledWith("acme", CONFIG)
		expect(cat.model.value.byKey.has(READ_KEY)).toBe(true)
		expect(cat.shuffleCustomer.value).toBe("acme")
		// once in, asking again sends nothing
		await cat.load("shuffle")
		expect(api.shuffleStatus).toHaveBeenCalledTimes(1)
	})

	it("reads a customer's Shuffle again once its answer is a minute old, keeping it listed meanwhile", async () => {
		const now = vi.spyOn(Date, "now")
		try {
			now.mockReturnValue(1_000_000)
			const cat = useCatalog()
			cat.setShuffleCustomer(() => "acme")
			await cat.loadAll()
			await cat.load("shuffle")
			now.mockReturnValue(1_000_000 + SHUFFLE_TTL_MS - 1)
			await cat.load("shuffle")
			expect(api.shuffleStatus).toHaveBeenCalledTimes(1)
			now.mockReturnValue(1_000_000 + SHUFFLE_TTL_MS)
			const again = cat.load("shuffle")
			// the older answer stays listed while it is read again
			expect(cat.model.value.byKey.has(READ_KEY)).toBe(true)
			await again
			expect(api.shuffleStatus).toHaveBeenCalledTimes(2)
		} finally {
			now.mockRestore()
		}
	})

	it("carries the builder's note on the Shuffle app", async () => {
		const cat = useCatalog()
		cat.setShuffleCustomer(
			() => "acme",
			() => "Listing acme's Shuffle from the customer filter"
		)
		await cat.loadAll()
		expect(cat.sources.value.shuffle?.note).toBe("Listing acme's Shuffle from the customer filter")
		expect(cat.model.value.apps.find(a => a.id === "shuffle")?.notes).toContain("Listing acme's Shuffle from the customer filter")
	})

	it("stops after the status when Shuffle isn't available, and says why", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer(false, "No Shuffle org is mapped") }))
		const cat = useCatalog()
		cat.setShuffleCustomer(() => "acme")
		await cat.loadAll()
		await cat.load("shuffle")
		expect(api.shuffleCatalogue).not.toHaveBeenCalled()
		expect(api.shuffleWorkflows).not.toHaveBeenCalled()
		expect(cat.model.value.apps.find(a => a.id === "shuffle")?.statusText).toBe("Not available: No Shuffle org is mapped")
	})

	it("asks nothing without a customer", async () => {
		const cat = useCatalog()
		await cat.loadAll()
		await cat.load("shuffle")
		expect(api.shuffleStatus).not.toHaveBeenCalled()
		expect(cat.model.value.apps.find(a => a.id === "shuffle")?.statusText).toBe(NO_SHUFFLE_CUSTOMER)
	})

	it("hides the old customer's answer when the customer changes, and asks for the new one", async () => {
		const customer = ref("acme")
		const cat = useCatalog()
		cat.setShuffleCustomer(() => customer.value)
		await cat.loadAll()
		await cat.load("shuffle")
		expect(cat.model.value.byKey.has(READ_KEY)).toBe(true)
		customer.value = "globex"
		expect(cat.model.value.byKey.has(READ_KEY)).toBe(false)
		expect(cat.model.value.apps.find(a => a.id === "shuffle")?.status).toBe("idle")
		await cat.load("shuffle")
		expect(api.shuffleStatus).toHaveBeenLastCalledWith("globex", CONFIG)
		expect(cat.model.value.byKey.has("shuffle:globex:app:app-thehive:get_case")).toBe(true)
	})

	it("drops a superseded answer", async () => {
		const customer = ref("acme")
		const slow = deferred<{ data: unknown }>()
		api.shuffleStatus.mockImplementationOnce(() => slow.promise)
		const cat = useCatalog()
		cat.setShuffleCustomer(() => customer.value)
		await cat.loadAll()
		const first = cat.load("shuffle")
		customer.value = "globex"
		await cat.load("shuffle")
		slow.resolve({ data: statusAnswer(false, "stale") })
		await first
		await flush()
		expect(cat.model.value.apps.find(a => a.id === "shuffle")?.status).toBe("ready")
		expect(cat.model.value.byKey.has("shuffle:globex:app:app-thehive:get_case")).toBe(true)
	})

	it("keeps the status when the catalogue fails, and says what failed", async () => {
		api.shuffleCatalogue.mockImplementation(async () => {
			throw Object.assign(new Error("refused"), { response: { data: { success: false, message: "Shuffle answered 502" } } })
		})
		const cat = useCatalog()
		cat.setShuffleCustomer(() => "acme")
		await cat.loadAll()
		await cat.load("shuffle")
		const app = cat.model.value.apps.find(a => a.id === "shuffle")
		expect(app?.status).toBe("degraded")
		expect(app?.statusText).toBe("Degraded: the apps couldn't be read: Shuffle answered 502")
		// the workflows still answered
		expect(app?.entries.some(e => e.meta.kind === "shuffle_workflow")).toBe(true)
	})

	it("a failed status reads as a failure with a Retry", async () => {
		api.shuffleStatus.mockImplementation(async () => {
			throw Object.assign(new Error("refused"), { response: { data: { success: false, message: "Not allowed for this customer" } } })
		})
		const cat = useCatalog()
		cat.setShuffleCustomer(() => "acme")
		await cat.loadAll()
		await cat.load("shuffle")
		const app = cat.model.value.apps.find(a => a.id === "shuffle")
		expect(app?.status).toBe("error")
		expect(app?.statusText).toBe("Couldn't load: Not allowed for this customer")
		expect(app?.retry).toBe("shuffle")
	})
})
