/**
 * SH4: the customer's Shuffle runners are read with its catalogue and workflows (only when Shuffle is available, for
 * that customer); a failed or missing runners route is said in the Runner picker and never degrades the app; the
 * status's runs_blocked and its reason are kept and reach the Shuffle app as a warning.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { shuffleRunners } from "../catalog"
import { resetMemoryPrefs } from "../prefs"
import { REQUEST_TIMEOUT_MS, resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueAnswer, environmentsAnswer, nodeTypesWithShuffle, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	shuffleStatus: vi.fn(),
	shuffleCatalogue: vi.fn(),
	shuffleWorkflows: vi.fn(),
	shuffleEnvironments: vi.fn() as ReturnType<typeof vi.fn> | undefined
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", $onAction: () => () => {} }) }))

const CONFIG = { keepOnNavigation: true, timeout: REQUEST_TIMEOUT_MS }
const envFn = vi.fn()

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	api.shuffleEnvironments = envFn
	for (const f of [api.nodeTypes, api.velociraptorArtifacts, api.copilotActions, api.library, api.shuffleStatus, api.shuffleCatalogue, api.shuffleWorkflows, envFn]) {
		f.mockReset()
	}
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesWithShuffle({ environment: true }) }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueAnswer() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	envFn.mockImplementation(async () => ({ data: environmentsAnswer() }))
})
afterEach(() => resetCatalog())

async function loaded() {
	const cat = useCatalog()
	cat.setShuffleCustomer(() => "acme")
	await cat.loadAll()
	await cat.load("shuffle")
	return cat
}

function app(cat: Awaited<ReturnType<typeof loaded>>) {
	return cat.model.value.apps.find(a => a.id === "shuffle")
}

describe("useCatalog: Shuffle runners (SH4)", () => {
	it("reads the runners for the customer with the catalogue", async () => {
		const cat = await loaded()
		expect(envFn).toHaveBeenCalledWith("acme", CONFIG)
		const r = shuffleRunners(cat.sources.value.shuffle)
		expect(r.views.map(v => v.name)).toEqual(["Cloud", "onprem-1", "edge"])
		expect(app(cat)?.status).toBe("ready")
	})

	it("asks nothing more while Shuffle is unavailable", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer(false, "No org") }))
		await loaded()
		expect(envFn).not.toHaveBeenCalled()
	})

	it("a failed runners read is said for the picker and the app stays Ready", async () => {
		envFn.mockImplementation(async () => {
			throw Object.assign(new Error("x"), { response: { data: { success: false, message: "Shuffle answered 502" } } })
		})
		const cat = await loaded()
		expect(shuffleRunners(cat.sources.value.shuffle).error).toBe("Shuffle answered 502")
		expect(app(cat)?.status).toBe("ready")
	})

	it("an API without the runners route still lists the rest", async () => {
		api.shuffleEnvironments = undefined
		const cat = await loaded()
		expect(shuffleRunners(cat.sources.value.shuffle).error).toBe("the Shuffle runners could not be listed")
		expect(app(cat)?.status).toBe("ready")
		expect(cat.model.value.entries.some(e => e.appId === "shuffle")).toBe(true)
	})
})

describe("useCatalog: runs blocked (SH4)", () => {
	it("keeps runs_blocked and its reason from the status, and the app carries the warning", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer(true, null, { runs_blocked: true, runs_blocked_reason: "Paused by an admin" }) }))
		const cat = await loaded()
		const status = cat.sources.value.shuffle?.data?.status
		expect(status?.runs_blocked).toBe(true)
		expect(status?.runs_blocked_reason).toBe("Paused by an admin")
		expect(app(cat)?.warning).toBe("Shuffle is refusing runs: Paused by an admin")
	})

	it("a status without the fields reads as not blocked", async () => {
		const cat = await loaded()
		expect(cat.sources.value.shuffle?.data?.status.runs_blocked).toBe(false)
		expect(app(cat)?.warning).toBeNull()
	})
})
