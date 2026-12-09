/**
 * SBD-7: the library listing (GET /library) carries the builder's customer when there is no alert, so the templates'
 * Shuffle readiness is that customer's; with an alert it stays the alert's (the server resolves its customer). A new
 * customer reads the library again once it was listed; the same customer, an alert or no listing yet asks nothing;
 * a code longer than the route takes is left out rather than turning the listing into a 422.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { effectScope, ref } from "vue"
import playbooks from "@/api/endpoints/playbooks"
import { resetMemoryPrefs } from "../prefs"
import { LIBRARY_CUSTOMER_MAX, libraryFor, REQUEST_TIMEOUT_MS, resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData, nodeTypesData } from "./fixtures/catalogSources"

type Listener = (ctx: { name: string; after: (fn: () => void) => void }) => void

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn()
}))
const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() }))
const auth = vi.hoisted(() => ({ userName: "ana", listeners: [] as Listener[] }))

vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/api/http-client", () => ({ HttpClient: http }))
vi.mock("@/stores/auth", () => ({
	useAuthStore: () => ({
		get userName() {
			return auth.userName
		},
		$onAction: (cb: Listener) => {
			auth.listeners.push(cb)
			return () => {}
		}
	})
}))

const CONFIG = { keepOnNavigation: true, timeout: REQUEST_TIMEOUT_MS }
const flush = () => new Promise(r => setTimeout(r, 0))

// The builder calls useCatalog inside its component's scope; each test's catalogue lives in one, stopped after it.
const scopes: ReturnType<typeof effectScope>[] = []
function scopedCatalog(opts: Parameters<typeof useCatalog>[0]) {
	const scope = effectScope()
	scopes.push(scope)
	const cat = scope.run(() => useCatalog(opts))
	if (!cat) throw new Error("no catalogue")
	return cat
}

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	auth.userName = "ana"
	for (const f of [...Object.values(api), ...Object.values(http)]) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesData() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
})

afterEach(() => {
	for (const scope of scopes.splice(0)) scope.stop()
	resetCatalog()
})

describe("libraryFor (SBD-7)", () => {
	it("is the alert when there is one, else the customer (up to the route's limit), else nothing", () => {
		expect(libraryFor(7, "00001")).toBe(7)
		expect(libraryFor(null, "00001")).toBe("00001")
		expect(libraryFor(null, "x".repeat(LIBRARY_CUSTOMER_MAX))).toBe("x".repeat(LIBRARY_CUSTOMER_MAX))
		expect(libraryFor(null, "x".repeat(LIBRARY_CUSTOMER_MAX + 1))).toBeNull()
		expect(libraryFor(null, "")).toBeNull()
		expect(libraryFor(null, null)).toBeNull()
	})
})

describe("the library listing's customer (SBD-7)", () => {
	it("sends the builder's customer when there is no alert", async () => {
		const cat = scopedCatalog({ alertId: () => null })
		cat.setShuffleCustomer(() => "00001")
		await cat.load("library")
		expect(api.library).toHaveBeenCalledTimes(1)
		expect(api.library).toHaveBeenCalledWith(null, CONFIG, "00001")
	})

	it("sends the alert alone when there is one, whatever the customer", async () => {
		const cat = scopedCatalog({ alertId: () => 7 })
		cat.setShuffleCustomer(() => "00001")
		await cat.load("library")
		expect(api.library).toHaveBeenCalledWith(7, CONFIG)
	})

	it("keeps the plain listing without a customer, and leaves out a code over the limit", async () => {
		const cat = scopedCatalog({ alertId: () => null })
		await cat.load("library")
		expect(api.library).toHaveBeenLastCalledWith(null, CONFIG)
		cat.setShuffleCustomer(() => "x".repeat(LIBRARY_CUSTOMER_MAX + 1))
		await flush()
		await cat.load("library")
		expect(api.library).toHaveBeenCalledTimes(1)
		expect(api.library.mock.calls.every(c => c.length === 2)).toBe(true)
	})

	it("reads the library again for a new customer, never for the same one", async () => {
		const customer = ref<string | null>("00001")
		const cat = scopedCatalog({ alertId: () => null })
		cat.setShuffleCustomer(() => customer.value)
		await cat.load("library")
		expect(api.library).toHaveBeenCalledTimes(1)
		customer.value = "00002"
		await flush()
		await flush()
		expect(api.library).toHaveBeenCalledTimes(2)
		expect(api.library).toHaveBeenLastCalledWith(null, CONFIG, "00002")
		// the same customer set again asks nothing
		cat.setShuffleCustomer(() => customer.value)
		await flush()
		expect(api.library).toHaveBeenCalledTimes(2)
		await cat.load("library")
		expect(api.library).toHaveBeenCalledTimes(2)
	})

	it("asks nothing on a customer change before the first listing, or while an alert is set", async () => {
		const customer = ref<string | null>("00001")
		let alert: number | null = null
		const cat = scopedCatalog({ alertId: () => alert })
		cat.setShuffleCustomer(() => customer.value)
		customer.value = "00002"
		await flush()
		expect(api.library).not.toHaveBeenCalled()
		alert = 7
		await cat.load("library")
		expect(api.library).toHaveBeenCalledTimes(1)
		expect(api.library).toHaveBeenLastCalledWith(7, CONFIG)
		customer.value = "00003"
		await flush()
		expect(api.library).toHaveBeenCalledTimes(1)
	})
})

describe("the library reload outside a scope (SBD-7)", () => {
	it("is never set up, so a catalogue outside a builder never outlives it", async () => {
		const customer = ref<string | null>("00001")
		const cat = useCatalog({ alertId: () => null })
		cat.setShuffleCustomer(() => customer.value)
		await cat.load("library")
		customer.value = "00002"
		await flush()
		expect(api.library).toHaveBeenCalledTimes(1)
	})
})

describe("api.playbooks.library (SBD-7)", () => {
	it("sends customer_code only without an alert id", () => {
		playbooks.library(null, undefined, "00001")
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/library", { params: { customer_code: "00001" } })
		playbooks.library(7, undefined, "00001")
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/library", { params: { alert_id: 7 } })
		playbooks.library(null, { timeout: 5 })
		expect(http.get).toHaveBeenLastCalledWith("/playbooks/library", { params: {}, timeout: 5 })
	})
})

describe("what the library in hand was listed for (SBD-7)", () => {
	it("is current only while the listing is the builder's customer's, through a pending and a failed reload", async () => {
		const customer = ref<string | null>("00001")
		const cat = scopedCatalog({ alertId: () => null })
		cat.setShuffleCustomer(() => customer.value)
		await cat.load("library")
		expect(cat.libraryListedFor.value).toBe("00001")
		expect(cat.libraryCurrent.value).toBe(true)
		// the reload for the new customer is pending: the old answer isn't this customer's
		let fail: (e: unknown) => void = () => {}
		api.library.mockImplementationOnce(() => new Promise((_r, reject) => (fail = reject)))
		customer.value = "00002"
		await flush()
		expect(cat.libraryListedFor.value).toBe("00001")
		expect(cat.libraryCurrent.value).toBe(false)
		// it failed: the old answer is kept, and still not this customer's
		fail(new Error("down"))
		await flush()
		expect(cat.templates.value.length).toBeGreaterThan(0)
		expect(cat.libraryCurrent.value).toBe(false)
		// the next answer is
		await cat.load("library")
		expect(cat.libraryListedFor.value).toBe("00002")
		expect(cat.libraryCurrent.value).toBe(true)
	})

	it("with an alert, is current for the alert's listing whatever the customer", async () => {
		const customer = ref<string | null>("00001")
		const cat = scopedCatalog({ alertId: () => 7 })
		cat.setShuffleCustomer(() => customer.value)
		await cat.load("library")
		expect(cat.libraryListedFor.value).toBe(7)
		customer.value = "00002"
		await flush()
		expect(cat.libraryCurrent.value).toBe(true)
	})
})
