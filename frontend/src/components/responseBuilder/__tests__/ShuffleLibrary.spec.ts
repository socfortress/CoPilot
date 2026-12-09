/**
 * SH8: Shuffle's whole public library on the Shuffle app page. Nothing is asked until it is opened; the rows say
 * whether each app is in this customer's Shuffle; the search is debounced; Load more appends the next page without
 * repeats; a stale answer is dropped. An admin's Activate is confirmed in the row (naming the app and the customer),
 * calls the route, then reads the customer's Shuffle catalogue again; a refusal's message is shown as text. A
 * non-admin is told to ask an admin. An installed app jumps to its actions (AppsPage opens the first one). A missing
 * credential links to Shuffle only for an http(s) URL. The Singul pseudo-app renders like any app, explained.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { ShuffleCatalogueResponse, ShuffleLibraryResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import ActionDoc from "../ActionDoc.vue"
import AppsPage from "../AppsPage.vue"
import { entryRef, SHUFFLE_CUSTOMER_WHERE } from "../catalog"
import { resetMemoryPrefs } from "../prefs"
import { COPILOT_COVERED_TEXT, SINGUL_APP_ID, SINGUL_EXPLANATION } from "../shuffleLibrary"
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
	shuffleLibraryActivate: vi.fn()
}))
const auth = vi.hoisted(() => ({ admin: false }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/stores/auth", () => ({
	useAuthStore: () => ({
		userName: "ana",
		$onAction: () => () => {},
		get isAdmin() {
			return auth.admin
		}
	})
}))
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
afterAll(() => vi.unstubAllGlobals())

const LONG_DESC = `${"Contains every word Shuffle sent about the app, never cut. ".repeat(12)}The end.`
const SETUP_URL = "https://shuffle.example/admin?tab=app_auth"

function page(apps: ShuffleLibraryResponse["apps"], over: Partial<ShuffleLibraryResponse> = {}): { data: ShuffleLibraryResponse } {
	return { data: { success: true, message: "ok", apps, total: 3, page: 1, has_more: false, ...over } }
}

const FIRST = [
	{ library_id: "lib-cs", name: "CrowdStrike Falcon", description: LONG_DESC, categories: ["EDR", "Threat intel"], installed: true, app_id: "org-cs", actions_count: 12 },
	{ library_id: "lib/x", name: "Okta", description: "Identity provider", categories: ["IAM"], installed: false, app_id: null, actions_count: 30 }
]

/** The shared catalogue with its credentialed app as Okta (the library never offers TheHive: CoPilot covers cases). */
function oktaCatalogue(url: string | null = SETUP_URL, saved = false): ShuffleCatalogueResponse {
	const cat = catalogueAnswer()
	const first = cat.apps[0]
	cat.apps[0] = { ...first, app_id: "app-okta", name: "Okta", categories: ["IAM"], credentials: saved ? first.credentials : [], credential_setup_url: url }
	return cat
}

function withSingulAndSetup(url: string | null = SETUP_URL): ShuffleCatalogueResponse {
	const cat = oktaCatalogue(url)
	cat.apps.push({
		app_id: SINGUL_APP_ID,
		name: "Any tool (Shuffle Singul)",
		categories: ["EDR"],
		credential_required: false,
		credentials: [],
		actions: [{ name: "isolate_host", title: "Isolate host", description: "Isolates a host.", risk: "change", hints: { destructive: true } }]
	})
	return cat
}

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	auth.admin = false
	for (const f of Object.values(api)) f.mockReset()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesWithShuffle() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
	api.shuffleStatus.mockImplementation(async () => ({ data: statusAnswer() }))
	api.shuffleCatalogue.mockImplementation(async () => ({ data: catalogueAnswer() }))
	api.shuffleWorkflows.mockImplementation(async () => ({ data: workflowsAnswer() }))
	api.shuffleEnvironments.mockImplementation(async () => ({ data: { success: true, message: "ok", environments: [] } }))
	api.shuffleLibrary.mockImplementation(async () => page(FIRST))
})
afterEach(() => {
	vi.useRealTimers()
	document.body.innerHTML = ""
})

async function catalogLoaded() {
	const catalog = useCatalog()
	catalog.setShuffleCustomer(() => "acme")
	await catalog.loadAll()
	await catalog.load("shuffle")
	return catalog
}

async function openLibrary(): Promise<VueWrapper> {
	const catalog = await catalogLoaded()
	const w = mount(ShuffleLibrary, { props: { catalog }, attachTo: document.body })
	await w.find("[data-test='shuffle-library-toggle']").trigger("click")
	await flushPromises()
	return w
}

function row(w: VueWrapper, id: string) {
	return w.find(`[data-library-id="${id}"]`)
}

describe("shuffleLibrary: listing and searching", () => {
	it("asks nothing while collapsed; opened, lists the apps with their tags and whole descriptions", async () => {
		const catalog = await catalogLoaded()
		const w = mount(ShuffleLibrary, { props: { catalog }, attachTo: document.body })
		await flushPromises()
		expect(api.shuffleLibrary).not.toHaveBeenCalled()
		const toggle = w.find("[data-test='shuffle-library-toggle']")
		expect(toggle.text()).toContain("Shuffle library (all apps)")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		await toggle.trigger("click")
		await flushPromises()
		expect(toggle.attributes("aria-expanded")).toBe("true")
		expect(api.shuffleLibrary).toHaveBeenCalledTimes(1)
		expect(api.shuffleLibrary.mock.calls[0][0]).toBe("acme")
		expect(api.shuffleLibrary.mock.calls[0][1]).toEqual({ q: "", page: null })
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-installed']").text()).toBe("In this customer's Shuffle")
		expect(row(w, "lib/x").find("[data-test='shuffle-library-not-activated']").text()).toBe("Not activated")
		expect(row(w, "lib-cs").find(".rb-shl-desc").text()).toBe(LONG_DESC.trim())
		expect(row(w, "lib-cs").find(".rb-shl-cats").text()).toBe("EDR, Threat intel")
		expect(row(w, "lib-cs").text()).toContain("12 actions")
		expect(w.find("[data-test='shuffle-library-shown']").text()).toBe("Showing 2 of 3")
		w.unmount()
	})

	it("says to pick a customer when none is set, and asks nothing", async () => {
		const catalog = useCatalog()
		await catalog.loadAll()
		const w = mount(ShuffleLibrary, { props: { catalog }, attachTo: document.body })
		await w.find("[data-test='shuffle-library-toggle']").trigger("click")
		await flushPromises()
		expect(w.find("[data-test='shuffle-library-no-customer']").text()).toBe(`Pick a customer to search the Shuffle library: ${SHUFFLE_CUSTOMER_WHERE}`)
		expect(api.shuffleLibrary).not.toHaveBeenCalled()
		w.unmount()
	})

	it("searches after a 300 ms pause in typing", async () => {
		const w = await openLibrary()
		vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] })
		api.shuffleLibrary.mockImplementation(async () => page([FIRST[1]], { total: 1 }))
		await w.find("[data-test='shuffle-library-search']").setValue("okt")
		await w.find("[data-test='shuffle-library-search']").setValue("okta")
		vi.advanceTimersByTime(250)
		expect(api.shuffleLibrary).toHaveBeenCalledTimes(1)
		vi.advanceTimersByTime(60)
		await flushPromises()
		expect(api.shuffleLibrary).toHaveBeenCalledTimes(2)
		expect(api.shuffleLibrary.mock.calls[1][1]).toEqual({ q: "okta", page: null })
		expect(w.findAll(".rb-shl-row")).toHaveLength(1)
		w.unmount()
	})

	it("loads the next page, appending without repeats, and stops when there is no more", async () => {
		api.shuffleLibrary.mockImplementationOnce(async () => page(FIRST, { has_more: true, total: 4, page: 1 }))
		const w = await openLibrary()
		api.shuffleLibrary.mockImplementationOnce(async () =>
			page([FIRST[1], { library_id: "lib-teams", name: "Microsoft Teams", categories: ["Communication"], installed: false }], { has_more: false, total: 4, page: 2 })
		)
		await w.find("[data-test='shuffle-library-more']").trigger("click")
		await flushPromises()
		expect(api.shuffleLibrary.mock.calls[1][1]).toEqual({ q: "", page: 2 })
		expect(w.findAll(".rb-shl-row").map(r => r.attributes("data-library-id"))).toEqual(["lib-cs", "lib/x", "lib-teams"])
		expect(w.find("[data-test='shuffle-library-more']").exists()).toBe(false)
		expect(w.find("[data-test='shuffle-library-shown']").text()).toBe("Showing 3 of 4")
		w.unmount()
	})

	it("drops an answer a newer search replaced", async () => {
		const catalog = await catalogLoaded()
		let release: (v: { data: ShuffleLibraryResponse }) => void = () => {}
		api.shuffleLibrary.mockImplementationOnce(() => new Promise(resolve => (release = resolve)))
		api.shuffleLibrary.mockImplementationOnce(async () => page([FIRST[1]], { total: 1 }))
		const w = mount(ShuffleLibrary, { props: { catalog }, attachTo: document.body })
		await w.find("[data-test='shuffle-library-toggle']").trigger("click")
		await w.find("[data-test='shuffle-library-search']").setValue("okta")
		await w.find("[data-test='shuffle-library-search']").trigger("keydown", { key: "Enter" })
		await flushPromises()
		release(page([{ library_id: "stale", name: "Stale app" }]))
		await flushPromises()
		expect(w.findAll(".rb-shl-row").map(r => r.attributes("data-library-id"))).toEqual(["lib/x"])
		w.unmount()
	})

	it("a search typed just before closing is the one read when the library opens again", async () => {
		const w = await openLibrary()
		vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] })
		api.shuffleLibrary.mockImplementation(async () => page([FIRST[1]], { total: 1 }))
		await w.find("[data-test='shuffle-library-search']").setValue("okta")
		await w.find("[data-test='shuffle-library-toggle']").trigger("click")
		vi.advanceTimersByTime(400)
		await flushPromises()
		expect(api.shuffleLibrary).toHaveBeenCalledTimes(1)
		await w.find("[data-test='shuffle-library-toggle']").trigger("click")
		await flushPromises()
		expect(api.shuffleLibrary).toHaveBeenCalledTimes(2)
		expect(api.shuffleLibrary.mock.calls[1][1]).toEqual({ q: "okta", page: null })
		expect((w.find("[data-test='shuffle-library-search']").element as HTMLInputElement).value).toBe("okta")
		expect(w.findAll(".rb-shl-row").map(r => r.attributes("data-library-id"))).toEqual(["lib/x"])
		// opened again with the same search: nothing asked again
		await w.find("[data-test='shuffle-library-toggle']").trigger("click")
		await w.find("[data-test='shuffle-library-toggle']").trigger("click")
		await flushPromises()
		expect(api.shuffleLibrary).toHaveBeenCalledTimes(2)
		w.unmount()
	})

	it("leaves TheHive and IRIS out (CoPilot covers them) and says so", async () => {
		api.shuffleLibrary.mockImplementation(async () =>
			page([
				FIRST[0],
				{ library_id: "lib-hive", name: "TheHive 5", installed: false },
				{ library_id: "lib-iris", name: "DFIR-IRIS", installed: false },
				{ library_id: "lib-dt", name: "DomainTools Iris", installed: false }
			], { total: 4 })
		)
		const w = await openLibrary()
		expect(w.findAll(".rb-shl-row").map(r => r.attributes("data-library-id"))).toEqual(["lib-cs", "lib-dt"])
		expect(w.find("[data-test='shuffle-library-left-out']").text()).toBe(COPILOT_COVERED_TEXT)
		w.unmount()
	})

	it("an empty answer is said outside the list, and the footer is a polite live region", async () => {
		api.shuffleLibrary.mockImplementation(async () => page([], { total: 0 }))
		const w = await openLibrary()
		const empty = w.find("[data-test='shuffle-library-empty']")
		expect(empty.text()).toBe("The Shuffle library lists no app")
		expect(empty.element.closest("[role=list]")).toBeNull()
		const foot = w.find("[data-test='shuffle-library-foot']")
		expect(foot.attributes("role")).toBe("status")
		expect(foot.attributes("aria-live")).toBe("polite")
		w.unmount()
	})

	it("says a failed read as the API's message, with Retry", async () => {
		api.shuffleLibrary.mockImplementationOnce(async () => {
			throw Object.assign(new Error("x"), { response: { status: 502, data: { success: false, message: "Shuffle is unreachable" } } })
		})
		const w = await openLibrary()
		expect(w.find("[data-test='shuffle-library-error']").text()).toContain("Couldn't read the Shuffle library: Shuffle is unreachable")
		await w.find("[data-test='shuffle-library-error'] button").trigger("click")
		await flushPromises()
		expect(w.findAll(".rb-shl-row")).toHaveLength(2)
		w.unmount()
	})
})

describe("shuffleLibrary: activating an app", () => {
	it("an admin confirms (the app and the customer named), then the route is called and the catalogue read again", async () => {
		auth.admin = true
		api.shuffleLibraryActivate.mockImplementation(async () => ({ data: { success: true, message: "Okta was added to acme's Shuffle", app_id: "org-okta" } }))
		const w = await openLibrary()
		const okta = () => row(w, "lib/x")
		await okta().find("[data-test='shuffle-library-activate']").trigger("click")
		expect(okta().find("[data-test='shuffle-library-confirm']").text()).toContain("This adds Okta to acme's Shuffle organization.")
		await okta().find("[data-test='shuffle-library-cancel']").trigger("click")
		expect(api.shuffleLibraryActivate).not.toHaveBeenCalled()
		expect(okta().find("[data-test='shuffle-library-confirm']").exists()).toBe(false)
		// Escape cancels too
		await okta().find("[data-test='shuffle-library-activate']").trigger("click")
		await okta().find("[data-test='shuffle-library-confirm']").trigger("keydown", { key: "Escape" })
		expect(okta().find("[data-test='shuffle-library-confirm']").exists()).toBe(false)
		const catalogueCalls = api.shuffleCatalogue.mock.calls.length
		await okta().find("[data-test='shuffle-library-activate']").trigger("click")
		await okta().find("[data-test='shuffle-library-confirm-activate']").trigger("click")
		await flushPromises()
		expect(api.shuffleLibraryActivate).toHaveBeenCalledTimes(1)
		expect(api.shuffleLibraryActivate.mock.calls[0].slice(0, 2)).toEqual(["lib/x", "acme"])
		expect(api.shuffleCatalogue.mock.calls.length).toBeGreaterThan(catalogueCalls)
		expect(okta().find("[data-test='shuffle-library-status']").text()).toBe("Okta was added to acme's Shuffle")
		expect(okta().find("[data-test='shuffle-library-installed']").exists()).toBe(true)
		w.unmount()
	})

	it("shows a refusal's message as text, the app still not activated", async () => {
		auth.admin = true
		api.shuffleLibraryActivate.mockImplementation(async () => {
			throw Object.assign(new Error("x"), {
				response: { status: 502, data: { success: false, message: "<b>Plan limit</b> reached: <a href='https://evil.example'>upgrade</a>" } }
			})
		})
		const w = await openLibrary()
		await row(w, "lib/x").find("[data-test='shuffle-library-activate']").trigger("click")
		await row(w, "lib/x").find("[data-test='shuffle-library-confirm-activate']").trigger("click")
		await flushPromises()
		const err = row(w, "lib/x").find("[data-test='shuffle-library-row-error']")
		expect(err.text()).toBe("<b>Plan limit</b> reached: <a href='https://evil.example'>upgrade</a>")
		expect(err.find("b").exists()).toBe(false)
		expect(err.find("a").exists()).toBe(false)
		expect(row(w, "lib/x").find("[data-test='shuffle-library-not-activated']").exists()).toBe(true)
		w.unmount()
	})

	it("a 409 (already in the customer's Shuffle) marks the row installed, says the server's words, and reads the catalogue again", async () => {
		auth.admin = true
		api.shuffleLibraryActivate.mockImplementation(async () => {
			throw Object.assign(new Error("x"), { response: { status: 409, data: { success: false, message: "Okta is already in acme's Shuffle", code: "already_installed" } } })
		})
		const w = await openLibrary()
		const calls = api.shuffleCatalogue.mock.calls.length
		await row(w, "lib/x").find("[data-test='shuffle-library-activate']").trigger("click")
		await row(w, "lib/x").find("[data-test='shuffle-library-confirm-activate']").trigger("click")
		await flushPromises()
		expect(row(w, "lib/x").find("[data-test='shuffle-library-installed']").exists()).toBe(true)
		expect(row(w, "lib/x").find("[data-test='shuffle-library-row-error']").exists()).toBe(false)
		expect(row(w, "lib/x").find("[data-test='shuffle-library-status']").text()).toBe("Okta is already in acme's Shuffle")
		expect(api.shuffleCatalogue.mock.calls.length).toBeGreaterThan(calls)
		await row(w, "lib/x").find("[data-test='shuffle-library-installed']").trigger("click")
		expect(w.emitted("jump")?.at(-1)).toEqual([null, "Okta"])
		w.unmount()
	})

	it("the keyboard focus stays in the row: Escape back to Activate, then the result once answered", async () => {
		auth.admin = true
		let release: (v: { data: { success: boolean; message: string; app_id: string } }) => void = () => {}
		api.shuffleLibraryActivate.mockImplementation(() => new Promise(resolve => (release = resolve)))
		const w = await openLibrary()
		const activateButton = () => row(w, "lib/x").find("[data-test='shuffle-library-activate']")
		await activateButton().trigger("click")
		await flushPromises()
		expect(document.activeElement).toBe(row(w, "lib/x").find("[data-test='shuffle-library-cancel']").element)
		await row(w, "lib/x").find("[data-test='shuffle-library-confirm']").trigger("keydown", { key: "Escape" })
		await flushPromises()
		expect(document.activeElement).toBe(activateButton().element)
		await activateButton().trigger("click")
		await row(w, "lib/x").find("[data-test='shuffle-library-confirm-activate']").trigger("click")
		await flushPromises()
		// the request runs: the button stays, focused, and reads Activating
		expect(activateButton().text()).toBe("Activating")
		expect(activateButton().attributes("aria-disabled")).toBe("true")
		expect(document.activeElement).toBe(activateButton().element)
		await activateButton().trigger("click")
		expect(row(w, "lib/x").find("[data-test='shuffle-library-confirm']").exists()).toBe(false)
		release({ data: { success: true, message: "Okta was added", app_id: "org-okta" } })
		await flushPromises()
		expect(document.activeElement).toBe(row(w, "lib/x").find("[data-test='shuffle-library-status']").element)
		w.unmount()
	})

	it("an activation in flight for one customer never shows on another customer's row", async () => {
		auth.admin = true
		let release: (v: { data: { success: boolean; message: string; app_id: string } }) => void = () => {}
		api.shuffleLibraryActivate.mockImplementation(() => new Promise(resolve => (release = resolve)))
		const catalog = await catalogLoaded()
		const w = mount(ShuffleLibrary, { props: { catalog }, attachTo: document.body })
		await w.find("[data-test='shuffle-library-toggle']").trigger("click")
		await flushPromises()
		await row(w, "lib/x").find("[data-test='shuffle-library-activate']").trigger("click")
		await row(w, "lib/x").find("[data-test='shuffle-library-confirm-activate']").trigger("click")
		await flushPromises()
		expect(row(w, "lib/x").find("[data-test='shuffle-library-activate']").text()).toBe("Activating")
		catalog.setShuffleCustomer(() => "globex")
		await flushPromises()
		expect(api.shuffleLibrary.mock.calls.at(-1)?.[0]).toBe("globex")
		const other = row(w, "lib/x").find("[data-test='shuffle-library-activate']")
		expect(other.text()).toBe("Activate in Shuffle")
		expect(other.attributes("aria-disabled")).toBeUndefined()
		release({ data: { success: true, message: "Okta was added to acme", app_id: "org-okta" } })
		await flushPromises()
		// acme's answer changes nothing on globex's rows
		expect(row(w, "lib/x").find("[data-test='shuffle-library-not-activated']").exists()).toBe(true)
		expect(row(w, "lib/x").find("[data-test='shuffle-library-status']").exists()).toBe(false)
		w.unmount()
	})

	it("a 200 that says no is a refusal too", async () => {
		auth.admin = true
		api.shuffleLibraryActivate.mockImplementation(async () => ({ data: { success: false, message: "Okta is already installed" } }))
		const w = await openLibrary()
		await row(w, "lib/x").find("[data-test='shuffle-library-activate']").trigger("click")
		await row(w, "lib/x").find("[data-test='shuffle-library-confirm-activate']").trigger("click")
		await flushPromises()
		expect(row(w, "lib/x").find("[data-test='shuffle-library-row-error']").text()).toBe("Okta is already installed")
		w.unmount()
	})

	it("a non-admin is told to ask an admin, with no Activate", async () => {
		const w = await openLibrary()
		expect(row(w, "lib/x").find("[data-test='shuffle-library-ask-admin']").text()).toBe("Ask an admin to activate this app")
		expect(w.find("[data-test='shuffle-library-activate']").exists()).toBe(false)
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-ask-admin']").exists()).toBe(false)
		w.unmount()
	})

	it("an installed app's tag says jump, with its org id and name", async () => {
		const w = await openLibrary()
		await row(w, "lib-cs").find("[data-test='shuffle-library-installed']").trigger("click")
		expect(w.emitted("jump")?.[0]).toEqual(["org-cs", "CrowdStrike Falcon"])
		w.unmount()
	})
})

describe("shuffleLibrary: the credential is added in Shuffle", () => {
	async function withCatalogue(url: string | null) {
		api.shuffleCatalogue.mockImplementation(async () => ({ data: withSingulAndSetup(url) }))
		api.shuffleLibrary.mockImplementation(async () => page([{ library_id: "lib-okta", name: "Okta", installed: true, app_id: "app-okta" }]))
		return openLibrary()
	}

	it("links an https credential page in a new tab, never a form", async () => {
		const w = await withCatalogue(SETUP_URL)
		const link = row(w, "lib-okta").find("a[data-test='sh-cred-link']")
		expect(link.attributes("href")).toBe(SETUP_URL)
		expect(link.attributes("target")).toBe("_blank")
		expect(link.attributes("rel")).toBe("noopener noreferrer")
		expect(link.text()).toBe("Add the credential in Shuffle")
		expect(w.find("input[type=password]").exists()).toBe(false)
		w.unmount()
	})

	it("a javascript: URL is words only, no link", async () => {
		const w = await withCatalogue("javascript:alert(1)")
		expect(row(w, "lib-okta").find("a").exists()).toBe(false)
		expect(row(w, "lib-okta").find("[data-test='sh-cred-text']").exists()).toBe(true)
		w.unmount()
	})

	it("the action's documentation says it too, and not once a credential is saved", async () => {
		api.shuffleCatalogue.mockImplementation(async () => ({ data: withSingulAndSetup(SETUP_URL) }))
		const catalog = await catalogLoaded()
		const app = catalog.model.value.apps.find(a => a.id === "shuffle") ?? null
		const okta = catalog.model.value.entries.find(e => e.meta.shuffle?.appId === "app-okta")
		if (!okta) throw new Error("no Okta entry")
		const w = mount(ActionDoc, { props: { entry: okta, app } })
		expect(w.find("[data-test='shuffle-credential-setup']").text()).toContain("Okta needs a saved credential")
		expect(w.find("a[data-test='sh-cred-link']").attributes("href")).toBe(SETUP_URL)
		w.unmount()
		resetCatalog()
		api.shuffleCatalogue.mockImplementation(async () => ({ data: oktaCatalogue(SETUP_URL, true) }))
		const again = await catalogLoaded()
		const saved = again.model.value.entries.find(e => e.meta.shuffle?.appId === "app-okta")
		if (!saved) throw new Error("no Okta entry")
		const w2 = mount(ActionDoc, { props: { entry: saved, app: again.model.value.apps.find(a => a.id === "shuffle") ?? null } })
		expect(w2.find("[data-test='shuffle-credential-setup']").exists()).toBe(false)
		w2.unmount()
	})
})

describe("appsPage: the Shuffle app page with its library", () => {
	it("shows the library toggle, and a jump opens the app's first action", async () => {
		api.shuffleCatalogue.mockImplementation(async () => ({ data: oktaCatalogue(SETUP_URL, true) }))
		const catalog = await catalogLoaded()
		const w = mount(AppsPage, { props: { catalog, appId: "shuffle", action: null }, attachTo: document.body })
		await flushPromises()
		expect(w.find(".rb-ap-app-head [data-test='shuffle-library-toggle']").exists()).toBe(true)
		const app = catalog.model.value.apps.find(a => a.id === "shuffle")
		const first = app?.entries.find(e => e.meta.shuffle?.appId === "app-wazuh")
		if (!app || !first) throw new Error("no Wazuh entry")
		w.findComponent(ShuffleLibrary).vm.$emit("jump", "app-wazuh", "Wazuh")
		await flushPromises()
		expect(w.emitted("open-action")?.at(-1)).toEqual([entryRef(app, first)])
		// an id the catalogue doesn't know: by the exact name
		w.findComponent(ShuffleLibrary).vm.$emit("jump", "lib-okta", "Okta")
		await flushPromises()
		const okta = app.entries.find(e => e.meta.shuffle?.appId === "app-okta")
		if (!okta) throw new Error("no Okta entry")
		expect(w.emitted("open-action")?.at(-1)).toEqual([entryRef(app, okta)])
		w.unmount()
	})

	it("an installed app with no action listed yet is said, the catalogue read again, and said once the read is in", async () => {
		const catalog = await catalogLoaded()
		const w = mount(AppsPage, { props: { catalog, appId: "shuffle", action: null }, attachTo: document.body })
		await flushPromises()
		const calls = api.shuffleCatalogue.mock.calls.length
		const before = w.emitted("open-action")?.length ?? 0
		let release: (v: { data: ShuffleCatalogueResponse }) => void = () => {}
		api.shuffleCatalogue.mockImplementationOnce(() => new Promise(resolve => (release = resolve)))
		w.findComponent(ShuffleLibrary).vm.$emit("jump", "org-new", "Brand new app")
		await flushPromises()
		expect(w.find("[data-test='shuffle-library-jump-note']").text()).toContain("Brand new app has no action listed yet; reading this customer's Shuffle again")
		expect(api.shuffleCatalogue.mock.calls.length).toBeGreaterThan(calls)
		release({ data: catalogueAnswer() })
		await flushPromises()
		expect(w.emitted("open-action")?.length ?? 0).toBe(before)
		expect(w.find("[data-test='shuffle-library-jump-note']").text()).toBe("Brand new app has no action listed in this customer's Shuffle")
		w.unmount()
	})

	it("the note gives way to the app's action once the reread lists it (the usual path right after activation)", async () => {
		const catalog = await catalogLoaded()
		const w = mount(AppsPage, { props: { catalog, appId: "shuffle", action: null }, attachTo: document.body })
		await flushPromises()
		const withNew = catalogueAnswer()
		withNew.apps.push({
			app_id: "org-new",
			name: "Brand new app",
			categories: ["EDR"],
			credential_required: false,
			credentials: [],
			actions: [{ name: "list_hosts", title: "List hosts", description: "Lists hosts.", risk: "read", hints: { read_only: true } }]
		})
		let release: (v: { data: ShuffleCatalogueResponse }) => void = () => {}
		api.shuffleCatalogue.mockImplementationOnce(() => new Promise(resolve => (release = resolve)))
		w.findComponent(ShuffleLibrary).vm.$emit("jump", "org-new", "Brand new app")
		await flushPromises()
		expect(w.find("[data-test='shuffle-library-jump-note']").exists()).toBe(true)
		release({ data: withNew })
		await flushPromises()
		const app = catalog.model.value.apps.find(a => a.id === "shuffle")
		const fresh = app?.entries.find(e => e.meta.shuffle?.appId === "org-new")
		if (!app || !fresh) throw new Error("no new entry")
		expect(w.emitted("open-action")?.at(-1)).toEqual([entryRef(app, fresh)])
		expect(w.find("[data-test='shuffle-library-jump-note']").exists()).toBe(false)
		w.unmount()
	})

	it("the note goes with another customer, and a reread for the old one says nothing", async () => {
		const catalog = await catalogLoaded()
		const w = mount(AppsPage, { props: { catalog, appId: "shuffle", action: null }, attachTo: document.body })
		await flushPromises()
		let release: (v: { data: ShuffleCatalogueResponse }) => void = () => {}
		api.shuffleCatalogue.mockImplementationOnce(() => new Promise(resolve => (release = resolve)))
		w.findComponent(ShuffleLibrary).vm.$emit("jump", "org-new", "Brand new app")
		await flushPromises()
		expect(w.find("[data-test='shuffle-library-jump-note']").exists()).toBe(true)
		catalog.setShuffleCustomer(() => "globex")
		await flushPromises()
		expect(w.find("[data-test='shuffle-library-jump-note']").exists()).toBe(false)
		release({ data: catalogueAnswer() })
		await flushPromises()
		expect(w.find("[data-test='shuffle-library-jump-note']").exists()).toBe(false)
		w.unmount()
	})

	it("on a wide page, a jump puts the focus on the opened action's documentation", async () => {
		const catalog = await catalogLoaded()
		const w = mount(AppsPage, { props: { catalog, appId: "shuffle", action: null }, attachTo: document.body })
		await flushPromises()
		w.findComponent(ShuffleLibrary).vm.$emit("jump", "app-wazuh", "Wazuh")
		await flushPromises()
		const opened = w.emitted("open-action")?.at(-1)?.[0]
		if (typeof opened !== "string") throw new TypeError("no action opened")
		await w.setProps({ action: opened })
		await flushPromises()
		expect(document.activeElement?.closest(".rb-ap-doc")).not.toBeNull()
		// the same action again: focused again, with no route change asked
		;(document.activeElement as HTMLElement | null)?.blur()
		const asked = w.emitted("open-action")?.length ?? 0
		w.findComponent(ShuffleLibrary).vm.$emit("jump", "app-wazuh", "Wazuh")
		await flushPromises()
		expect(w.emitted("open-action")?.length ?? 0).toBe(asked)
		expect(document.activeElement?.closest(".rb-ap-doc")).not.toBeNull()
		w.unmount()
	})

	it("the Singul pseudo-app is listed like any app, with its explanation", async () => {
		api.shuffleCatalogue.mockImplementation(async () => ({ data: withSingulAndSetup() }))
		const catalog = await catalogLoaded()
		const w = mount(AppsPage, { props: { catalog, appId: "shuffle", action: null }, attachTo: document.body })
		await flushPromises()
		expect(w.find(".rb-ap-app-head").text()).toContain(`Any tool (Shuffle Singul): ${SINGUL_EXPLANATION}`)
		expect(w.text()).toContain("Any tool (Shuffle Singul)")
		expect(w.text()).toContain("Isolate host")
		w.unmount()
	})
})
