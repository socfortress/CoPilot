/**
 * SB-1D: the Shuffle library for a customer whose Shuffle organization is shared with another customer (SB-1).
 * - The status says so: the note line is the server's `installed_note`, every row's installed tag reads "Not known for
 *   this customer", and no row offers Activate, Remove or "Ask an admin"; a preview is said at once, never asked for.
 * - The status didn't say so yet and Activate (or Remove) answers 409 `shuffle_org_shared`: a calm status line (no
 *   row error), the buttons go, no row keeps "In this customer's Shuffle", the note switches to the shared text and
 *   the catalogue is read again (every surface follows); a later page that knows the installed flags again brings
 *   them back. A preview answering that 409 does the same.
 * - Opt-in mode (PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG): the library's note is the status's own words, never "won't use it".
 * - A preview kept as shared is read again once the org is no longer refused.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { ShuffleLibraryResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { resetMemoryPrefs } from "../prefs"
import { SHARED_TAG } from "../shuffleLibrary"
import ShuffleLibrary from "../ShuffleLibrary.vue"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import {
	catalogueAnswer,
	nodeTypesWithShuffle,
	SHARED,
	SHARED_ALLOWED,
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
/** The library of a shared org: every installed flag unknown, and the fixed text why. */
function sharedPage(): { data: ShuffleLibraryResponse } {
	return page({ installed_unknown: true, installed_note: SHARED })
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
	api.shuffleStatus.mockImplementation(async () => ({ data: sharedStatus() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueAnswer() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: { success: true, message: "ok", environments: [] } }))
	api.shuffleLibrary.mockImplementation(async () => sharedPage())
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
function noChangeOffered(w: VueWrapper) {
	for (const t of ["activate", "deactivate", "ask-admin", "confirm"]) expect(w.find(`[data-test='shuffle-library-${t}']`).exists()).toBe(false)
}

describe("shuffleLibrary: a shared org the status names (SB-1D)", () => {
	it("says the server's note once, reads every row unknown, and offers no change (admin)", async () => {
		const w = await openLibrary()
		const note = w.find("[data-test='shuffle-library-installed-unknown']")
		expect(note.text()).toBe(SHARED)
		expect(note.attributes("data-shared")).toBe("true")
		const tags = w.findAll("[data-test='shuffle-library-installed-unknown-tag']")
		expect(tags).toHaveLength(2)
		for (const t of tags) expect(t.text()).toBe(SHARED_TAG)
		expect(w.find("[data-test='shuffle-library-not-activated']").exists()).toBe(false)
		noChangeOffered(w)
		expect(w.find("[data-test='shuffle-library-error']").exists()).toBe(false)
		w.unmount()
	})

	it("the same for a non-admin: no Ask an admin line", async () => {
		auth.admin = false
		const w = await openLibrary()
		expect(w.find("[data-test='shuffle-library-installed-unknown']").text()).toBe(SHARED)
		noChangeOffered(w)
		w.unmount()
	})

	it("offers no Show actions (the note says why), and never asks for a preview", async () => {
		const w = await openLibrary()
		expect(w.find("[data-test='shuffle-library-preview-toggle']").exists()).toBe(false)
		expect(w.find("[data-test='shuffle-library-preview-shared']").exists()).toBe(false)
		expect(api.shuffleLibraryPreview).not.toHaveBeenCalled()
		w.unmount()
	})
})

describe("shuffleLibrary: a 409 shuffle_org_shared on a change (SB-1D)", () => {
	beforeEach(() => {
		api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
		api.shuffleLibrary.mockImplementation(async () => page())
	})

	it("activate: a calm status line, no row error; the buttons go and the note turns shared", async () => {
		api.shuffleLibraryActivate.mockImplementation(async () => {
			throw sharedRefusal()
		})
		const w = await openLibrary()
		expect(w.find("[data-test='shuffle-library-installed-unknown']").exists()).toBe(false)
		await row(w, "lib-okta").find("[data-test='shuffle-library-activate']").trigger("click")
		await row(w, "lib-okta").find("[data-test='shuffle-library-confirm-activate']").trigger("click")
		await flushPromises()
		expect(api.shuffleLibraryActivate).toHaveBeenCalledTimes(1)
		expect(row(w, "lib-okta").find("[data-test='shuffle-library-status']").text()).toBe(SHARED)
		expect(row(w, "lib-okta").find("[data-test='shuffle-library-row-error']").exists()).toBe(false)
		noChangeOffered(w)
		expect(w.find("[data-test='shuffle-library-installed-unknown']").text()).toBe(SHARED)
		expect(w.findAll("[data-test='shuffle-library-installed-unknown-tag']")).toHaveLength(2)
		// the catalogue is read again, so the app card, the any-tool apps and the blocks follow
		expect(api.shuffleStatus).toHaveBeenCalledTimes(2)
		w.unmount()
	})

	it("deactivate does the same", async () => {
		api.shuffleLibrary.mockImplementation(async () => page({ apps: [{ ...ROWS[0], installed: true, app_id: "org-cs" }, ROWS[1]] }))
		api.shuffleLibraryDeactivate.mockImplementation(async () => {
			throw sharedRefusal()
		})
		const w = await openLibrary()
		await row(w, "lib-cs").find("[data-test='shuffle-library-deactivate']").trigger("click")
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-installed']").exists()).toBe(true)
		// the org turned shared while the page was open: the catalogue read again says so
		api.shuffleStatus.mockImplementation(async () => ({ data: sharedStatus() }))
		await row(w, "lib-cs").find("[data-test='shuffle-library-confirm-deactivate']").trigger("click")
		await flushPromises()
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-status']").text()).toBe(SHARED)
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-row-error']").exists()).toBe(false)
		noChangeOffered(w)
		// no row keeps an installed flag, its jump button or its credential setup
		expect(w.find("[data-test='shuffle-library-installed']").exists()).toBe(false)
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-installed-unknown-tag']").text()).toBe(SHARED_TAG)
		expect(w.find("[data-test='shuffle-library-installed-unknown']").text()).toBe(SHARED)
		expect(api.shuffleStatus).toHaveBeenCalledTimes(2)
		w.unmount()
	})

	it("a preview answering 409 shuffle_org_shared: the fixed text, no error or retry, and no change offered", async () => {
		api.shuffleLibraryPreview.mockImplementation(async () => {
			throw sharedRefusal()
		})
		const w = await openLibrary()
		await row(w, "lib-cs").find("[data-test='shuffle-library-preview-toggle']").trigger("click")
		await flushPromises()
		expect(api.shuffleLibraryPreview).toHaveBeenCalledTimes(1)
		const shared = row(w, "lib-cs").find("[data-test='shuffle-library-preview-shared']")
		expect(shared.text()).toBe(SHARED)
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-preview-error']").exists()).toBe(false)
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-preview-retry']").exists()).toBe(false)
		noChangeOffered(w)
		// the open one can still close; the others offer no Show actions
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-preview-toggle']").exists()).toBe(true)
		expect(row(w, "lib-okta").find("[data-test='shuffle-library-preview-toggle']").exists()).toBe(false)
		expect(api.shuffleStatus).toHaveBeenCalledTimes(2)
		w.unmount()
	})

	it("a later page that knows the installed flags clears the refusal: the buttons come back", async () => {
		api.shuffleLibraryActivate.mockImplementation(async () => {
			throw sharedRefusal()
		})
		const w = await openLibrary()
		await row(w, "lib-okta").find("[data-test='shuffle-library-activate']").trigger("click")
		await row(w, "lib-okta").find("[data-test='shuffle-library-confirm-activate']").trigger("click")
		await flushPromises()
		noChangeOffered(w)
		// the search again (Enter): a page with known installed flags
		const box = w.find("[data-test='shuffle-library-search']")
		await box.setValue("okta")
		await box.trigger("keydown", { key: "Enter" })
		await flushPromises()
		expect(w.findAll("[data-test='shuffle-library-activate']").length).toBeGreaterThan(0)
		expect(w.find("[data-test='shuffle-library-installed-unknown']").exists()).toBe(false)
		w.unmount()
	})
})

describe("shuffleLibrary: opt-in mode (SB-1D)", () => {
	it("the note is the status's own words, rows read unknown, and nothing says the org isn't used", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: sharedStatus(true) }))
		const w = await openLibrary()
		const note = w.find("[data-test='shuffle-library-installed-unknown']")
		expect(note.text()).toBe(SHARED_ALLOWED)
		expect(w.text()).not.toContain(SHARED)
		for (const t of w.findAll("[data-test='shuffle-library-installed-unknown-tag']")) expect(t.text()).toBe(SHARED_TAG)
		noChangeOffered(w)
		// its apps are used: their actions can be shown
		expect(w.findAll("[data-test='shuffle-library-preview-toggle']")).toHaveLength(2)
		w.unmount()
	})
})

describe("shuffleLibrary: a preview kept as shared (SB-1D)", () => {
	it("is read again once the org is no longer refused", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
		api.shuffleLibrary.mockImplementation(async () => page())
		api.shuffleLibraryPreview.mockImplementationOnce(async () => {
			throw sharedRefusal()
		})
		const { w, catalog } = await openLibraryWith()
		await row(w, "lib-cs").find("[data-test='shuffle-library-preview-toggle']").trigger("click")
		await flushPromises()
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-preview-shared']").exists()).toBe(true)
		// the customer got an org of its own: a page with known installed flags clears the refusal
		api.shuffleLibraryPreview.mockImplementation(async () => ({ data: { success: true, message: "ok", app: { name: "CrowdStrike Falcon", actions: [] } } }))
		const box = w.find("[data-test='shuffle-library-search']")
		await box.setValue("cs")
		await box.trigger("keydown", { key: "Enter" })
		await flushPromises()
		await catalog.reload("shuffle")
		await flushPromises()
		expect(api.shuffleLibraryPreview).toHaveBeenCalledTimes(2)
		expect(w.find("[data-test='shuffle-library-preview-shared']").exists()).toBe(false)
		w.unmount()
	})
})
