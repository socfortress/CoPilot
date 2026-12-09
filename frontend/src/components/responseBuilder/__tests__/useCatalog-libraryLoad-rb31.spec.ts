/**
 * RB-31 in the catalogue: `libraryLoad` follows the library read (a failure with nothing held, the API's message before
 * its detail; a success; a forced re-read that fails keeps the list held with its error), and the Shuffle names a
 * block card reads are one customer's: a logout (resetCatalog), another user, and an answer that says the customer's
 * Shuffle is unavailable or shared forget them; they read only while that customer is the one listed.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { effectScope, ref } from "vue"
import { resetMemoryPrefs } from "../prefs"
import { clearShuffleLabels, rememberShuffleLabels, shuffleValueLabel } from "../shuffleLabels"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueAnswer, environmentsAnswer, nodeTypesWithShuffle, sharedRefusal, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"

type Listener = (ctx: { name: string; after: (fn: () => void) => void }) => void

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
const auth = vi.hoisted(() => ({ userName: "ana", listeners: [] as Listener[] }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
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

const scopes: ReturnType<typeof effectScope>[] = []
function scopedCatalog() {
	const scope = effectScope()
	scopes.push(scope)
	const cat = scope.run(() => useCatalog({ alertId: () => null }))
	if (!cat) throw new Error("no catalogue")
	return cat
}

function refusal(data: Record<string, unknown>, status = 500) {
	return Object.assign(new Error("failed"), { response: { status, data } })
}

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	auth.userName = "ana"
	for (const f of Object.values(api)) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesWithShuffle() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueAnswer() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: environmentsAnswer() }))
})
afterEach(() => {
	for (const scope of scopes.splice(0)) scope.stop()
	resetCatalog()
	clearShuffleLabels()
})

describe("the library read's state (RB-31)", () => {
	it("a failed first read holds nothing and says the API's message (before its detail)", async () => {
		api.library.mockRejectedValueOnce(refusal({ message: "DB down", detail: "x" }))
		const cat = scopedCatalog()
		expect(cat.libraryLoad.value).toEqual({ held: false, loading: false, error: null })
		const pending = cat.load("library")
		expect(cat.libraryLoad.value.loading).toBe(true)
		await pending
		expect(cat.libraryLoad.value).toEqual({ held: false, loading: false, error: "DB down" })
		expect(cat.templates.value).toEqual([])
	})

	it("a successful read is held without an error; a forced re-read that fails keeps the list with its error", async () => {
		const cat = scopedCatalog()
		await cat.load("library")
		expect(cat.libraryLoad.value).toEqual({ held: true, loading: false, error: null })
		const held = cat.savedPlaybooks.value.length + cat.templates.value.length
		expect(held).toBeGreaterThan(0)
		api.library.mockRejectedValueOnce(refusal({ detail: "Gateway timeout" }, 504))
		await cat.reload("library")
		expect(cat.libraryLoad.value).toEqual({ held: true, loading: false, error: "Gateway timeout" })
		expect(cat.savedPlaybooks.value.length + cat.templates.value.length).toBe(held)
		await cat.reload("library")
		expect(cat.libraryLoad.value).toEqual({ held: true, loading: false, error: null })
	})
})

describe("the library error belongs to what it was read for (RB-31)", () => {
	it("a read that failed for another customer says nothing once the builder is back on the one whose list it holds", async () => {
		const cat = scopedCatalog()
		const customer = ref<string | null>("acme")
		cat.setShuffleCustomer(() => customer.value)
		await cat.load("library")
		expect(cat.libraryLoad.value).toEqual({ held: true, loading: false, error: null })
		// on globex the re-read fails: acme's list is kept and said to be stale
		customer.value = "globex"
		api.library.mockRejectedValueOnce(refusal({ message: "Timed out" }, 504))
		await cat.load("library")
		expect(cat.libraryLoad.value).toEqual({ held: true, loading: false, error: "Timed out" })
		expect(cat.libraryCurrent.value).toBe(false)
		// back on acme: load returns early (its list is current) and the globex failure no longer shows
		customer.value = "acme"
		await cat.load("library")
		expect(api.library).toHaveBeenCalledTimes(2)
		expect(cat.libraryCurrent.value).toBe(true)
		expect(cat.libraryLoad.value).toEqual({ held: true, loading: false, error: null })
		// and on globex again its failure is asked again, not taken as said
		customer.value = "globex"
		const pending = cat.load("library")
		expect(cat.libraryLoad.value).toEqual({ held: true, loading: true, error: "Timed out" })
		await pending
		expect(cat.libraryLoad.value).toEqual({ held: true, loading: false, error: null })
	})
})

describe("the Shuffle names a card reads (RB-31)", () => {
	it("read only for the customer listed now", async () => {
		const cat = scopedCatalog()
		let customer: string | null = "acme"
		cat.setShuffleCustomer(() => customer)
		rememberShuffleLabels("acme", "app-1", "OpenCTI", [{ id: "cred-1", label: "Acme prod key" }])
		expect(shuffleValueLabel("credential_id", "cred-1")).toBe("Acme prod key")
		customer = "globex"
		expect(shuffleValueLabel("credential_id", "cred-1")).toBeNull()
		customer = "acme"
		expect(shuffleValueLabel("app_id", "app-1")).toBe("OpenCTI")
	})

	it("a logout forgets them", async () => {
		const cat = scopedCatalog()
		cat.setShuffleCustomer(() => "acme")
		rememberShuffleLabels("acme", "app-1", "OpenCTI", [{ id: "cred-1", label: "Acme prod key" }])
		for (const l of auth.listeners) l({ name: "setLogout", after: fn => fn() })
		// the next user lists the same customer: nothing of the previous session is read
		const next = scopedCatalog()
		next.setShuffleCustomer(() => "acme")
		expect(shuffleValueLabel("credential_id", "cred-1")).toBeNull()
		expect(shuffleValueLabel("app_id", "app-1")).toBeNull()
	})

	it("another user forgets them", async () => {
		const cat = scopedCatalog()
		cat.setShuffleCustomer(() => "acme")
		rememberShuffleLabels("acme", "app-1", "OpenCTI", [{ id: "cred-1", label: "Acme prod key" }])
		auth.userName = "bob"
		const bobs = scopedCatalog()
		bobs.setShuffleCustomer(() => "acme")
		expect(shuffleValueLabel("credential_id", "cred-1")).toBeNull()
	})

	it("an answer that says the customer's Shuffle is unavailable forgets that customer's names", async () => {
		const cat = scopedCatalog()
		cat.setShuffleCustomer(() => "acme")
		rememberShuffleLabels("acme", "app-1", "OpenCTI", [{ id: "cred-1", label: "Acme prod key" }])
		api.shuffleStatus.mockImplementationOnce(async () => ({ data: statusAnswer(false, "no org mapped") }))
		await cat.load("shuffle", true)
		expect(shuffleValueLabel("credential_id", "cred-1")).toBeNull()
		expect(shuffleValueLabel("app_id", "app-1")).toBeNull()
	})

	it("a shared organization (SB-1's 409) forgets that customer's names", async () => {
		const cat = scopedCatalog()
		cat.setShuffleCustomer(() => "acme")
		rememberShuffleLabels("acme", "app-1", "OpenCTI", [{ id: "cred-1", label: "Acme prod key" }])
		api.shuffleStatus.mockRejectedValueOnce(sharedRefusal())
		await cat.load("shuffle", true)
		expect(shuffleValueLabel("credential_id", "cred-1")).toBeNull()
	})

	it("an available answer keeps them, and the catalogue names its own apps for its customer", async () => {
		const cat = scopedCatalog()
		cat.setShuffleCustomer(() => "acme")
		await cat.load("nodeTypes")
		await cat.load("shuffle")
		// building the model names the customer's apps
		expect(cat.model.value.apps.some(a => a.id === "shuffle")).toBe(true)
		const app = catalogueAnswer().apps[0]
		expect(shuffleValueLabel("app_id", app.app_id)).toBe(app.name)
	})
})
