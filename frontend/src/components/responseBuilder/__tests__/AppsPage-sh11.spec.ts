/**
 * SH11 on the Apps page. Every app is counted in exactly one of Ready and Needs setup (the Shuffle app and the ten
 * "any tool" apps, not read yet, are Needs setup), so the tabs add up to All. With no customer known, the Shuffle
 * status says where one comes from and every place that says it offers "Open Start · run inputs": the any-tool
 * notice, the Shuffle card, the open app's head, its list and its library, each emitting `open-run-inputs`.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import AppsPage from "../AppsPage.vue"
import { NO_SHUFFLE_CUSTOMER } from "../catalog"
import { resetMemoryPrefs } from "../prefs"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueWithCategories, nodeTypesWithShuffle, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"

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
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", $onAction: () => () => {} }) }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
// the library is its own spec's: here only that it is handed the editor's run-inputs opener
vi.mock("../ShuffleLibrary.vue", () => ({
	default: defineComponent({
		name: "ShuffleLibrary",
		props: { catalog: Object, openRunInputs: Function },
		setup: props => () =>
			h("button", { "data-test": "library-stub-open", onClick: () => (props.openRunInputs as (() => void) | undefined)?.() }, "library")
	})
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
})
afterAll(() => vi.unstubAllGlobals())

async function render(customer: string | null, props: Record<string, unknown> = {}): Promise<VueWrapper> {
	const catalog = useCatalog()
	catalog.setShuffleCustomer(() => customer)
	await catalog.loadAll()
	const w = mount(AppsPage, { props: { catalog, appId: null, action: null, ...props }, attachTo: document.body })
	await flushPromises()
	return w
}

function count(text: string): number {
	// a tab reads its name, then its count in a badge ("Needs setup 12")
	return Number(/(\d+)$/.exec(text)?.[1])
}

describe("appsPage: tab counts (SH11)", () => {
	it("counts Shuffle and the any-tool apps, not read yet, under Needs setup: Ready + Needs setup = All", async () => {
		const w = await render("acme")
		const tabs = w.findAll("[role=tab]")
		const [all, ready, needs] = tabs.map(t => count(t.text()))
		expect(ready + needs).toBe(all)
		expect(needs).toBeGreaterThanOrEqual(11)
		await tabs[2].trigger("click")
		const panel = w.find("[role=tabpanel]")
		expect(panel.find("[data-app-card='shuffle']").exists()).toBe(true)
		// the any-tool section is listed there (its notice: this customer's Shuffle isn't read yet)
		expect(panel.find("section[data-section='any']").exists()).toBe(true)
		await tabs[1].trigger("click")
		expect(w.find("[role=tabpanel] [data-app-card='shuffle']").exists()).toBe(false)
		expect(w.find("[role=tabpanel] section[data-section='any']").exists()).toBe(false)
		w.unmount()
	})

	it("reads All (21) / Ready (9) / Needs setup (12): the eleven Shuffle apps and the fixture's degraded Velociraptor", async () => {
		const w = await render("acme")
		expect(w.findAll("[role=tab]").map(t => t.text())).toEqual(["All apps 21", "Ready 9", "Needs setup 12"])
		w.unmount()
	})
})

describe("appsPage: no customer offers Start · run inputs (SH11)", () => {
	it("the any-tool notice says where the customer comes from, and its button emits open-run-inputs", async () => {
		const w = await render(null)
		const notice = w.find("section[data-section='any'] [data-test='any-tool-notice']")
		expect(notice.text()).toContain(NO_SHUFFLE_CUSTOMER)
		const btn = notice.find("[data-test='any-tool-load']")
		expect(btn.text()).toBe("Open Start · run inputs")
		await btn.trigger("click")
		expect(w.emitted("open-run-inputs")).toHaveLength(1)
		expect(api.shuffleStatus).not.toHaveBeenCalled()
		w.unmount()
	})

	it("the Shuffle card's button emits open-run-inputs", async () => {
		const w = await render(null)
		const card = w.find("[data-app-card='shuffle']")
		expect(card.text()).toContain(NO_SHUFFLE_CUSTOMER)
		await card.find("[data-test='ap-open-run-inputs']").trigger("click")
		expect(w.emitted("open-run-inputs")).toHaveLength(1)
		w.unmount()
	})

	it("the open Shuffle app: one button in its head (none repeated in the list beside it), and one in its library", async () => {
		const w = await render(null, { appId: "shuffle" })
		expect(w.findAll("[data-test='ap-open-run-inputs']")).toHaveLength(1)
		await w.find(".rb-ap-app-head [data-test='ap-open-run-inputs']").trigger("click")
		expect(w.emitted("open-run-inputs")).toHaveLength(1)
		expect(w.find(".rb-ap-list [data-test='cat-open-run-inputs']").exists()).toBe(false)
		// the list still says where the customer comes from, as text
		expect(w.find(".rb-ap-list").text()).toContain("Start · run inputs")
		await w.find("[data-test='library-stub-open']").trigger("click")
		expect(w.emitted("open-run-inputs")).toHaveLength(2)
		w.unmount()
	})

	it("with a customer there is no such button", async () => {
		const w = await render("acme")
		expect(w.find("[data-test='ap-open-run-inputs']").exists()).toBe(false)
		expect(w.find("[data-test='any-tool-load']").text()).toBe("Load acme's tools")
		w.unmount()
	})
})
