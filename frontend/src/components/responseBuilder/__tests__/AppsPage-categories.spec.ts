/**
 * SH10: the "any tool" apps on the Apps page. They follow the other apps under their own "Any tool" heading; until
 * the customer's Shuffle is read (or while its tool choices can't be read) one line says why, with a button to read
 * it, instead of ten empty cards. An app opened by its link reads the customer's Shuffle and lists its labels, each
 * with what it resolves to now (an unresolved one says it can still be placed, as a block that needs approval).
 * Every Shuffle string is text.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { ShuffleCatalogueResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import AppsPage from "../AppsPage.vue"
import { CATEGORIES_UNREAD } from "../catalog"
import { resetMemoryPrefs } from "../prefs"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueWithCategories, categoriesAnswer, nodeTypesWithShuffle, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"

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
vi.mock("../ShuffleLibrary.vue", () => ({ default: defineComponent({ name: "ShuffleLibrary", setup: () => () => h("div") }) }))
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
afterAll(() => vi.unstubAllGlobals())

function answer(over: Partial<ShuffleCatalogueResponse> = {}) {
	return async () => ({ data: catalogueWithCategories(over) })
}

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
	api.shuffleCatalogue.mockImplementation(answer())
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: { success: true, message: "ok", environments: [] } }))
})

async function render(props: Record<string, unknown> = {}, shuffle = false): Promise<{ w: VueWrapper; catalog: ReturnType<typeof useCatalog> }> {
	const catalog = useCatalog()
	catalog.setShuffleCustomer(() => "acme")
	await catalog.loadAll()
	if (shuffle) await catalog.load("shuffle")
	const w = mount(AppsPage, { props: { catalog, appId: null, action: null, ...props }, attachTo: document.body })
	await flushPromises()
	return { w, catalog }
}

describe("appsPage: the any-tool apps (SH10)", () => {
	it("lists them after the other apps, under their own heading", async () => {
		const { w } = await render({}, true)
		const sections = w.findAll("section.rb-ap-section")
		expect(sections.map(s => s.attributes("data-section"))).toEqual(["apps", "any"])
		expect(sections[1].find(".rb-ap-section-title").text()).toContain("Any tool")
		const cards = sections[1].findAll(".rb-ap-card").map(c => c.attributes("data-app-card"))
		expect(cards[0]).toBe("shuffle_any:edr")
		expect(cards).toHaveLength(10)
		expect(sections[0].findAll(".rb-ap-card").some(c => c.attributes("data-app-card")?.startsWith("shuffle_any:"))).toBe(false)
		const edr = sections[1].find("[data-app-card='shuffle_any:edr']")
		expect(edr.find(".rb-ap-card-name").text()).toBe("Any EDR")
		expect(edr.text()).toContain("Runs on the tool this customer's Shuffle chose for EDR: CrowdStrike")
		expect(sections[1].find("[data-app-card='shuffle_any:network']").text()).toContain("No tool chosen in Shuffle for Network")
		w.unmount()
	})

	it("before the customer's Shuffle is read: one notice and a Load button that reads it", async () => {
		const { w } = await render()
		const any = w.find("section[data-section='any']")
		expect(any.findAll(".rb-ap-card")).toHaveLength(0)
		// the headings say how many the line stands for, so the tabs' counts add up
		expect(any.find(".rb-ap-section-title").text()).toMatch(/^Any tool\s*· 10 ·/)
		expect(w.find("[data-nav-section='any'] .rb-ap-nav-th").text()).toBe("Any tool · 10")
		// the section's own words, never the Shuffle app's "Open to load" (an app the analyst isn't looking at)
		const notice = any.find("[data-test='any-tool-notice']").text()
		expect(notice).toContain("Each category's tool comes from acme's Shuffle, which hasn't been read yet")
		expect(notice).not.toContain("Open to load")
		expect(api.shuffleStatus).not.toHaveBeenCalled()
		const load = any.find("[data-test='any-tool-load']")
		expect(load.text()).toBe("Load acme's tools")
		await load.trigger("click")
		await flushPromises()
		expect(api.shuffleStatus).toHaveBeenCalledWith("acme", expect.anything())
		expect(w.find("section[data-section='any']").findAll(".rb-ap-card")).toHaveLength(10)
		w.unmount()
	})

	it("shuffle's choices unreadable: a plain notice, with Try again", async () => {
		api.shuffleCatalogue.mockImplementation(answer({ categories: [], categories_unavailable: true }))
		const { w } = await render({}, true)
		const notice = w.find("section[data-section='any'] [data-test='any-tool-notice']")
		expect(notice.text()).toContain(CATEGORIES_UNREAD)
		expect(notice.find("[data-test='any-tool-load']").text()).toBe("Try again")
		await notice.find("[data-test='any-tool-load']").trigger("click")
		await flushPromises()
		expect(api.shuffleCatalogue).toHaveBeenCalledTimes(2)
		w.unmount()
	})

	it("an app's link opens it and reads the customer's Shuffle; its labels say what they resolve to", async () => {
		const { w } = await render({ appId: "shuffle_any:edr" })
		await flushPromises()
		expect(api.shuffleStatus).toHaveBeenCalled()
		expect(w.find(".rb-ap-app-title h2").text()).toBe("Any EDR")
		expect(w.findAll("[data-test='any-tool-banner']").map(b => b.text())).toEqual(["This customer's Shuffle chose CrowdStrike for EDR"])
		const isolate = w.find(".rb-cat-row[data-entry-key='shuffle-any:acme:edr:isolate host']")
		expect(isolate.find(".rb-cat-name").text()).toBe("Any EDR · Isolate host")
		// the word and the bare target, never "Resolves Resolves now to …"
		expect(isolate.find("[data-test='cat-any-tool']").text()).toBe("Resolves to CrowdStrike › contain_host")
		expect(isolate.find("[data-test='cat-any-tool-risk']").exists()).toBe(false)
		expect(isolate.text()).toContain("Changes (needs approval)")
		w.unmount()
	})

	it("an unresolved label says so, with its risk, and can still be added", async () => {
		const { w } = await render({ appId: "shuffle_any:network" })
		await flushPromises()
		const row = w.find(".rb-cat-row[data-entry-key='shuffle-any:acme:network:block ip']")
		// SH11: one status line, and its risk as the one badge (the rest is in the documentation)
		expect(row.findAll("[data-test='cat-any-tool']")).toHaveLength(1)
		expect(row.find("[data-test='cat-any-tool']").text()).toBe("Not set up for this customer: no Network tool chosen in Shuffle")
		expect(row.find("[data-test='cat-any-tool-risk']").exists()).toBe(false)
		expect(row.findAll(".rb-cat-badge").map(b => b.text())).toEqual(["Risk unknown · needs approval"])
		// said once on its own lines, not again in the description
		expect(row.find(".rb-cat-desc").exists()).toBe(false)
		expect(row.find(".rb-cat-add").attributes("disabled")).toBeUndefined()
		w.unmount()
	})

	it("an ambiguous label says so, without claiming no tool is chosen", async () => {
		const { w } = await render({ appId: "shuffle_any:edr" })
		await flushPromises()
		const row = w.find(".rb-cat-row[data-entry-key='shuffle-any:acme:edr:list alerts']")
		expect(row.find("[data-test='cat-any-tool']").text()).toBe("Ambiguous for this customer: several actions of CrowdStrike carry this label")
		expect(row.find("[data-test='cat-any-tool-risk']").exists()).toBe(false)
		expect(row.text()).not.toContain("Not set up")
		expect(row.text()).not.toContain("until a tool is chosen")
		w.unmount()
	})

	it("a label with no matching action says so", async () => {
		const { w } = await render({ appId: "shuffle_any:edr" })
		await flushPromises()
		const row = w.find(".rb-cat-row[data-entry-key='shuffle-any:acme:edr:unisolate host']")
		expect(row.find("[data-test='cat-any-tool']").text()).toBe("No matching action: CrowdStrike has no action CoPilot can run for this label")
		expect(row.find("[data-test='cat-any-tool-risk']").exists()).toBe(false)
		expect(row.text()).not.toContain("Not set up")
		w.unmount()
	})

	it("actions that couldn't be read just now offer a Retry that reads Shuffle again", async () => {
		const { w } = await render({ appId: "shuffle_any:intel" })
		await flushPromises()
		const row = w.find(".rb-cat-row[data-entry-key='shuffle-any:acme:intel:get ioc']")
		expect(row.find("[data-test='cat-any-tool']").text()).toContain("Actions not read: MISP's actions couldn't be read just now")
		expect(row.find("[data-test='cat-any-tool-risk']").exists()).toBe(false)
		// the Retry sits inline, inside the one status line
		expect(row.find(".rb-cat-anytool-text [data-test='cat-any-tool-retry']").exists()).toBe(true)
		expect(row.text()).not.toContain("Not set up")
		const before = api.shuffleCatalogue.mock.calls.length
		await row.find("[data-test='cat-any-tool-retry']").trigger("click")
		await flushPromises()
		expect(api.shuffleCatalogue.mock.calls.length).toBeGreaterThan(before)
		w.unmount()
	})

	it("an unconfigured category's card counts its actions as risk unknown, not as changes", async () => {
		const { w } = await render({}, true)
		const network = w.find("section[data-section='any'] [data-app-card='shuffle_any:network']")
		expect(network.findAll(".rb-ap-risk").map(r => r.text())).toEqual(["Risk unknown · 1"])
		const edr = w.find("section[data-section='any'] [data-app-card='shuffle_any:edr']")
		const risks = edr.findAll(".rb-ap-risk").map(r => r.text())
		expect(risks).toEqual(["Read-only · 2", "Needs approval · 1", "Risk unknown · 2"])
		w.unmount()
	})

	it("a category with no usable tool says so, not that the chosen tool's labels appear", async () => {
		const cats = categoriesAnswer().map(c => (c.key === "email" ? { ...c, app_id: null, app_name: null, app_installed: false } : c))
		api.shuffleCatalogue.mockImplementation(answer({ categories: cats }))
		const { w } = await render({ appId: "shuffle_any:email" })
		await flushPromises()
		const lines = w.findAll("[data-test='any-tool-banner']").map(b => b.text())
		expect(lines).toEqual(["No tool chosen in Shuffle for Email"])
		w.unmount()
	})

	it("email with no labels of Shuffle's own says only the chosen tool's labels appear", async () => {
		const { w } = await render({ appId: "shuffle_any:email" })
		await flushPromises()
		expect(w.findAll("[data-test='any-tool-banner']").map(b => b.text())).toContain(
			"Shuffle lists no labels for Email; only the chosen tool's own labels appear here"
		)
		w.unmount()
	})

	it("shuffle's strings are text, never markup", async () => {
		const cats = categoriesAnswer()
		cats[0] = { ...cats[0], app_name: "<img src=x onerror=alert(1)>" }
		api.shuffleCatalogue.mockImplementation(answer({ categories: cats }))
		const { w } = await render({ appId: "shuffle_any:edr" })
		await flushPromises()
		expect(w.find("img").exists()).toBe(false)
		expect(w.text()).toContain("This customer's Shuffle chose <img src=x onerror=alert(1)> for EDR")
		expect(w.find(".rb-cat-row[data-entry-key='shuffle-any:acme:edr:isolate host']").text()).toContain(
			"Resolves to <img src=x onerror=alert(1)> › contain_host"
		)
		w.unmount()
	})
})
