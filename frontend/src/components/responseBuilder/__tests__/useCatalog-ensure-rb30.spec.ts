/**
 * RB-30: ensureLoaded("nodeTypes") is what a load waits on before rebuilding a canvas: an answer held is "held" at once
 * with no request; a request in flight is waited for, never asked twice; after a failure it asks once more ("missing" when
 * that fails too); a forced reload that replaces the request in flight is followed to its answer; a logout mid-wait is
 * "stale"; a held answer whose later re-read failed still counts.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { resetMemoryPrefs } from "../prefs"
import { resetCatalog, useCatalog } from "../useCatalog"
import { nodeTypesData } from "./fixtures/catalogSources"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn()
}))
const auth = vi.hoisted(() => ({ userName: "ana" }))

vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({
	useAuthStore: () => ({
		get userName() {
			return auth.userName
		},
		$onAction: () => () => {}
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
const down = { response: { data: { success: false, message: "node types down" } } }

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	auth.userName = "ana"
	for (const f of Object.values(api)) f.mockReset()
})
afterEach(() => resetCatalog())

describe("ensureLoaded (RB-30)", () => {
	it("is held at once with no request when the answer is held", async () => {
		api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesData() }))
		const cat = useCatalog()
		await cat.load("nodeTypes")
		expect(api.nodeTypes).toHaveBeenCalledTimes(1)
		expect(await cat.ensureLoaded("nodeTypes")).toBe("held")
		expect(api.nodeTypes).toHaveBeenCalledTimes(1)
	})

	it("waits for the request in flight and sends no second one", async () => {
		const d = deferred<{ data: unknown }>()
		api.nodeTypes.mockImplementation(() => d.promise)
		const cat = useCatalog()
		void cat.load("nodeTypes")
		let settled: string | null = null
		void cat.ensureLoaded("nodeTypes").then(v => {
			settled = v
		})
		await flush()
		expect(settled).toBeNull()
		expect(api.nodeTypes).toHaveBeenCalledTimes(1)
		d.resolve({ data: nodeTypesData() })
		await flush()
		expect(settled).toBe("held")
		expect(api.nodeTypes).toHaveBeenCalledTimes(1)
	})

	it("asks once more after a failure, and is missing when that fails too", async () => {
		api.nodeTypes.mockRejectedValue(down)
		const cat = useCatalog()
		await cat.load("nodeTypes")
		expect(cat.sources.value.nodeTypes.error).toBe("node types down")
		expect(await cat.ensureLoaded("nodeTypes")).toBe("missing")
		expect(api.nodeTypes).toHaveBeenCalledTimes(2)
	})

	it("asks once more after a failure, and is held when that answers", async () => {
		api.nodeTypes.mockRejectedValueOnce(down).mockImplementation(async () => ({ data: nodeTypesData() }))
		const cat = useCatalog()
		await cat.load("nodeTypes")
		expect(await cat.ensureLoaded("nodeTypes")).toBe("held")
		expect(api.nodeTypes).toHaveBeenCalledTimes(2)
	})

	it("follows a forced reload that replaced the request in flight to its answer", async () => {
		const first = deferred<{ data: unknown }>()
		const second = deferred<{ data: unknown }>()
		api.nodeTypes.mockImplementationOnce(() => first.promise).mockImplementationOnce(() => second.promise)
		const cat = useCatalog()
		void cat.load("nodeTypes")
		let settled: string | null = null
		void cat.ensureLoaded("nodeTypes").then(v => {
			settled = v
		})
		void cat.reload("nodeTypes")
		// the superseded answer lands and is dropped: the wait goes on
		first.resolve({ data: nodeTypesData() })
		await flush()
		expect(settled).toBeNull()
		second.resolve({ data: nodeTypesData() })
		await flush()
		expect(settled).toBe("held")
	})

	it("is stale when the session ends mid-wait (a logout)", async () => {
		const d = deferred<{ data: unknown }>()
		api.nodeTypes.mockImplementation(() => d.promise)
		const cat = useCatalog()
		let settled: string | null = null
		void cat.ensureLoaded("nodeTypes").then(v => {
			settled = v
		})
		await flush()
		expect(api.nodeTypes).toHaveBeenCalledTimes(1)
		resetCatalog()
		await flush()
		expect(settled).toBe("stale")
		d.resolve({ data: nodeTypesData() })
	})

	it("counts a held answer whose later re-read failed", async () => {
		api.nodeTypes.mockImplementationOnce(async () => ({ data: nodeTypesData() })).mockRejectedValue(down)
		const cat = useCatalog()
		await cat.load("nodeTypes")
		await cat.reload("nodeTypes")
		expect(cat.sources.value.nodeTypes.error).toBe("node types down")
		expect(await cat.ensureLoaded("nodeTypes")).toBe("held")
		expect(api.nodeTypes).toHaveBeenCalledTimes(2)
	})
})
