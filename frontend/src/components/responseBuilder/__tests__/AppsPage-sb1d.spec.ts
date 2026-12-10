/**
 * SB-1D on the Apps page: a customer whose Shuffle organization is shared with another customer. The Shuffle card
 * reads "Not available for this customer" under Needs setup with the server's fixed text as its one note and no
 * Retry; the "any tool" section says that text once, with no "Try again" (only a failed refresh offers one, and says
 * so); the open Shuffle app's head says the same.
 * Nothing about the org (an id) is ever shown.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import AppsPage from "../AppsPage.vue"
import { resetMemoryPrefs } from "../prefs"
import { ORG_FAMILY_UNKNOWN, SHARED_ORG_STATUS } from "../shuffle"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueWithCategories, nodeTypesWithShuffle, SHARED, sharedStatus, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"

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
const size = vi.hoisted(() => ({ width: null as null | { value: number } }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", isAdmin: true, $onAction: () => () => {} }) }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
// the library is its own spec's (ShuffleLibrary-sb1d)
vi.mock("../ShuffleLibrary.vue", () => ({
	default: defineComponent({ name: "ShuffleLibrary", props: { catalog: Object, openRunInputs: Function }, setup: () => () => h("div", "library") })
}))
vi.mock("@vueuse/core", async importOriginal => {
	const { ref } = await import("vue")
	size.width = ref(0)
	return {
		...(await importOriginal<typeof import("@vueuse/core")>()),
		useElementSize: () => ({ width: size.width, height: ref(0) })
	}
})

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})

/** An org id the status would never carry: proof that none reaches the page. */
const ORG_ID = "5f0b3c2a-9d1e-4b7a-8c6d-1e2f3a4b5c6d"

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	if (size.width) size.width.value = 1200
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesWithShuffle() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: sharedStatus() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueWithCategories() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: { success: true, message: "ok", environments: [] } }))
})
afterAll(() => vi.unstubAllGlobals())

async function render(props: Record<string, unknown> = {}): Promise<VueWrapper> {
	const catalog = useCatalog()
	catalog.setShuffleCustomer(() => "acme")
	await catalog.loadAll()
	await catalog.load("shuffle")
	const w = mount(AppsPage, { props: { catalog, appId: null, action: null, ...props }, attachTo: document.body })
	await flushPromises()
	return w
}

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i

describe("appsPage: a shared Shuffle org (SB-1D)", () => {
	it("the Shuffle card reads Not available for this customer, its one note the fixed text, and no Retry", async () => {
		const w = await render()
		const card = w.find("[data-app-card='shuffle']")
		expect(card.find(".rb-ap-status-text").text()).toBe(SHARED_ORG_STATUS)
		expect(card.findAll(".rb-ap-note").map(n => n.text())).toEqual([SHARED])
		expect(card.find(".rb-ap-retry").exists()).toBe(false)
		expect(card.text()).not.toContain("Not available:")
		expect(card.text()).not.toContain("Couldn't load")
		w.unmount()
	})

	it("is listed under Needs setup, not Ready", async () => {
		const w = await render()
		const tabs = w.findAll("[role=tab]")
		await tabs[2].trigger("click")
		expect(w.find("[role=tabpanel] [data-app-card='shuffle']").exists()).toBe(true)
		await tabs[1].trigger("click")
		expect(w.find("[role=tabpanel] [data-app-card='shuffle']").exists()).toBe(false)
		w.unmount()
	})

	it("the any-tool section says the fixed text once, with no Try again", async () => {
		const w = await render()
		const notice = w.find("section[data-section='any'] [data-test='any-tool-notice']")
		expect(notice.exists()).toBe(true)
		expect(notice.text()).toBe(SHARED)
		expect(notice.find("[data-test='any-tool-load']").exists()).toBe(false)
		// one line, never ten cards
		expect(w.findAll("section[data-section='any'] .rb-ap-card")).toHaveLength(0)
		w.unmount()
	})

	it("the open Shuffle app's head says the same, with no Retry, and nothing of the org", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: { ...sharedStatus(), org_id: ORG_ID } }))
		const w = await render({ appId: "shuffle" })
		const head = w.find(".rb-ap-app-head")
		expect(head.find(".rb-ap-status-text").text()).toBe(SHARED_ORG_STATUS)
		expect(head.findAll(".rb-ap-note").map(n => n.text())).toContain(SHARED)
		expect(head.find(".rb-ap-retry").exists()).toBe(false)
		expect(w.text()).not.toContain(ORG_ID)
		expect(UUID.test(w.text())).toBe(false)
		w.unmount()
	})

	it("a failed refresh: the any-tool notice says why Try again is offered", async () => {
		const catalog = useCatalog()
		catalog.setShuffleCustomer(() => "acme")
		await catalog.loadAll()
		await catalog.load("shuffle")
		const w = mount(AppsPage, { props: { catalog, appId: null, action: null }, attachTo: document.body })
		await flushPromises()
		api.shuffleStatus.mockImplementation(async () => {
			throw Object.assign(new Error("Request failed with status code 502"), {
				response: { status: 502, data: { success: false, message: "Shuffle timed out" } }
			})
		})
		await catalog.reload("shuffle")
		await flushPromises()
		const notice = w.find("section[data-section='any'] [data-test='any-tool-notice']")
		expect(notice.text()).toContain(SHARED)
		expect(notice.text()).toContain("Couldn't refresh: Shuffle timed out")
		expect(notice.find("[data-test='any-tool-load']").text()).toContain("Try again")
		w.unmount()
	})
})

describe("appsPage: Shuffle couldn't confirm the org's sub-organizations (SB-14D)", () => {
	beforeEach(() => {
		api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer(false, ORG_FAMILY_UNKNOWN) }))
	})

	it("the any-tool notice says the server's text, with a Try again that asks Shuffle again", async () => {
		const w = await render()
		const notice = w.find("section[data-section='any'] [data-test='any-tool-notice']")
		expect(notice.text()).toContain(ORG_FAMILY_UNKNOWN)
		expect(notice.text()).not.toContain("Not available")
		const again = notice.find("[data-test='any-tool-load']")
		expect(again.text()).toContain("Try again")
		const before = api.shuffleStatus.mock.calls.length
		await again.trigger("click")
		await flushPromises()
		expect(api.shuffleStatus.mock.calls.length).toBe(before + 1)
		w.unmount()
	})

	it("the Shuffle card shows the text with Retry, never 'Not available:' or a setup wording", async () => {
		const w = await render()
		const card = w.find("[data-app-card='shuffle']")
		expect(card.find(".rb-ap-status-text").text()).toBe(ORG_FAMILY_UNKNOWN)
		expect(card.find(".rb-ap-retry").exists()).toBe(true)
		expect(card.text()).not.toContain("Not available")
		expect(card.text()).not.toContain(SHARED_ORG_STATUS)
		expect(card.text()).not.toContain("isn't set up")
		// nothing more of the org is asked while it is unconfirmed
		expect(api.shuffleCatalogue).not.toHaveBeenCalled()
		w.unmount()
	})
})
