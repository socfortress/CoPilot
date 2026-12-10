/**
 * RB-16 on the Apps page: the CoPilot Actions and Shuffle app heads say when their inventory was read, a stale copy
 * said plainly, and offer an admin "Re-read from source" (the CoPilot Actions inventory with `refresh: true`, the
 * customer's Shuffle lists likewise). A non-admin never sees the button; the read time is still said. Other apps and
 * the grid carry no freshness row.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import AppsPage from "../AppsPage.vue"
import { resetMemoryPrefs } from "../prefs"
import { REQUEST_TIMEOUT_MS, resetCatalog, useCatalog } from "../useCatalog"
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
const auth = vi.hoisted(() => ({ isAdmin: true }))
const size = vi.hoisted(() => ({ width: null as null | { value: number } }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({
	useAuthStore: () => ({
		userName: "ana",
		get isAdmin() {
			return auth.isAdmin
		},
		$onAction: () => () => {}
	})
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
// the Shuffle app's library, datastore and notifications are their own specs'
vi.mock("../ShuffleLibrary.vue", () => ({
	default: defineComponent({ name: "ShuffleLibrary", props: { catalog: Object, openRunInputs: Function }, setup: () => () => h("div", "library") })
}))
vi.mock("../ShuffleDatastoreBrowser.vue", () => ({
	default: defineComponent({ name: "ShuffleDatastoreBrowser", props: { catalog: Object, purpose: String, openRunInputs: Function }, setup: () => () => h("div") })
}))
vi.mock("../ShuffleNotifications.vue", () => ({
	default: defineComponent({
		name: "ShuffleNotifications",
		props: { mode: String, customer: String, sharedText: String, openRunInputs: Function },
		setup: () => () => h("div")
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
afterAll(() => vi.unstubAllGlobals())

const CONFIG = { keepOnNavigation: true, timeout: REQUEST_TIMEOUT_MS }
const FETCHED = new Date(Date.now() - 4 * 60 * 1000).toISOString().replace("Z", "123+00:00")

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	auth.isAdmin = true
	for (const f of Object.values(api)) f.mockReset()
	if (size.width) size.width.value = 1200
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesWithShuffle() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: { ...actionsData(), fetched_at: FETCHED } }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueWithCategories() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: { success: true, message: "ok", environments: [] } }))
})

async function render(appId: string | null): Promise<VueWrapper> {
	const catalog = useCatalog()
	catalog.setShuffleCustomer(() => "acme")
	await catalog.loadAll()
	await catalog.load("shuffle")
	const w = mount(AppsPage, { props: { catalog, appId, action: null }, attachTo: document.body })
	await flushPromises()
	return w
}

describe("appsPage: catalogue freshness (RB-16)", () => {
	it("an admin on CoPilot Actions sees when it was read and re-reads it from the source", async () => {
		const w = await render("copilot_actions")
		const row = w.find(".rb-ap-app-head [data-test=catalog-freshness]")
		expect(row.exists()).toBe(true)
		const time = row.find("[data-test=catalog-freshness-time]")
		expect(time.text()).toMatch(/^Read 4 min ago \(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\)$/)
		expect(time.attributes("title")).toMatch(/^Read at .+Z \(UTC\)$/)
		const button = row.find("[data-test=catalog-refresh]")
		expect(button.text()).toBe("Re-read from source")
		await button.trigger("click")
		await flushPromises()
		expect(api.copilotActions).toHaveBeenLastCalledWith({ refresh: true }, CONFIG)
		expect(w.find("[data-test=catalog-freshness-time]").text().startsWith("Re-read from the source")).toBe(true)
		w.unmount()
	})

	it("an admin on Shuffle re-reads the customer's lists with the flag", async () => {
		const w = await render("shuffle")
		const row = w.find(".rb-ap-app-head [data-test=catalog-freshness]")
		expect(row.find("[data-test=catalog-freshness-time]").text()).toContain("CoPilot may answer from a copy it keeps for a few minutes")
		await row.find("[data-test=catalog-refresh]").trigger("click")
		await flushPromises()
		expect(api.shuffleCatalogue).toHaveBeenLastCalledWith("acme", CONFIG, { refresh: true })
		expect(api.shuffleWorkflows).toHaveBeenLastCalledWith("acme", CONFIG, { refresh: true })
		expect(api.shuffleEnvironments).toHaveBeenLastCalledWith("acme", CONFIG, { refresh: true })
		expect(w.find("[data-test=catalog-freshness-time]").text().startsWith("Re-read from Shuffle")).toBe(true)
		w.unmount()
	})

	it("a non-admin sees the read time and never the button", async () => {
		auth.isAdmin = false
		const w = await render("copilot_actions")
		expect(w.find("[data-test=catalog-freshness-time]").text().startsWith("Read 4 min ago")).toBe(true)
		expect(w.find("[data-test=catalog-refresh]").exists()).toBe(false)
		w.unmount()
		const sh = await render("shuffle")
		expect(sh.find("[data-test=catalog-refresh]").exists()).toBe(false)
		sh.unmount()
	})

	it("a stale inventory is said plainly", async () => {
		api.copilotActions.mockImplementation(async () => ({
			data: { ...actionsData(), fetched_at: FETCHED, status_reason: "The CoPilot Action service didn't answer: serving the last inventory" }
		}))
		const w = await render("copilot_actions")
		expect(w.find("[data-test=catalog-freshness-stale]").text()).toBe(
			"Stale copy, read 4 min ago: the last re-read of the CoPilot Action service failed"
		)
		w.unmount()
	})

	it("the grid and the other apps carry no freshness row", async () => {
		const grid = await render(null)
		expect(grid.find("[data-test=catalog-freshness]").exists()).toBe(false)
		grid.unmount()
		const velo = await render("velociraptor")
		expect(velo.find("[data-test=catalog-freshness]").exists()).toBe(false)
		velo.unmount()
	})
})

describe("appsPage: catalogue freshness, review fixes (RB-16)", () => {
	it("the button stays while its re-read runs: present, aria-disabled, busy and relabelled; one click asks once", async () => {
		const w = await render("copilot_actions")
		let answer: (v: unknown) => void = () => {}
		api.copilotActions.mockImplementation(() => new Promise(r => (answer = r)))
		await w.find("[data-test=catalog-refresh]").trigger("click")
		await flushPromises()
		const busy = w.find("[data-test=catalog-refresh]")
		expect(busy.exists()).toBe(true)
		expect(busy.attributes("aria-disabled")).toBe("true")
		expect(busy.attributes("aria-busy")).toBe("true")
		expect(busy.text()).toBe("Re-reading from the source")
		await busy.trigger("click")
		expect(api.copilotActions).toHaveBeenCalledTimes(2)
		answer({ data: { ...actionsData(), fetched_at: FETCHED } })
		await flushPromises()
		const done = w.find("[data-test=catalog-refresh]")
		expect(done.attributes("aria-disabled")).toBe("false")
		expect(done.text()).toBe("Re-read from source")
		w.unmount()
	})

	it("a re-read answered with the old copy is said as failed, and the stale reason is said once on the head", async () => {
		const reason = "The last re-read of the CoPilot Action service failed; showing the inventory from the previous read"
		const w = await render("copilot_actions")
		api.copilotActions.mockImplementation(async () => ({ data: { ...actionsData(), fetched_at: FETCHED, status_reason: reason } }))
		await w.find("[data-test=catalog-refresh]").trigger("click")
		await flushPromises()
		expect(w.find("[data-test=catalog-freshness-time]").text().startsWith("Read 4 min ago")).toBe(true)
		expect(w.find("[data-test=catalog-freshness-stale]").text()).toBe("The re-read just now failed: showing the copy read 4 min ago")
		expect(w.find(".rb-ap-app-head").text()).not.toContain(reason)
		w.unmount()
	})
})
