/**
 * SB-1D in the Apps & Actions sidebar (AppsBrowser, its CatalogRow headers): a customer whose Shuffle organization is
 * shared with another customer. The Shuffle header reads "Not available for this customer" with the server's fixed
 * text and no Retry (asking again gives the same answer), never "Not available: …" or "Couldn't load"; none of the
 * org's actions is listed; nothing about the org (an id) is shown. A failed refresh still offers Retry.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import AppsBrowser from "../AppsBrowser.vue"
import { resetMemoryPrefs } from "../prefs"
import { SHARED_ORG_STATUS } from "../shuffle"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueAnswer, nodeTypesWithShuffle, READ_KEY, SHARED, sharedRefusal, sharedStatus, workflowsAnswer } from "./fixtures/shuffle"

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

/** An org id the status would never carry: proof that none reaches the sidebar. */
const ORG_ID = "5f0b3c2a-9d1e-4b7a-8c6d-1e2f3a4b5c6d"

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	for (const f of Object.values(api)) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesWithShuffle() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: { ...sharedStatus(), org_id: ORG_ID } }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueAnswer() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: { success: true, message: "ok", environments: [] } }))
})
afterAll(() => vi.unstubAllGlobals())

async function render(): Promise<VueWrapper> {
	const catalog = useCatalog()
	catalog.setShuffleCustomer(() => "acme")
	await catalog.loadAll()
	const w = mount(AppsBrowser, { props: { catalog }, attachTo: document.body })
	await flushPromises()
	return w
}
function header(w: VueWrapper) {
	return w.find(`[data-app-header="shuffle"]`)
}
async function openShuffle(w: VueWrapper) {
	await header(w).find(".rb-cat-app-toggle").trigger("click")
	await flushPromises()
}

describe("appsBrowser: a shared Shuffle org (SB-1D)", () => {
	it("the header reads Not available for this customer, the fixed text, and no Retry", async () => {
		const w = await render()
		await openShuffle(w)
		const head = header(w)
		expect(head.text()).toContain(SHARED_ORG_STATUS)
		expect(w.text()).toContain(SHARED)
		expect(head.text()).not.toContain("Not available:")
		expect(head.text()).not.toContain("Couldn't load")
		expect(head.find(".rb-cat-retry").exists()).toBe(false)
		// none of the org's actions is listed or asked for
		expect(w.find(`.rb-cat-row[data-entry-key="${READ_KEY}"]`).exists()).toBe(false)
		expect(api.shuffleCatalogue).not.toHaveBeenCalled()
		expect(w.text()).not.toContain(ORG_ID)
		w.unmount()
	})

	it("a 409 shuffle_org_shared on the status reads the same", async () => {
		api.shuffleStatus.mockImplementation(async () => {
			throw sharedRefusal()
		})
		const w = await render()
		await openShuffle(w)
		expect(header(w).text()).toContain(SHARED_ORG_STATUS)
		expect(header(w).find(".rb-cat-retry").exists()).toBe(false)
		expect(header(w).text()).not.toContain("Couldn't load")
		w.unmount()
	})

	it("a refresh that fails still offers Retry, and the org still reads shared", async () => {
		const catalog = useCatalog()
		catalog.setShuffleCustomer(() => "acme")
		await catalog.loadAll()
		await catalog.load("shuffle")
		api.shuffleStatus.mockImplementation(async () => {
			throw Object.assign(new Error("Request failed with status code 502"), {
				response: { status: 502, data: { success: false, message: "Shuffle timed out" } }
			})
		})
		await catalog.reload("shuffle")
		const w = mount(AppsBrowser, { props: { catalog }, attachTo: document.body })
		await flushPromises()
		await openShuffle(w)
		expect(header(w).text()).toContain(SHARED_ORG_STATUS)
		expect(header(w).find(".rb-cat-retry").exists()).toBe(true)
		w.unmount()
	})
})
