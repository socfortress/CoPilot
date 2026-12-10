/**
 * SH11 (c, f) in the Shuffle library. With no customer it says where one comes from and, when the editor can, offers
 * "Open Start · run inputs". While CoPilot's copy of the library is still being read (library_partial), one plain line
 * says how much of the library the copy holds: "Showing N of the library's M apps" for an unfiltered list, "Search
 * covers part of …" once a search narrows it (a search's answer doesn't say the copy's size, and the copy grows, so an
 * earlier answer's N is never given for it); while the unfiltered list is read again the copy's last size is kept, so
 * the line never speaks of a search that isn't in force. A whole copy, or an older backend that
 * says nothing, shows no line; another customer clears it until its own answer. Every value is a text node.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { ShuffleLibraryResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { SHUFFLE_CUSTOMER_WHERE } from "../catalog"
import { resetMemoryPrefs } from "../prefs"
import { LIBRARY_PARTIAL_REASON } from "../shuffleLibrary"
import ShuffleLibrary from "../ShuffleLibrary.vue"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { catalogueAnswer, nodeTypesWithShuffle, statusAnswer, workflowsAnswer } from "./fixtures/shuffle"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn(),
	shuffleStatus: vi.fn(),
	shuffleCatalogue: vi.fn(),
	shuffleWorkflows: vi.fn(),
	shuffleEnvironments: vi.fn(),
	shuffleLibrary: vi.fn()
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", $onAction: () => () => {}, isAdmin: false }) }))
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

const APPS: ShuffleLibraryResponse["apps"] = [
	{ library_id: "lib-cs", name: "CrowdStrike Falcon", description: "EDR", categories: ["EDR"], installed: true, app_id: "org-cs", actions_count: 12 },
	{ library_id: "lib-okta", name: "Okta", description: "Identity provider", categories: ["IAM"], installed: false, app_id: null, actions_count: 30 }
]

function answer(over: Partial<ShuffleLibraryResponse> = {}): { data: ShuffleLibraryResponse } {
	return { data: { success: true, message: "ok", apps: APPS, total: 600, page: 1, has_more: true, library_total: 2345, library_partial: true, ...over } }
}

const SHOWING = `Showing 600 of the library's 2,345 apps: ${LIBRARY_PARTIAL_REASON}`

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
	api.shuffleEnvironments.mockImplementation(async () => ({ data: { success: true, message: "ok", environments: [] } }))
	api.shuffleLibrary.mockImplementation(async () => answer())
})
afterEach(() => {
	document.body.innerHTML = ""
})
afterAll(() => vi.unstubAllGlobals())

async function open(customer: () => string | null, props: Record<string, unknown> = {}): Promise<VueWrapper> {
	const catalog = useCatalog()
	catalog.setShuffleCustomer(customer)
	await catalog.loadAll()
	const w = mount(ShuffleLibrary, { props: { catalog, ...props }, attachTo: document.body })
	await w.find("[data-test='shuffle-library-toggle']").trigger("click")
	await flushPromises()
	return w
}

function partial(w: VueWrapper) {
	return w.find("[data-test='shuffle-library-partial']")
}

describe("shuffleLibrary: no customer (SH11)", () => {
	it("says where the customer comes from, and offers Start · run inputs only when given", async () => {
		const openRunInputs = vi.fn()
		const w = await open(() => null, { openRunInputs })
		const text = w.find("[data-test='shuffle-library-no-customer']").text()
		expect(text).toBe(
			"Pick a customer to search the Shuffle library: it comes from the customer code in Start · run inputs, or from a single customer chosen in the sidebar's customer filter"
		)
		expect(text).toContain(SHUFFLE_CUSTOMER_WHERE)
		const btn = w.find("[data-test='shuffle-library-open-run-inputs']")
		expect(btn.text()).toBe("Open Start · run inputs")
		await btn.trigger("click")
		expect(openRunInputs).toHaveBeenCalledTimes(1)
		expect(api.shuffleLibrary).not.toHaveBeenCalled()
		w.unmount()
		const none = await open(() => null)
		expect(none.find("[data-test='shuffle-library-open-run-inputs']").exists()).toBe(false)
		none.unmount()
	})
})

describe("shuffleLibrary: a partial copy of the library (SH11)", () => {
	it("an unfiltered answer says how many of the library's apps the copy holds, as text", async () => {
		const w = await open(() => "acme")
		const line = partial(w)
		expect(line.text()).toBe(SHOWING)
		expect(line.attributes("role")).toBe("status")
		expect(line.element.childNodes).toHaveLength(1)
		expect(line.element.firstChild?.nodeType).toBe(Node.TEXT_NODE)
		w.unmount()
	})

	it("a filtered search leaves the copy's size out (an earlier answer's would be stale)", async () => {
		const w = await open(() => "acme")
		api.shuffleLibrary.mockImplementation(async () => answer({ total: 12, has_more: false }))
		const input = w.find("[data-test='shuffle-library-search']")
		await input.setValue("okta")
		await input.trigger("keydown", { key: "Enter" })
		await flushPromises()
		expect(api.shuffleLibrary).toHaveBeenLastCalledWith("acme", expect.objectContaining({ q: "okta" }), expect.anything())
		expect(partial(w).text()).toBe(`Search covers part of the library's 2,345 apps: ${LIBRARY_PARTIAL_REASON}`)
		w.unmount()
	})

	it("clearing a search: while the unfiltered list is read again the line never speaks of a search", async () => {
		const w = await open(() => "acme")
		api.shuffleLibrary.mockImplementation(async () => answer({ total: 12, has_more: false }))
		const input = w.find("[data-test='shuffle-library-search']")
		await input.setValue("okta")
		await input.trigger("keydown", { key: "Enter" })
		await flushPromises()
		expect(partial(w).text()).toContain("Search covers part of")

		let release: (v: { data: ShuffleLibraryResponse }) => void = () => {}
		api.shuffleLibrary.mockImplementation(
			() =>
				new Promise<{ data: ShuffleLibraryResponse }>(resolve => {
					release = resolve
				})
		)
		await input.setValue("")
		await input.trigger("keydown", { key: "Enter" })
		await flushPromises()
		expect(api.shuffleLibrary).toHaveBeenLastCalledWith("acme", expect.not.objectContaining({ q: "okta" }), expect.anything())
		// pending: the copy's last known size, never "Search covers"
		expect(partial(w).text()).toBe(SHOWING)
		release(answer({ total: 700 }))
		await flushPromises()
		expect(partial(w).text()).toBe(`Showing 700 of the library's 2,345 apps: ${LIBRARY_PARTIAL_REASON}`)
		w.unmount()
	})

	it("a whole copy, or an older backend saying nothing, shows no line", async () => {
		api.shuffleLibrary.mockImplementation(async () => answer({ library_partial: false }))
		const whole = await open(() => "acme")
		expect(whole.find("[data-library-id='lib-cs']").exists()).toBe(true)
		expect(partial(whole).exists()).toBe(false)
		whole.unmount()
		resetCatalog()
		api.shuffleLibrary.mockImplementation(async () => ({ data: { success: true, message: "ok", apps: APPS, total: 2, page: 1, has_more: false } }))
		const older = await open(() => "acme")
		expect(older.find("[data-library-id='lib-cs']").exists()).toBe(true)
		expect(partial(older).exists()).toBe(false)
		older.unmount()
	})

	it("another customer clears the line until its own answer arrives", async () => {
		const customer = ref<string | null>("acme")
		const w = await open(() => customer.value)
		expect(partial(w).text()).toBe(SHOWING)
		let release: (v: { data: ShuffleLibraryResponse }) => void = () => {}
		api.shuffleLibrary.mockImplementation(
			() =>
				new Promise<{ data: ShuffleLibraryResponse }>(resolve => {
					release = resolve
				})
		)
		customer.value = "globex"
		await flushPromises()
		expect(partial(w).exists()).toBe(false)
		release(answer())
		await flushPromises()
		expect(partial(w).text()).toBe(SHOWING)
		w.unmount()
	})
})
