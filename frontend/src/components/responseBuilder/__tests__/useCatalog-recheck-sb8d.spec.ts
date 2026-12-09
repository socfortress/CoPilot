/**
 * SB-8D: useCatalog's credential re-check. A 200 with `catalogue_updated` merges the credentials into the cached
 * catalogue (no Shuffle catalogue read; unlisted apps emptied), else the catalogue is read again; the answer's wait
 * holds back a second ask; a 503 waits `retry_after_seconds`; SB-1's 409 hides the control for that customer only;
 * the validity lasts until the next catalogue load; the library is read again only when a row says "unready".
 */
import type { ShuffleCatalogueResponse } from "@/types/playbooks.d"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ref } from "vue"
import { resetMemoryPrefs } from "../prefs"
import { ORG_FAMILY_UNKNOWN } from "../shuffle"
import { CREDENTIALS_RATE_LIMITED_TEXT } from "../shuffleCredentials"
import { credentialSetup } from "../shuffleLibrary"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueAnswer, environmentsAnswer, nodeTypesWithShuffle, SHARED, sharedRefusal, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	shuffleStatus: vi.fn(),
	shuffleCatalogue: vi.fn(),
	shuffleWorkflows: vi.fn(),
	shuffleEnvironments: vi.fn(),
	recheckShuffleCredentials: vi.fn()
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", $onAction: () => () => {} }) }))

/** TheHive needs a credential and has none saved; Wazuh needs none but carries one (to see it emptied). */
function catalogue(): ShuffleCatalogueResponse {
	const cat = catalogueAnswer()
	cat.apps = cat.apps.map(a =>
		a.app_id === "app-thehive"
			? { ...a, credentials: [], credential_setup_url: "https://shuffle.example/apps/authentication" }
			: { ...a, credentials: [{ id: "w-old", label: "Wazuh old" }] }
	)
	return cat
}

function recheckAnswer(over: Record<string, unknown> = {}) {
	return {
		success: true,
		message: "Credentials re-checked in Shuffle",
		apps: [
			{
				app_id: "app-thehive",
				name: "TheHive 5",
				version: "1.2.0",
				credential_required: true,
				credentials: [{ id: "cred-9", label: "TheHive new", valid: true }],
				ready: true,
				credential_setup_url: null
			}
		],
		checked_at: "2026-11-26T14:05:00Z",
		cached: false,
		next_recheck_in_seconds: 30,
		catalogue_updated: true,
		shared: false,
		...over
	}
}

function httpError(status: number, data: unknown, headers: Record<string, string> = {}) {
	return Object.assign(new Error(`Request failed with status code ${status}`), { response: { status, data, headers } })
}

const customer = ref("acme")

beforeEach(() => {
	customer.value = "acme"
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesWithShuffle() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogue() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: environmentsAnswer() }))
	api.recheckShuffleCredentials.mockImplementation(async () => ({ data: recheckAnswer() }))
})
afterEach(() => resetCatalog())

async function loaded() {
	const cat = useCatalog()
	cat.setShuffleCustomer(() => customer.value)
	await cat.loadAll()
	await cat.load("shuffle")
	return cat
}

type Cat = Awaited<ReturnType<typeof loaded>>

function hiveEntry(cat: Cat) {
	return cat.model.value.entries.find(e => e.meta.kind === "shuffle" && e.meta.shuffle?.appId === "app-thehive")
}

function catalogueApps(cat: Cat) {
	return cat.sources.value.shuffle?.data?.catalogue?.apps ?? []
}

describe("useCatalog: credential re-check (SB-8D)", () => {
	it("catalogue_updated true merges into the cached catalogue, with no catalogue read, and the setup notice clears", async () => {
		const cat = await loaded()
		const before = hiveEntry(cat)
		expect(before?.meta.shuffle && credentialSetup(before.meta.shuffle).needed).toBe(true)
		expect(api.shuffleCatalogue).toHaveBeenCalledTimes(1)
		expect(await cat.recheckCredentials()).toBe(true)
		expect(api.recheckShuffleCredentials).toHaveBeenCalledTimes(1)
		expect(api.recheckShuffleCredentials.mock.calls[0][0]).toBe("acme")
		expect(api.shuffleCatalogue).toHaveBeenCalledTimes(1)
		const after = hiveEntry(cat)
		expect(after?.meta.shuffle?.credentials).toEqual([{ id: "cred-9", label: "TheHive new" }])
		expect(after?.meta.shuffle && credentialSetup(after.meta.shuffle).needed).toBe(false)
		expect(catalogueApps(cat).find(a => a.app_id === "app-wazuh")?.credentials).toEqual([])
		const st = cat.credentialRecheck.value
		expect(st.message).toBe("Credentials re-checked in Shuffle")
		expect(st.checkedAt).toBe("2026-11-26T14:05:00Z")
		expect(st.tone).toBe("success")
		expect(st.loading).toBe(false)
		expect(cat.credentialChecks("app-thehive")).toEqual([{ id: "cred-9", label: "TheHive new", valid: true }])
		expect(cat.credentialChecks("app-wazuh")).toBeNull()
	})

	it("catalogue_updated false reads the Shuffle catalogue again instead of merging", async () => {
		const cat = await loaded()
		api.recheckShuffleCredentials.mockImplementation(async () => ({ data: recheckAnswer({ catalogue_updated: false }) }))
		api.shuffleCatalogue.mockImplementation(async () => {
			const c = catalogue()
			c.apps[0] = { ...c.apps[0], credentials: [{ id: "cred-fresh", label: "Fresh" }] }
			return { data: c }
		})
		expect(await cat.recheckCredentials()).toBe(true)
		expect(api.shuffleCatalogue).toHaveBeenCalledTimes(2)
		expect(hiveEntry(cat)?.meta.shuffle?.credentials).toEqual([{ id: "cred-fresh", label: "Fresh" }])
		// the re-read answer is the one the validity belongs to
		expect(cat.credentialChecks("app-thehive")).toEqual([{ id: "cred-9", label: "TheHive new", valid: true }])
	})

	it("a cached answer sets the wait, and a second ask inside it sends nothing", async () => {
		const cat = await loaded()
		api.recheckShuffleCredentials.mockImplementation(async () => ({ data: recheckAnswer({ cached: true, next_recheck_in_seconds: 25, message: "served again" }) }))
		const t0 = Date.now()
		expect(await cat.recheckCredentials()).toBe(true)
		const st = cat.credentialRecheck.value
		expect(st.message).toBe("served again")
		expect(st.tone).toBe("info")
		expect(st.untilMs).toBeGreaterThanOrEqual(t0 + 25000)
		expect(st.untilMs).toBeLessThan(t0 + 27000)
		expect(await cat.recheckCredentials()).toBe(false)
		expect(api.recheckShuffleCredentials).toHaveBeenCalledTimes(1)
	})

	it("a 503 says the server's text and waits the body's retry_after_seconds", async () => {
		const cat = await loaded()
		api.recheckShuffleCredentials.mockImplementation(async () => {
			throw httpError(503, { success: false, message: CREDENTIALS_RATE_LIMITED_TEXT, code: "shuffle_rate_limited", retry_after_seconds: 12 }, { "retry-after": "40" })
		})
		const t0 = Date.now()
		expect(await cat.recheckCredentials()).toBe(false)
		const st = cat.credentialRecheck.value
		expect(st.message).toBe(CREDENTIALS_RATE_LIMITED_TEXT)
		expect(st.tone).toBe("warning")
		expect(st.untilMs).toBeGreaterThanOrEqual(t0 + 12000)
		expect(st.untilMs).toBeLessThan(t0 + 14000)
		expect(st.hidden).toBe(false)
		// nothing was merged
		expect(hiveEntry(cat)?.meta.shuffle?.credentials).toEqual([])
		expect(await cat.recheckCredentials()).toBe(false)
		expect(api.recheckShuffleCredentials).toHaveBeenCalledTimes(1)
	})

	it("any other failure the server answered says its message (before detail) and waits the server's 30 s window", async () => {
		const cat = await loaded()
		api.recheckShuffleCredentials.mockImplementation(async () => {
			throw httpError(502, { success: false, message: "Shuffle did not answer", detail: "ignored" })
		})
		const t0 = Date.now()
		expect(await cat.recheckCredentials()).toBe(false)
		expect(cat.credentialRecheck.value.message).toBe("Shuffle did not answer")
		expect(cat.credentialRecheck.value.tone).toBe("error")
		// the backend gives the same failure back for its window without asking Shuffle: no fresh attempt is offered
		expect(cat.credentialRecheck.value.untilMs).toBeGreaterThanOrEqual(t0 + 30000)
		expect(await cat.recheckCredentials()).toBe(false)
		expect(api.recheckShuffleCredentials).toHaveBeenCalledTimes(1)
	})

	it("a failure with no answer at all (the request never reached the server) sets no wait", async () => {
		const cat = await loaded()
		api.recheckShuffleCredentials.mockImplementation(async () => {
			throw new Error("Network Error")
		})
		expect(await cat.recheckCredentials()).toBe(false)
		expect(cat.credentialRecheck.value.tone).toBe("error")
		expect(cat.credentialRecheck.value.untilMs).toBe(0)
		expect(await cat.recheckCredentials()).toBe(false)
		expect(api.recheckShuffleCredentials).toHaveBeenCalledTimes(2)
	})

	it("records which control asked (its origin), so only that copy speaks the answer", async () => {
		const cat = await loaded()
		expect(cat.credentialRecheck.value.origin).toBeNull()
		await cat.recheckCredentials("rb-sh-recheck-a")
		expect(cat.credentialRecheck.value.origin).toBe("rb-sh-recheck-a")
	})

	it("a catalogue read in flight when the answer lands is not merged into: the catalogue is read again, and the older answer is dropped", async () => {
		const cat = await loaded()
		// a TTL / forced read already on its way, carrying the credentials as they were before the re-check
		let answerOld: (v: unknown) => void = () => {}
		api.shuffleStatus.mockImplementationOnce(
			() =>
				new Promise(resolve => {
					answerOld = resolve
				})
		)
		const inFlight = cat.load("shuffle", true)
		api.shuffleCatalogue.mockImplementation(async () => {
			const c = catalogue()
			c.apps = c.apps.map(a => (a.app_id === "app-thehive" ? { ...a, credentials: [{ id: "cred-9", label: "TheHive new" }], credential_setup_url: null } : a))
			return { data: c }
		})
		expect(await cat.recheckCredentials()).toBe(true)
		// the re-read (a new generation) carries the fresh credentials, and the validity belongs to it
		expect(hiveEntry(cat)?.meta.shuffle?.credentials).toEqual([{ id: "cred-9", label: "TheHive new" }])
		expect(cat.credentialChecks("app-thehive")).toEqual([{ id: "cred-9", label: "TheHive new", valid: true }])
		// the stale read answers last, with the old (empty) credentials: it is dropped
		api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogue() }))
		answerOld({ data: statusAnswer() })
		await inFlight
		expect(hiveEntry(cat)?.meta.shuffle?.credentials).toEqual([{ id: "cred-9", label: "TheHive new" }])
		expect(cat.credentialChecks("app-thehive")).not.toBeNull()
	})

	it("an answer listing the backend's maximum of apps may be cut, so nothing is emptied: the catalogue is read again", async () => {
		const cat = await loaded()
		const many = Array.from({ length: 200 }, (_, i) => ({ app_id: `app-x${i}`, name: `X${i}`, credentials: [], credential_required: true }))
		api.recheckShuffleCredentials.mockImplementation(async () => ({ data: recheckAnswer({ apps: many }) }))
		expect(await cat.recheckCredentials()).toBe(true)
		expect(api.shuffleCatalogue).toHaveBeenCalledTimes(2)
		// Wazuh's credential (not in the cut listing) is kept as the catalogue read says
		expect(catalogueApps(cat).find(a => a.app_id === "app-wazuh")?.credentials).toEqual([{ id: "w-old", label: "Wazuh old" }])
	})

	it("sB-1's 409 hides the control for that customer only, says the shared text, and sends nothing again", async () => {
		const cat = await loaded()
		api.recheckShuffleCredentials.mockImplementation(async () => {
			throw sharedRefusal()
		})
		expect(await cat.recheckCredentials()).toBe(false)
		expect(cat.credentialRecheck.value.hidden).toBe(true)
		expect(cat.credentialRecheck.value.message).toBe(SHARED)
		expect(await cat.recheckCredentials()).toBe(false)
		expect(api.recheckShuffleCredentials).toHaveBeenCalledTimes(1)
		// another customer is not hidden
		customer.value = "globex"
		await cat.load("shuffle")
		expect(cat.credentialRecheck.value.customer).toBe("globex")
		expect(cat.credentialRecheck.value.hidden).toBe(false)
		api.recheckShuffleCredentials.mockImplementation(async () => ({ data: recheckAnswer() }))
		expect(await cat.recheckCredentials()).toBe(true)
		expect(api.recheckShuffleCredentials.mock.calls[1][0]).toBe("globex")
	})

	it("the validity is gone after the next catalogue load, which carries none", async () => {
		const cat = await loaded()
		await cat.recheckCredentials()
		expect(cat.credentialChecks("app-thehive")).not.toBeNull()
		await cat.load("shuffle", true)
		expect(cat.credentialChecks("app-thehive")).toBeNull()
		// the message stays said
		expect(cat.credentialRecheck.value.message).toBe("Credentials re-checked in Shuffle")
	})

	it("reads the library again only when a row says some apps have no saved credential", async () => {
		const cat = await loaded()
		expect(api.library).toHaveBeenCalledTimes(1)
		await cat.recheckCredentials()
		expect(api.library).toHaveBeenCalledTimes(1)

		resetCatalog()
		api.recheckShuffleCredentials.mockClear()
		api.library.mockReset()
		const lib = libraryData()
		lib.templates = lib.templates.map((t, i) => (i === 0 ? { ...t, shuffle_unready_apps: ["TheHive 5"] } : t))
		api.library.mockImplementation(async () => ({ data: lib }))
		const again = await loaded()
		expect(api.library).toHaveBeenCalledTimes(1)
		await again.recheckCredentials()
		await vi.waitFor(() => expect(api.library).toHaveBeenCalledTimes(2))
	})

	it("asks nothing without a customer", async () => {
		const cat = useCatalog()
		cat.setShuffleCustomer(() => null)
		expect(await cat.recheckCredentials()).toBe(false)
		expect(api.recheckShuffleCredentials).not.toHaveBeenCalled()
		expect(cat.credentialRecheck.value.customer).toBeNull()
	})
})

describe("useCatalog: a credential re-check answering SB-14's 502 (SB-14D)", () => {
	it("says the server's retryable text as a warning, never an error, and waits the 30 s window", async () => {
		const cat = await loaded()
		api.recheckShuffleCredentials.mockImplementation(async () => {
			throw httpError(502, { success: false, message: ORG_FAMILY_UNKNOWN })
		})
		const t0 = Date.now()
		expect(await cat.recheckCredentials()).toBe(false)
		expect(cat.credentialRecheck.value.message).toBe(ORG_FAMILY_UNKNOWN)
		expect(cat.credentialRecheck.value.tone).toBe("warning")
		expect(cat.credentialRecheck.value.hidden).toBe(false)
		expect(cat.credentialRecheck.value.untilMs).toBeGreaterThanOrEqual(t0 + 30000)
	})
})
