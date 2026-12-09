/**
 * SB-1D: useCatalog keeps the status's `shared` / `shared_reason` (statusOf used to drop them), asks nothing more of
 * a shared org, and reads a `shuffle_org_shared` 409 from the status or any list (the org became shared between the
 * calls) as the same calm shared state: nothing of the org kept, no catalogueError, no source error, no Retry.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { resetMemoryPrefs } from "../prefs"
import { ORG_FAMILY_UNKNOWN, ORG_UNCONFIRMED_OPENING, SHARED_ORG_STATUS } from "../shuffle"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import {
	catalogueAnswer,
	environmentsAnswer,
	nodeTypesWithShuffle,
	SHARED,
	sharedRefusal,
	sharedStatus,
	statusAnswer,
	workflowsAnswer
} from "./fixtures/shuffle"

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
	api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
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

function shuffleApp(cat: Awaited<ReturnType<typeof loaded>>) {
	return cat.model.value.apps.find(a => a.id === "shuffle")
}

function expectCalmShared(cat: Awaited<ReturnType<typeof loaded>>) {
	const src = cat.sources.value.shuffle
	expect(src?.error).toBeNull()
	expect(src?.data?.status.shared).toBe(true)
	expect(src?.data?.status.shared_reason).toBe(SHARED)
	expect(src?.data?.status.available).toBe(false)
	expect(src?.data?.catalogue).toBeNull()
	expect(src?.data?.workflows).toBeNull()
	expect(src?.data?.environments).toBeNull()
	expect(src?.data?.catalogueError).toBeNull()
	expect(src?.data?.workflowsError).toBeNull()
	const app = shuffleApp(cat)
	expect(app?.statusText).toBe(SHARED_ORG_STATUS)
	expect(app?.notes).toEqual([SHARED])
	expect(app?.retry).toBeNull()
	expect(app?.entries).toEqual([])
	expect(cat.model.value.entries.some(e => e.meta.shuffle)).toBe(false)
}

describe("useCatalog: a shared Shuffle org (SB-1D)", () => {
	it("keeps shared and shared_reason from the status, and asks nothing more", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: sharedStatus() }))
		const cat = await loaded()
		expect(api.shuffleCatalogue).not.toHaveBeenCalled()
		expect(api.shuffleWorkflows).not.toHaveBeenCalled()
		expect(api.shuffleEnvironments).not.toHaveBeenCalled()
		expectCalmShared(cat)
	})

	it("reads an unshared status as shared: false (the fields are typed, never absent)", async () => {
		const cat = await loaded()
		expect(cat.sources.value.shuffle?.data?.status.shared).toBe(false)
		expect(cat.sources.value.shuffle?.data?.status.shared_reason).toBeNull()
		expect(shuffleApp(cat)?.status).toBe("ready")
	})

	it("a catalogue answering 409 shuffle_org_shared after an available status: shared, nothing kept", async () => {
		api.shuffleCatalogue.mockImplementation(async () => {
			throw sharedRefusal()
		})
		expectCalmShared(await loaded())
	})

	it("the workflows or the runners answering it does the same", async () => {
		api.shuffleWorkflows.mockImplementation(async () => {
			throw sharedRefusal()
		})
		expectCalmShared(await loaded())
		resetCatalog()
		api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
		api.shuffleEnvironments.mockImplementation(async () => {
			throw sharedRefusal()
		})
		expectCalmShared(await loaded())
	})

	it("the status itself rejecting with that 409 reads the same", async () => {
		api.shuffleStatus.mockImplementation(async () => {
			throw sharedRefusal()
		})
		expectCalmShared(await loaded())
		expect(api.shuffleCatalogue).not.toHaveBeenCalled()
	})

	it("any other status failure is still the source's error", async () => {
		api.shuffleStatus.mockImplementation(async () => {
			throw Object.assign(new Error("x"), { response: { status: 502, data: { success: false, message: "Shuffle answered 502" } } })
		})
		const cat = await loaded()
		expect(cat.sources.value.shuffle?.error).toBe("Shuffle answered 502")
		expect(shuffleApp(cat)?.retry).toBe("shuffle")
	})
})

describe("useCatalog: Shuffle couldn't confirm the org's sub-organizations (SB-14D)", () => {
	it("keeps the reason as sent, asks nothing more, no source error, and the app is a retryable notice", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer(false, ORG_FAMILY_UNKNOWN) }))
		const cat = await loaded()
		expect(api.shuffleCatalogue).not.toHaveBeenCalled()
		expect(api.shuffleWorkflows).not.toHaveBeenCalled()
		expect(api.shuffleEnvironments).not.toHaveBeenCalled()
		const src = cat.sources.value.shuffle
		expect(src?.error).toBeNull()
		expect(src?.data?.status.available).toBe(false)
		expect(src?.data?.status.reason).toBe(ORG_FAMILY_UNKNOWN)
		expect(src?.data?.status.shared).toBe(false)
		const app = shuffleApp(cat)
		expect(app?.status).toBe("unknown")
		expect(app?.statusText).toBe(ORG_FAMILY_UNKNOWN)
		expect(app?.retry).toBe("shuffle")
		expect(app?.sharedReason).toBeUndefined()
	})

	it("keeps an opt-in 'couldn't confirm' shared_reason as sent", async () => {
		const text = `${ORG_UNCONFIRMED_OPENING}, so for now it treats it as shared: it runs its apps on Shuffle Cloud, or on a runner a block names, and never its workflows`
		api.shuffleStatus.mockImplementation(async () => ({ data: sharedStatus(true, text) }))
		const cat = await loaded()
		expect(cat.sources.value.shuffle?.data?.status.shared_reason).toBe(text)
		expect(shuffleApp(cat)?.notes).toContain(text)
	})
})

describe("useCatalog: a list read answering SB-14's 502 after an available status (SB-14D)", () => {
	function familyUnknown(): Error {
		return Object.assign(new Error("Request failed with status code 502"), {
			response: { status: 502, data: { success: false, message: ORG_FAMILY_UNKNOWN } }
		})
	}
	function expectRetryableDegraded(statusText: string | undefined, what: string) {
		expect(statusText).toBe(`Degraded: ${what} couldn't be read: ${ORG_FAMILY_UNKNOWN}`)
		for (const word of ["Not available", "not configured", SHARED_ORG_STATUS, "isn't set up", "no Shuffle"]) expect(statusText).not.toContain(word)
	}

	it("the catalogue: degraded with Retry, in the server's retryable words", async () => {
		api.shuffleCatalogue.mockImplementation(async () => {
			throw familyUnknown()
		})
		const cat = await loaded()
		expect(cat.sources.value.shuffle?.data?.catalogueError).toBe(ORG_FAMILY_UNKNOWN)
		const app = shuffleApp(cat)
		expect(app?.status).toBe("degraded")
		expect(app?.retry).toBe("shuffle")
		expectRetryableDegraded(app?.statusText, "the apps")
	})

	it("the workflows: the same", async () => {
		api.shuffleWorkflows.mockImplementation(async () => {
			throw familyUnknown()
		})
		const cat = await loaded()
		expect(cat.sources.value.shuffle?.data?.workflowsError).toBe(ORG_FAMILY_UNKNOWN)
		const app = shuffleApp(cat)
		expect(app?.status).toBe("degraded")
		expect(app?.retry).toBe("shuffle")
		expectRetryableDegraded(app?.statusText, "the workflows")
	})
})
