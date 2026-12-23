/**
 * SH2: the Shuffle app in the Apps & Actions browser. Its header reads "Open to load …" until it is opened;
 * opening it reads the customer's Shuffle; its rows show each action with its risk badge and its egress via
 * Shuffle; "+" adds the block type of the action's risk; the Shuffle workflow tile is there only with the app;
 * no customer and an unavailable Shuffle read as text.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import AppsBrowser from "../AppsBrowser.vue"
import { resetMemoryPrefs } from "../prefs"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData, nodeTypesData } from "./fixtures/catalogSources"
import { catalogueAnswer, CHANGE_KEY, nodeTypesWithShuffle, READ_KEY, statusAnswer, WF_CHANGE_KEY, WF_READ_KEY, workflowsAnswer, WRITE_KEY } from "./fixtures/shuffle"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	shuffleStatus: vi.fn(),
	shuffleCatalogue: vi.fn(),
	shuffleWorkflows: vi.fn()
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
})

afterAll(() => vi.unstubAllGlobals())

async function render(customer: string | null = "acme"): Promise<VueWrapper> {
	const catalog = useCatalog()
	catalog.setShuffleCustomer(() => customer)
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

function row(w: VueWrapper, key: string) {
	return w.find(`.rb-cat-row[data-entry-key="${key}"]`)
}

function badges(w: VueWrapper, key: string): string[] {
	return row(w, key)
		.findAll(".rb-cat-badge")
		.map(b => b.text())
}

describe("appsBrowser: Shuffle", () => {
	it("shows the Shuffle app, not asked for until it is opened", async () => {
		const w = await render()
		expect(header(w).exists()).toBe(true)
		expect(header(w).text()).toContain("Shuffle")
		// folded, the row says its state in a word; what opening does is the tag's title (and the app's line once open)
		expect(header(w).find("[data-test=cat-app-state]").attributes("title")).toContain("Open to load acme's Shuffle apps")
		expect(api.shuffleStatus).not.toHaveBeenCalled()
		w.unmount()
	})

	it("opening it reads the customer's Shuffle and lists the actions with their risk badges", async () => {
		const w = await render()
		await openShuffle(w)
		expect(api.shuffleStatus).toHaveBeenCalledWith("acme", expect.anything())
		expect(api.shuffleCatalogue).toHaveBeenCalledTimes(1)
		expect(header(w).text()).toContain("Ready")
		expect(row(w, READ_KEY).find(".rb-cat-name").text()).toBe("Get case")
		expect(row(w, READ_KEY).find(".rb-cat-ident").text()).toBe("get_case")
		expect(badges(w, READ_KEY)).toContain("Read")
		expect(badges(w, READ_KEY)).toContain("Sends data to TheHive 5 via Shuffle")
		expect(badges(w, WRITE_KEY)).toContain("Writes")
		expect(badges(w, CHANGE_KEY)).toContain("Changes (needs approval)")
		expect(row(w, WF_READ_KEY).exists()).toBe(true)
		expect(w.text()).not.toMatch(/…/)
		w.unmount()
	})

	it("+ adds the block type of the action's risk", async () => {
		const w = await render()
		await openShuffle(w)
		await row(w, READ_KEY).find(".rb-cat-add").trigger("click")
		await row(w, CHANGE_KEY).find(".rb-cat-add").trigger("click")
		const added = (w.emitted("add") ?? []).map(e => (e[0] as { nodeType: string }).nodeType)
		expect(added).toEqual(["shuffle_action_read", "shuffle_action_change"])
		w.unmount()
	})

	it("+ on a workflow row adds the workflow block of its risk, with its id", async () => {
		const w = await render()
		await openShuffle(w)
		await row(w, WF_READ_KEY).find(".rb-cat-add").trigger("click")
		await row(w, WF_CHANGE_KEY).find(".rb-cat-add").trigger("click")
		const added = (w.emitted("add") ?? []).map(e => e[0] as { nodeType: string; preset: { bindings: Record<string, unknown> } })
		expect(added.map(e => e.nodeType)).toEqual(["shuffle_workflow_read", "shuffle_workflow_change"])
		expect(added[0].preset.bindings.workflow_id).toBe("wf-1")
		expect(badges(w, WF_CHANGE_KEY)).toContain("Changes (needs approval)")
		w.unmount()
	})

	it("a search reads Shuffle too, so its actions are found with the rest", async () => {
		const w = await render()
		await w.find("input").setValue("thehive")
		await new Promise(r => setTimeout(r, 200))
		await flushPromises()
		expect(api.shuffleStatus).toHaveBeenCalledTimes(1)
		expect(row(w, READ_KEY).exists()).toBe(true)
		w.unmount()
	})

	it("offers the Shuffle workflow tile only with the app", async () => {
		const w = await render()
		expect(w.findAll(".rb-tile").some(t => t.find(".rb-tile-name").text() === "Shuffle")).toBe(true)
		w.unmount()
		resetCatalog()
		api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesData() }))
		const plain = await render()
		expect(plain.findAll(".rb-tile").some(t => t.find(".rb-tile-name").text() === "Shuffle")).toBe(false)
		expect(header(plain).exists()).toBe(false)
		plain.unmount()
	})

	it("the tile opens the app on its workflows", async () => {
		const w = await render()
		const tile = w.findAll(".rb-tile").find(t => t.find(".rb-tile-name").text() === "Shuffle")
		// jsdom has no scrollIntoView: record which row it is asked of
		const scrolledTo: string[] = []
		Object.defineProperty(Element.prototype, "scrollIntoView", {
			configurable: true,
			writable: true,
			value(this: HTMLElement) {
				scrolledTo.push(this.dataset.rowKey || "")
			}
		})
		try {
			await tile?.trigger("click")
			await flushPromises()
		} finally {
			Reflect.deleteProperty(Element.prototype, "scrollIntoView")
		}
		expect(scrolledTo).toEqual(["app:shuffle"])
		expect(api.shuffleStatus).toHaveBeenCalledTimes(1)
		expect(row(w, WF_READ_KEY).exists()).toBe(true)
		w.unmount()
	})

	it("asks for a customer when none is known, and asks Shuffle nothing", async () => {
		const w = await render(null)
		expect(header(w).text()).toContain("Pick a customer to see its Shuffle apps")
		await openShuffle(w)
		expect(api.shuffleStatus).not.toHaveBeenCalled()
		expect(w.text()).toContain("Pick a customer to see its Shuffle apps")
		w.unmount()
	})

	it("shows the server's reason when Shuffle can't be used", async () => {
		api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer(false, "No Shuffle org is mapped to acme") }))
		const w = await render()
		await openShuffle(w)
		expect(header(w).text()).toContain("Not available: No Shuffle org is mapped to acme")
		expect(api.shuffleCatalogue).not.toHaveBeenCalled()
		// it can be asked again (an outage passes, an org gets mapped) without signing out
		api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
		await header(w).find(".rb-cat-retry").trigger("click")
		await flushPromises()
		expect(api.shuffleStatus).toHaveBeenCalledTimes(2)
		expect(header(w).text()).toContain("Ready")
		w.unmount()
	})
})
