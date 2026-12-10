/**
 * SBD-12: the backend never sends a Shuffle status `vendor_neutral` flag (SH8's Singul flag was never built there), so
 * useCatalog keeps none: a status carrying one, and the shared-org status CoPilot builds itself, have no such key.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { resetMemoryPrefs } from "../prefs"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueAnswer, environmentsAnswer, nodeTypesWithShuffle, sharedRefusal, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"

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
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", $onAction: () => () => {} }) }))

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesWithShuffle() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: { ...statusAnswer(), vendor_neutral: true } }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueAnswer() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: environmentsAnswer() }))
})
afterEach(() => resetCatalog())

async function loaded() {
	const cat = useCatalog()
	cat.setShuffleCustomer(() => "acme")
	await cat.loadAll()
	await cat.load("shuffle")
	return cat
}

describe("useCatalog: no vendor_neutral (SBD-12)", () => {
	it("a status that carries one keeps no such key", async () => {
		const cat = await loaded()
		const status = cat.sources.value.shuffle?.data?.status
		expect(status?.available).toBe(true)
		expect(status && Object.hasOwn(status, "vendor_neutral")).toBe(false)
	})

	it("nor does the shared-org status CoPilot builds", async () => {
		api.shuffleCatalogue.mockImplementation(async () => {
			throw sharedRefusal()
		})
		const cat = await loaded()
		const status = cat.sources.value.shuffle?.data?.status
		expect(status?.shared).toBe(true)
		expect(status && Object.hasOwn(status, "vendor_neutral")).toBe(false)
	})
})
