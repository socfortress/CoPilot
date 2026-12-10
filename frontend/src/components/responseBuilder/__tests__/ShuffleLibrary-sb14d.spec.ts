/**
 * SB-14D: the Shuffle library when CoPilot couldn't confirm that the customer's Shuffle organization has no
 * sub-organizations (SB-14's ORG_FAMILY_UNKNOWN, retryable):
 * - the search's `installed_note` carrying that text is said as sent, in place of the generic "couldn't list its apps"
 *   line (any other note keeps the generic line);
 * - an add or a remove answering 502 with that text is a calm status line on the row, never a red row error (any other
 *   502 stays an error).
 */
import type { VueWrapper } from "@vue/test-utils"
import type { ShuffleLibraryResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { resetMemoryPrefs } from "../prefs"
import { ORG_FAMILY_UNKNOWN } from "../shuffle"
import { INSTALLED_UNKNOWN_TEXT } from "../shuffleLibrary"
import ShuffleLibrary from "../ShuffleLibrary.vue"
import { resetCatalog, useCatalog } from "../useCatalog"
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
	shuffleEnvironments: vi.fn(),
	shuffleLibrary: vi.fn(),
	shuffleLibraryActivate: vi.fn(),
	shuffleLibraryPreview: vi.fn(),
	shuffleLibraryDeactivate: vi.fn()
}))
const auth = vi.hoisted(() => ({ admin: true }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({
	useAuthStore: () => ({
		userName: "ana",
		$onAction: () => () => {},
		get isAdmin() {
			return auth.admin
		}
	})
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterAll(() => vi.unstubAllGlobals())

const ROWS = [
	{ library_id: "lib-cs", name: "CrowdStrike Falcon", description: "EDR", categories: ["EDR"], installed: false, app_id: null, actions_count: 12 },
	{ library_id: "lib-okta", name: "Okta", description: "Identity provider", categories: ["IAM"], installed: false, app_id: null, actions_count: 30 }
]

function page(over: Partial<ShuffleLibraryResponse> = {}): { data: ShuffleLibraryResponse } {
	return { data: { success: true, message: "ok", apps: ROWS, total: 2, page: 0, has_more: false, ...over } }
}
/** The library when Shuffle couldn't confirm the org's family: still browsable, every installed flag unknown. */
function unconfirmedPage(): { data: ShuffleLibraryResponse } {
	return page({ installed_unknown: true, installed_note: ORG_FAMILY_UNKNOWN })
}
/** SB-14's 502 on an add or remove: Shuffle couldn't confirm the org's family. */
function familyUnknown(): Error {
	return Object.assign(new Error("Request failed with status code 502"), {
		response: { status: 502, data: { success: false, message: ORG_FAMILY_UNKNOWN } }
	})
}

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	auth.admin = true
	for (const f of Object.values(api)) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesWithShuffle() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueAnswer() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: { success: true, message: "ok", environments: [] } }))
	api.shuffleLibrary.mockImplementation(async () => unconfirmedPage())
})
afterEach(() => {
	document.body.innerHTML = ""
})

async function openLibrary(): Promise<VueWrapper> {
	return (await openLibraryWith()).w
}
async function openLibraryWith(): Promise<{ w: VueWrapper; catalog: ReturnType<typeof useCatalog> }> {
	const catalog = useCatalog()
	catalog.setShuffleCustomer(() => "acme")
	await catalog.loadAll()
	await catalog.load("shuffle")
	const w = mount(ShuffleLibrary, { props: { catalog }, attachTo: document.body })
	await w.find("[data-test='shuffle-library-toggle']").trigger("click")
	await flushPromises()
	return { w, catalog }
}

function row(w: VueWrapper, id: string) {
	return w.find(`[data-library-id="${id}"]`)
}

async function clickActivate(w: VueWrapper, id: string) {
	await row(w, id).find("[data-test='shuffle-library-activate']").trigger("click")
	await row(w, id).find("[data-test='shuffle-library-confirm-activate']").trigger("click")
	await flushPromises()
}
async function clickDeactivate(w: VueWrapper, id: string) {
	await row(w, id).find("[data-test='shuffle-library-deactivate']").trigger("click")
	await row(w, id).find("[data-test='shuffle-library-confirm-deactivate']").trigger("click")
	await flushPromises()
}

describe("shuffleLibrary: the installed note when Shuffle couldn't confirm the org's family (SB-14D)", () => {
	it("says the server's retryable text as sent, not the generic line", async () => {
		const w = await openLibrary()
		const note = w.find("[data-test='shuffle-library-installed-unknown']")
		expect(note.text()).toBe(ORG_FAMILY_UNKNOWN)
		expect(note.attributes("data-unconfirmed")).toBe("true")
		expect(note.attributes("data-shared")).toBeUndefined()
		expect(w.text()).not.toContain(INSTALLED_UNKNOWN_TEXT)
		expect(w.find("[data-test='shuffle-library-error']").exists()).toBe(false)
		w.unmount()
	})

	it("the same while the status itself says it (available: false)", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer(false, ORG_FAMILY_UNKNOWN) }))
		const w = await openLibrary()
		const note = w.find("[data-test='shuffle-library-installed-unknown']")
		expect(note.text()).toBe(ORG_FAMILY_UNKNOWN)
		expect(note.text()).not.toContain("isn't set up")
		expect(w.text()).not.toContain(INSTALLED_UNKNOWN_TEXT)
		w.unmount()
	})

	it("any other note keeps the generic line", async () => {
		api.shuffleLibrary.mockImplementation(async () => page({ installed_unknown: true, installed_note: "Shuffle didn't answer" }))
		const w = await openLibrary()
		const note = w.find("[data-test='shuffle-library-installed-unknown']")
		expect(note.text()).toBe(INSTALLED_UNKNOWN_TEXT)
		expect(note.attributes("data-unconfirmed")).toBeUndefined()
		w.unmount()
	})
})

describe("shuffleLibrary: an add or remove answering SB-14's 502 (SB-14D)", () => {
	beforeEach(() => {
		api.shuffleLibrary.mockImplementation(async () => page({ apps: [{ ...ROWS[0], installed: true, app_id: "org-cs" }, ROWS[1]] }))
	})

	it("activate: a calm status line in the server's words, no row error", async () => {
		api.shuffleLibraryActivate.mockImplementation(async () => {
			throw familyUnknown()
		})
		const w = await openLibrary()
		await clickActivate(w, "lib-okta")
		expect(api.shuffleLibraryActivate).toHaveBeenCalledTimes(1)
		const status = row(w, "lib-okta").find("[data-test='shuffle-library-status']")
		expect(status.text()).toBe(ORG_FAMILY_UNKNOWN)
		expect(status.attributes("role")).toBe("status")
		expect(row(w, "lib-okta").find("[data-test='shuffle-library-row-error']").exists()).toBe(false)
		// nothing was added: the row still reads not activated
		expect(row(w, "lib-okta").find("[data-test='shuffle-library-not-activated']").exists()).toBe(true)
		w.unmount()
	})

	it("deactivate: the same", async () => {
		api.shuffleLibraryDeactivate.mockImplementation(async () => {
			throw familyUnknown()
		})
		const w = await openLibrary()
		await clickDeactivate(w, "lib-cs")
		expect(api.shuffleLibraryDeactivate).toHaveBeenCalledTimes(1)
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-status']").text()).toBe(ORG_FAMILY_UNKNOWN)
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-row-error']").exists()).toBe(false)
		// nothing was removed
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-installed']").exists()).toBe(true)
		w.unmount()
	})

	it("any other 502 stays a row error", async () => {
		api.shuffleLibraryActivate.mockImplementation(async () => {
			throw Object.assign(new Error("502"), { response: { status: 502, data: { success: false, message: "Shuffle didn't answer" } } })
		})
		const w = await openLibrary()
		await clickActivate(w, "lib-okta")
		expect(row(w, "lib-okta").find("[data-test='shuffle-library-row-error']").text()).toBe("Shuffle didn't answer")
		expect(row(w, "lib-okta").find("[data-test='shuffle-library-status']").exists()).toBe(false)
		w.unmount()
	})
})
