/**
 * SB-28D on the Apps page: the Shuffle app's head offers this customer's Shuffle notifications (read only), collapsed;
 * no other app does. Loading the catalogue asks nothing of them; opening reads them for the catalogue's Shuffle
 * customer. A shared org the catalogue already knows of is said in the section without asking.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import AppsPage from "../AppsPage.vue"
import { resetMemoryPrefs } from "../prefs"
import { SHARED_ORG_TEXT, SHUFFLE_APP_ID } from "../shuffle"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueWithCategories, nodeTypesWithShuffle, SHARED_ALLOWED, sharedStatus, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	shuffleStatus: vi.fn(),
	shuffleCatalogue: vi.fn(),
	shuffleWorkflows: vi.fn(),
	shuffleEnvironments: vi.fn(),
	shuffleDatastoreCategories: vi.fn(),
	shuffleDatastoreKeys: vi.fn(),
	shuffleNotifications: vi.fn()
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
const mounted: VueWrapper[] = []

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
	api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueWithCategories() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: { success: true, message: "ok", environments: [] } }))
	api.shuffleNotifications.mockImplementation(async () => ({
		data: { success: true, message: "1", notifications: [{ id: "n1", title: "Workflow failed", severity: "high", read: false }], listed: 1, unread_count: 1 }
	}))
})
afterEach(() => {
	for (const w of mounted.splice(0)) w.unmount()
	document.body.innerHTML = ""
})
afterAll(() => vi.unstubAllGlobals())

async function render(appId: string | null): Promise<{ w: VueWrapper; catalog: ReturnType<typeof useCatalog> }> {
	const catalog = useCatalog()
	catalog.setShuffleCustomer(() => "acme")
	await catalog.loadAll()
	await catalog.load("shuffle")
	const w = mount(AppsPage, { props: { catalog, appId, action: null }, attachTo: document.body })
	mounted.push(w)
	await flushPromises()
	return { w, catalog }
}

describe("appsPage: the Shuffle notifications (SB-28D)", () => {
	it("are on the Shuffle app's head, collapsed, and the catalogue's load asks nothing of them", async () => {
		const { w } = await render(SHUFFLE_APP_ID)
		const toggle = w.find(".rb-ap-app-head [data-test='sn-toggle']")
		expect(toggle.exists()).toBe(true)
		expect(toggle.text()).toContain("Shuffle notifications")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		expect(api.shuffleNotifications).not.toHaveBeenCalled()
	})

	it("opening reads them for the catalogue's Shuffle customer", async () => {
		const { w } = await render(SHUFFLE_APP_ID)
		await w.find("[data-test='sn-toggle']").trigger("click")
		await flushPromises()
		expect(api.shuffleNotifications).toHaveBeenCalledTimes(1)
		expect(api.shuffleNotifications.mock.calls[0].slice(0, 2)).toEqual(["acme", 20])
		expect(w.find("[data-test='sn-title']").text()).toBe("Workflow failed")
	})

	it("are on no other app's page", async () => {
		const { w, catalog } = await render(null)
		const other = catalog.model.value.apps.find(a => a.id !== SHUFFLE_APP_ID)
		if (!other) throw new Error("no other app")
		await w.setProps({ appId: other.id })
		await flushPromises()
		expect(w.find("[data-test='sn']").exists()).toBe(false)
	})

	it("a shared org the catalogue knows of is said without asking (even one blocks may use)", async () => {
		for (const usable of [false, true]) {
			resetCatalog()
			api.shuffleStatus.mockImplementation(async () => ({ data: sharedStatus(usable) }))
			const { w } = await render(SHUFFLE_APP_ID)
			await w.find("[data-test='sn-toggle']").trigger("click")
			await flushPromises()
			const shared = w.find("[data-test='sn-shared']").text()
			expect(shared).toBe(usable ? SHARED_ORG_TEXT : sharedStatus(false).reason)
			expect(shared).not.toBe(SHARED_ALLOWED)
			expect(api.shuffleNotifications).not.toHaveBeenCalled()
			w.unmount()
		}
	})
})
