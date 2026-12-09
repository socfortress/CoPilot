/**
 * SB-8D: the control in the real ActionDoc and ShuffleLibrary (no stand-in host), for an analyst (not an admin). Beside
 * the setup link in both; it outlives the setup notice once a re-check finds a credential; a library row of an
 * installed app needing a credential offers it to an analyst; and however many copies are shown, one live region speaks.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { ShuffleCatalogueResponse, ShuffleLibraryResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import ActionDoc from "../ActionDoc.vue"
import { resetMemoryPrefs } from "../prefs"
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
	shuffleLibrary: vi.fn(),
	shuffleLibraryActivate: vi.fn(),
	recheckShuffleCredentials: vi.fn()
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
// an analyst: never an admin
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "ana", isAdmin: false, $onAction: () => () => {} }) }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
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

const SETUP_URL = "https://shuffle.example/admin?tab=app_auth"

/** Okta needs a credential and has none saved. */
function oktaCatalogue(): ShuffleCatalogueResponse {
	const cat = catalogueAnswer()
	cat.apps[0] = { ...cat.apps[0], app_id: "app-okta", name: "Okta", categories: ["IAM"], credentials: [], credential_setup_url: SETUP_URL }
	return cat
}

function page(apps: ShuffleLibraryResponse["apps"]): { data: ShuffleLibraryResponse } {
	return { data: { success: true, message: "ok", apps, total: apps.length, page: 1, has_more: false } }
}

function recheckAnswer() {
	return {
		success: true,
		message: "Credentials re-checked in Shuffle",
		apps: [
			{
				app_id: "app-okta",
				name: "Okta",
				version: "1",
				credential_required: true,
				credentials: [{ id: "c-1", label: "Okta prod", valid: true }],
				ready: true,
				credential_setup_url: null
			}
		],
		checked_at: "2026-11-26T14:05:00Z",
		cached: false,
		next_recheck_in_seconds: 30,
		catalogue_updated: true,
		shared: false
	}
}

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
	api.shuffleCatalogue.mockImplementation(async () => ({ data: oktaCatalogue() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: { success: true, message: "ok", environments: [] } }))
	api.shuffleLibrary.mockImplementation(async () => page([{ library_id: "lib-okta", name: "Okta", installed: true, app_id: "app-okta" }]))
	api.recheckShuffleCredentials.mockImplementation(async () => ({ data: recheckAnswer() }))
})
afterEach(() => {
	resetCatalog()
	document.body.innerHTML = ""
})

async function catalogLoaded() {
	const catalog = useCatalog()
	catalog.setShuffleCustomer(() => "acme")
	await catalog.loadAll()
	await catalog.load("shuffle")
	return catalog
}

type Catalog = Awaited<ReturnType<typeof catalogLoaded>>

function oktaEntry(catalog: Catalog) {
	const e = catalog.model.value.entries.find(x => x.meta.shuffle?.appId === "app-okta")
	if (!e) throw new Error("no Okta entry")
	return e
}

function provide(catalog: Catalog, revalidate = vi.fn(async () => {})) {
	return { global: { provide: { [BuilderKey]: { cat: catalog, revalidate } } } }
}

describe("actionDoc: the re-check beside the setup link (SB-8D)", () => {
	it("is offered to an analyst next to the setup notice, and stays with its answer once the notice clears", async () => {
		const catalog = await catalogLoaded()
		const app = catalog.model.value.apps.find(a => a.id === "shuffle") ?? null
		const revalidate = vi.fn(async () => {})
		const w = mount(ActionDoc, { props: { entry: oktaEntry(catalog), app }, ...provide(catalog, revalidate), attachTo: document.body })
		const notice = w.find("[data-test='shuffle-credential-setup']")
		expect(notice.exists()).toBe(true)
		expect(notice.find("a[data-test='sh-cred-link']").attributes("href")).toBe(SETUP_URL)
		const control = w.find("[data-test='shuffle-credential-recheck']")
		expect(control.exists()).toBe(true)
		// beside the notice, never inside it
		expect(notice.find("[data-test='shuffle-credential-recheck']").exists()).toBe(false)
		expect(notice.element.parentElement).toBe(control.element.parentElement)

		await w.find("[data-test='sh-recheck-button']").trigger("click")
		await flushPromises()
		// the doc is given the merged entry, as the Apps page does
		await w.setProps({ entry: oktaEntry(catalog) })
		expect(w.find("[data-test='shuffle-credential-setup']").exists()).toBe(false)
		expect(w.find("[data-test='sh-recheck-status']").text()).toContain("Credentials re-checked in Shuffle")
		expect(w.findAll("[data-test='sh-recheck-tag']").map(t => t.text())).toEqual(["Valid"])
		expect(revalidate).toHaveBeenCalledTimes(1)
		w.unmount()
	})
})

describe("shuffleLibrary: the re-check on an installed row (SB-8D)", () => {
	async function openLibrary(catalog: Catalog): Promise<VueWrapper> {
		const w = mount(ShuffleLibrary, { props: { catalog }, ...provide(catalog), attachTo: document.body })
		await w.find("[data-test='shuffle-library-toggle']").trigger("click")
		await flushPromises()
		return w
	}

	it("an analyst sees it beside the row's setup link", async () => {
		const catalog = await catalogLoaded()
		const w = await openLibrary(catalog)
		const row = w.find("[data-library-id='lib-okta']")
		expect(row.find("a[data-test='sh-cred-link']").exists()).toBe(true)
		expect(row.find("[data-test='sh-recheck-button']").exists()).toBe(true)
		// no admin-only change is offered to an analyst, but the re-check is
		expect(row.find("[data-test='shuffle-library-deactivate']").exists()).toBe(false)
		w.unmount()
	})

	it("however many copies are shown, one live region speaks: the one clicked", async () => {
		const catalog = await catalogLoaded()
		const app = catalog.model.value.apps.find(a => a.id === "shuffle") ?? null
		const Both = defineComponent({
			setup: () => () => h("div", [h(ActionDoc, { entry: oktaEntry(catalog), app }), h(ShuffleLibrary, { catalog })])
		})
		const w = mount(Both, { ...provide(catalog), attachTo: document.body })
		await w.find("[data-test='shuffle-library-toggle']").trigger("click")
		await flushPromises()
		expect(w.findAll("[data-test='sh-recheck-button']")).toHaveLength(2)
		expect(w.findAll("[role='status'][data-test='sh-recheck-status']")).toHaveLength(1)
		// click the library row's copy: the live region moves there
		await w.find("[data-library-id='lib-okta'] [data-test='sh-recheck-button']").trigger("click")
		await flushPromises()
		const regions = w.findAll("[data-test='sh-recheck-status']")
		expect(regions).toHaveLength(1)
		expect(w.find("[data-library-id='lib-okta'] [data-test='sh-recheck-status']").exists()).toBe(true)
		// the per-second countdown is never inside the live region; each button still names its own countdown
		expect(regions[0].find("[data-test='sh-recheck-countdown']").exists()).toBe(false)
		for (const b of w.findAll("[data-test='sh-recheck-button']")) {
			const id = b.attributes("aria-describedby")
			expect(id).toBeTruthy()
			expect(w.find(`[id='${id}']`).text()).toBe("Re-check again in 30 s")
		}
		w.unmount()
	})
})
