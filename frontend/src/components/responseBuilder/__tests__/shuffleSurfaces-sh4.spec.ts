/**
 * SH4 on the browsing surfaces: a workflow row in the Apps & Actions browser (and the pick-mode workflow picker,
 * which renders the same rows) shows its steps with their risk; the Shuffle app's header, its card and head on the
 * Apps page, and its action's documentation say when Shuffle is refusing runs; a Shuffle block card says so too, a
 * non-Shuffle one never. Placing stays allowed.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import ActionDoc from "../ActionDoc.vue"
import AppsBrowser from "../AppsBrowser.vue"
import AppsPage from "../AppsPage.vue"
import PlaybookNode from "../PlaybookNode.vue"
import { resetMemoryPrefs } from "../prefs"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueAnswer, CHANGE_KEY, nodeTypesWithShuffle, shuffleDefs, statusAnswer, WF_READ_KEY, workflowsWithSteps } from "./fixtures/shuffle"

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
vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({ name: "Handle", props: { type: String, position: String, id: String, style: [String, Object] }, setup: () => () => h("span") }),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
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

const BLOCKED = statusAnswer(true, null, { runs_blocked: true, runs_blocked_reason: "the org is paused" })
const BLOCKED_TEXT = "Shuffle is refusing runs: the org is paused"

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
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsWithSteps() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: { success: true, message: "ok", environments: [] } }))
})

async function catalogLoaded() {
	const catalog = useCatalog()
	catalog.setShuffleCustomer(() => "acme")
	await catalog.loadAll()
	await catalog.load("shuffle")
	return catalog
}

async function browser(): Promise<VueWrapper> {
	const catalog = await catalogLoaded()
	const w = mount(AppsBrowser, { props: { catalog }, attachTo: document.body })
	await flushPromises()
	const header = w.find(`[data-app-header="shuffle"]`)
	if (header.find(".rb-cat-app-toggle").attributes("aria-expanded") !== "true") {
		await header.find(".rb-cat-app-toggle").trigger("click")
		await flushPromises()
	}
	return w
}

describe("apps browser (SH4)", () => {
	it("a workflow row sums its steps up in one line, and shows every step with app · action and risk on request", async () => {
		const w = await browser()
		const rowSel = `.rb-cat-row[data-entry-key="${WF_READ_KEY}"]`
		const summary = w.find(rowSel).find("[data-test='cat-steps-summary']")
		expect(summary.text()).toContain("3 steps · 1 change (needs approval) · 1 write")
		expect(w.find(rowSel).find("[data-test='shuffle-steps']").exists()).toBe(false)
		const toggle = w.find(rowSel).find("[data-test='cat-steps-toggle']")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		await toggle.trigger("click")
		await flushPromises()
		expect(w.find(rowSel).find("[data-test='cat-steps-toggle']").attributes("aria-expanded")).toBe("true")
		const steps = w.find(rowSel).find("[data-test='shuffle-steps']")
		expect(steps.exists()).toBe(true)
		expect(steps.text()).toContain("Look up IP")
		expect(steps.text()).toContain("OpenCTI · search")
		expect(steps.text()).toContain("TheHive 5 · create_case")
		expect(steps.text()).toContain("Read")
		expect(steps.text()).toContain("Writes")
		expect(steps.text()).toContain("Changes (needs approval)")
		// an action row carries no steps
		expect(w.find(`.rb-cat-row[data-entry-key="${CHANGE_KEY}"]`).find("[data-test='cat-steps-summary']").exists()).toBe(false)
		await w.find(rowSel).find("[data-test='cat-steps-toggle']").trigger("click")
		await flushPromises()
		expect(w.find(rowSel).find("[data-test='shuffle-steps']").exists()).toBe(false)
		w.unmount()
	})

	it("the Shuffle app's header warns while Shuffle refuses runs, and its rows can still be added", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: BLOCKED }))
		const w = await browser()
		const header = w.find(`[data-app-header="shuffle"]`)
		expect(header.find(".rb-cat-app-warn").text()).toBe(BLOCKED_TEXT)
		await w.find(`.rb-cat-row[data-entry-key="${CHANGE_KEY}"]`).find(".rb-cat-add").trigger("click")
		expect((w.emitted("add") ?? []).length).toBe(1)
		w.unmount()
	})

	it("no warning while runs are accepted", async () => {
		const w = await browser()
		expect(w.find(".rb-cat-app-warn").exists()).toBe(false)
		w.unmount()
	})
})

describe("apps page and documentation (SH4)", () => {
	it("the Shuffle card and its head show the runs-blocked banner", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: BLOCKED }))
		const catalog = await catalogLoaded()
		const grid = mount(AppsPage, { props: { catalog, appId: null, action: null }, attachTo: document.body })
		await flushPromises()
		expect(grid.find(`[data-app-card="shuffle"]`).find("[data-test='shuffle-runs-blocked']").text()).toContain(BLOCKED_TEXT)
		grid.unmount()
		const one = mount(AppsPage, { props: { catalog, appId: "shuffle", action: null }, attachTo: document.body })
		await flushPromises()
		expect(one.find(".rb-ap-app-head").find("[data-test='shuffle-runs-blocked']").text()).toContain(BLOCKED_TEXT)
		one.unmount()
	})

	it("a workflow's documentation lists its steps, and says Shuffle refuses runs", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: BLOCKED }))
		const catalog = await catalogLoaded()
		const entry = catalog.model.value.byKey.get(WF_READ_KEY)
		const app = catalog.model.value.apps.find(a => a.id === "shuffle") ?? null
		if (!entry) throw new Error("no workflow entry")
		const w = mount(ActionDoc, { props: { entry, app } })
		expect(w.text()).toContain("Workflow steps")
		expect(w.find("[data-test='shuffle-steps']").text()).toContain("OpenCTI · search")
		expect(w.find("[data-test='shuffle-runs-blocked']").text()).toContain(BLOCKED_TEXT)
	})
})

describe("block card (SH4)", () => {
	function card(def: PlaybookNodeType, shuffleRunsBlocked: string | null, zoom = 1) {
		return mount(PlaybookNode, {
			props: { id: "n1", data: { def, bindings: {}, result: null }, shuffleRunsBlocked, zoom }
		})
	}
	const shuffleDef = shuffleDefs().find(d => d.type === "shuffle_action_change")
	const plain: PlaybookNodeType = {
		type: "velociraptor_quarantine",
		label: "Quarantine",
		category: "response",
		description: "",
		icon: "carbon:locked",
		inputs: [],
		required_scopes: [],
		output_kind: "result",
		risk: "change"
	}

	it("a Shuffle block card says Shuffle refuses runs; a non-Shuffle one never does", () => {
		if (!shuffleDef) throw new Error("no def")
		expect(card(shuffleDef, BLOCKED_TEXT).find("[data-test='pb-runs-blocked']").text()).toBe(BLOCKED_TEXT)
		expect(card(shuffleDef, null).find("[data-test='pb-runs-blocked']").exists()).toBe(false)
		expect(card(plain, BLOCKED_TEXT).find("[data-test='pb-runs-blocked']").exists()).toBe(false)
	})
})
