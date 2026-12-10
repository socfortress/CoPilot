/**
 * SB-17D on the Apps page: the Shuffle app's head offers this customer's datastore (read only), collapsed, under the
 * Shuffle library; no other app does. A key picked there is handed up as `use-datastore-key` (key, category), for the
 * editor to use in a datastore read block.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import AppsPage from "../AppsPage.vue"
import { resetMemoryPrefs } from "../prefs"
import { SHUFFLE_APP_ID } from "../shuffle"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueWithCategories, nodeTypesWithShuffle, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"
import { datastoreDefs } from "./fixtures/shuffleDatastore"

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
	shuffleDatastoreKeys: vi.fn()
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
// the library is its own spec's (ShuffleLibrary-*)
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
	api.nodeTypes.mockImplementation(async () => {
		const nt = nodeTypesWithShuffle()
		nt.node_types = [...nt.node_types, ...datastoreDefs()]
		return { data: nt }
	})
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueWithCategories() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: { success: true, message: "ok", environments: [] } }))
	api.shuffleDatastoreCategories.mockImplementation(async () => ({
		data: {
			success: true,
			message: "1",
			categories: [{ name: "ops", keys_seen: 2, writable: false, deletable: false, values_hidden: false, uncategorised: false }],
			counts_note: "note"
		}
	}))
	api.shuffleDatastoreKeys.mockImplementation(async () => ({
		data: {
			success: true,
			message: "1",
			category: "ops",
			keys: [{ key: "seen:1", key_truncated: false, edited: null, value_bytes: 3, preview: "abc", value_kind: "text", readable: true }],
			order_note: "newest first"
		}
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

describe("appsPage: the Shuffle datastore browser (SB-17D)", () => {
	it("is on the Shuffle app's page, collapsed, and asks nothing until opened", async () => {
		const { w } = await render(SHUFFLE_APP_ID)
		const toggle = w.find("[data-test='ds-browser-toggle']")
		expect(toggle.exists()).toBe(true)
		expect(toggle.attributes("aria-expanded")).toBe("false")
		expect(api.shuffleDatastoreCategories).not.toHaveBeenCalled()
	})

	it("is on no other app's page", async () => {
		const { w, catalog } = await render(null)
		const other = catalog.model.value.apps.find(a => a.id !== SHUFFLE_APP_ID)
		if (!other) throw new Error("no other app")
		await w.setProps({ appId: other.id })
		await flushPromises()
		expect(w.find("[data-test='ds-browser']").exists()).toBe(false)
	})

	it("a key picked is handed up to use in a read block, with its category", async () => {
		const { w } = await render(SHUFFLE_APP_ID)
		await w.find("[data-test='ds-browser-toggle']").trigger("click")
		await flushPromises()
		await w.find("[data-test='ds-browser-category'][data-category='ops']").trigger("click")
		await flushPromises()
		await w.find("[data-test='ds-browser-key']").trigger("click")
		expect(w.emitted("use-datastore-key")?.[0]).toEqual(["seen:1", "ops"])
		expect(api.shuffleDatastoreKeys.mock.calls[0].slice(0, 2)).toEqual(["acme", "ops"])
	})
})
