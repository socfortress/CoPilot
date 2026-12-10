/**
 * The catalogue's data (D04): the four answers load in parallel, kept alive across navigation, each with
 * its own loading and error; a slow one never holds the others; a superseded answer is dropped; the
 * session is kept per user and forgotten at logout; the library follows the alert.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { resetMemoryPrefs } from "../prefs"
import { REQUEST_TIMEOUT_MS, resetCatalog, sourceErrorText, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData, nodeTypesData } from "./fixtures/catalogSources"

type Listener = (ctx: { name: string; after: (fn: () => void) => void }) => void

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn()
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

function deferred<T>() {
	let resolve: (v: T) => void = () => {}
	let reject: (e: unknown) => void = () => {}
	const promise = new Promise<T>((res, rej) => {
		resolve = res
		reject = rej
	})
	return { promise, resolve, reject }
}

const flush = () => new Promise(r => setTimeout(r, 0))

function answerAll() {
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesData() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
}

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	auth.userName = "ana"
	for (const f of Object.values(api)) f.mockReset()
	answerAll()
})
afterEach(() => resetCatalog())

describe("useCatalog", () => {
	it("asks for all four at once, each kept alive across navigation with a 60 s timeout", async () => {
		const cat = useCatalog({ alertId: () => 7 })
		const pending = cat.loadAll()
		// every request is out before any answer arrives
		expect(api.nodeTypes).toHaveBeenCalledTimes(1)
		expect(api.velociraptorArtifacts).toHaveBeenCalledTimes(1)
		expect(api.copilotActions).toHaveBeenCalledTimes(1)
		expect(api.library).toHaveBeenCalledTimes(1)
		const config = { keepOnNavigation: true, timeout: REQUEST_TIMEOUT_MS }
		expect(api.nodeTypes).toHaveBeenCalledWith(config)
		expect(api.velociraptorArtifacts).toHaveBeenCalledWith(undefined, config)
		expect(api.copilotActions).toHaveBeenCalledWith(undefined, config)
		expect(api.library).toHaveBeenCalledWith(7, config)
		await pending
		expect(cat.model.value.entries).toHaveLength(205)
	})

	it("keeps the others usable while CoPilot Actions loads", async () => {
		const slow = deferred<{ data: unknown }>()
		api.copilotActions.mockImplementation(() => slow.promise)
		const cat = useCatalog()
		cat.loadAll()
		await flush()
		const velo = cat.model.value.apps.find(a => a.id === "velociraptor")
		expect(velo?.entries).toHaveLength(116)
		const actions = cat.model.value.apps.find(a => a.id === "copilot_actions")
		expect(actions?.status).toBe("loading")
		expect(actions?.entries).toHaveLength(0)
		expect(cat.isLoading("actions")).toBe(true)
		slow.resolve({ data: actionsData() })
		await flush()
		expect(cat.model.value.apps.find(a => a.id === "copilot_actions")?.entries).toHaveLength(44)
	})

	it("says the API's message when a source fails, and recovers on reload", async () => {
		api.velociraptorArtifacts.mockImplementationOnce(async () => {
			throw Object.assign(new Error("x"), { response: { data: { success: false, message: "boom" } } })
		})
		const cat = useCatalog()
		await cat.loadAll()
		const velo = () => cat.model.value.apps.find(a => a.id === "velociraptor")
		expect(velo()?.statusText).toBe("Couldn't load: boom")
		expect(velo()?.retry).toBe("artifacts")
		await cat.reload("artifacts")
		expect(velo()?.entries).toHaveLength(116)
		expect(velo()?.retry).toBeNull()
		expect(sourceErrorText({ code: "ECONNABORTED" }, "x")).toBe("Timed out after 60 s")
		expect(sourceErrorText({ response: { data: { detail: "d" } } }, "x")).toBe("d")
		expect(sourceErrorText(null, "fallback")).toBe("fallback")
	})

	it("drops a late answer from a superseded request", async () => {
		const first = deferred<{ data: unknown }>()
		const second = deferred<{ data: unknown }>()
		api.velociraptorArtifacts.mockImplementationOnce(() => first.promise).mockImplementationOnce(() => second.promise)
		const cat = useCatalog()
		cat.load("artifacts")
		const reload = cat.reload("artifacts")
		const fresh = artifactsData()
		fresh.artifacts = fresh.artifacts.slice(0, 3) // rb-allow-slice: test data
		second.resolve({ data: fresh })
		await reload
		first.resolve({ data: artifactsData() })
		await flush()
		expect(cat.artifacts.value).toHaveLength(3)
		expect(cat.isLoading("artifacts")).toBe(false)
	})

	it("serves a second caller from the session, and starts over for another user", async () => {
		localStorage.setItem("rb.catalog.favs.bob", JSON.stringify(["node:epss_cve"]))
		const a = useCatalog()
		await a.loadAll()
		const b = useCatalog()
		await b.loadAll()
		expect(api.nodeTypes).toHaveBeenCalledTimes(1)
		expect(b.model.value.entries).toHaveLength(205)
		expect(b.favourites.value).toEqual([])
		auth.userName = "bob"
		const c = useCatalog()
		expect(c.model.value.entries).toHaveLength(0)
		expect(c.favourites.value).toEqual(["node:epss_cve"])
		await c.loadAll()
		expect(api.nodeTypes).toHaveBeenCalledTimes(2)
	})

	it("forgets everything at logout", async () => {
		const cat = useCatalog()
		await cat.loadAll()
		expect(cat.model.value.entries.length).toBeGreaterThan(0)
		expect(auth.listeners.length).toBeGreaterThan(0)
		for (const l of auth.listeners) l({ name: "setLogout", after: fn => fn() })
		expect(cat.model.value.entries).toHaveLength(0)
		expect(cat.model.value.apps).toHaveLength(0)
	})

	it("lists the library again when the alert changes", async () => {
		let alert: number | null = null
		const cat = useCatalog({ alertId: () => alert })
		await cat.loadAll()
		expect(api.library).toHaveBeenCalledTimes(1)
		await cat.load("library")
		expect(api.library).toHaveBeenCalledTimes(1)
		alert = 42
		await cat.load("library")
		expect(api.library).toHaveBeenCalledTimes(2)
		expect(api.library).toHaveBeenLastCalledWith(42, { keepOnNavigation: true, timeout: REQUEST_TIMEOUT_MS })
	})

	it("asks again for a new alert's library after that request failed, keeping the old list meanwhile", async () => {
		let alert: number | null = 7
		const cat = useCatalog({ alertId: () => alert })
		await cat.loadAll()
		expect(api.library).toHaveBeenCalledTimes(1)
		alert = 42
		api.library.mockImplementationOnce(async () => {
			throw Object.assign(new Error("x"), { response: { data: { success: false, message: "boom" } } })
		})
		await cat.load("library")
		expect(api.library).toHaveBeenCalledTimes(2)
		// the last good list stays, with a note and a Retry
		const playbooks = () => cat.model.value.apps.find(a => a.id === "playbooks")
		expect(playbooks()?.entries.length).toBeGreaterThan(0)
		expect(playbooks()?.notes).toEqual(["Couldn't refresh: boom"])
		expect(playbooks()?.retry).toBe("library")
		// the next ordinary load (a sub-playbook block clicked) asks again, for 42
		await cat.load("library")
		expect(api.library).toHaveBeenCalledTimes(3)
		expect(api.library).toHaveBeenLastCalledWith(42, { keepOnNavigation: true, timeout: REQUEST_TIMEOUT_MS })
		expect(playbooks()?.notes).toEqual([])
		// and once listed for 42, it isn't asked again
		await cat.load("library")
		expect(api.library).toHaveBeenCalledTimes(3)
	})

	it("doesn't ask twice for the same alert while its request is out", async () => {
		const slow = deferred<{ data: unknown }>()
		api.library.mockImplementationOnce(() => slow.promise)
		const cat = useCatalog({ alertId: () => 5 })
		const first = cat.load("library")
		const second = cat.load("library")
		expect(api.library).toHaveBeenCalledTimes(1)
		slow.resolve({ data: libraryData() })
		await Promise.all([first, second])
		expect(cat.templates.value.length).toBeGreaterThan(0)
	})

	it("at the cap, drops stars whose entry is gone (once every answer is in) so a new one fits", async () => {
		const ghosts = Array.from({ length: 13 }, (_, i) => `playbooks:deleted-${i}`)
		localStorage.setItem("rb.catalog.favs.ana", JSON.stringify([...ghosts, "node:epss_cve"]))
		const cat = useCatalog()
		// before the answers are in, nothing can be called gone: the star is refused
		expect(cat.toggleFavourite("node:virustotal_ioc")).toBe(false)
		expect(cat.favourites.value).toHaveLength(14)
		await cat.loadAll()
		expect(cat.toggleFavourite("node:virustotal_ioc")).toBe(true)
		expect(cat.favourites.value).toEqual(["node:epss_cve", "node:virustotal_ioc"])
		expect(JSON.parse(localStorage.getItem("rb.catalog.favs.ana") || "[]")).toEqual(["node:epss_cve", "node:virustotal_ioc"])
	})

	it("keeps refusing a 15th star when all 14 are real", async () => {
		const cat = useCatalog()
		await cat.loadAll()
		const keys = cat.model.value.entries.slice(0, 14).map(e => e.key) // rb-allow-slice: test data
		for (const k of keys) expect(cat.toggleFavourite(k)).toBe(true)
		expect(cat.toggleFavourite(cat.model.value.entries[20].key)).toBe(false)
		expect(cat.favourites.value).toEqual(keys)
	})

	it("stars, refuses a 15th star, and records recently used per user", async () => {
		const cat = useCatalog()
		for (let i = 0; i < 14; i++) expect(cat.toggleFavourite(`k${i}`)).toBe(true)
		expect(cat.toggleFavourite("k14")).toBe(false)
		expect(JSON.parse(localStorage.getItem("rb.catalog.favs.ana") || "[]")).toHaveLength(14)
		cat.noteUsed("node:epss_cve")
		cat.noteUsed("node:virustotal_ioc")
		expect(cat.recents.value).toEqual(["node:virustotal_ioc", "node:epss_cve"])
		expect(JSON.parse(localStorage.getItem("rb.catalog.recent.ana") || "[]")).toEqual(["node:virustotal_ioc", "node:epss_cve"])
	})
})
