/**
 * SH9: the Shuffle library's filters, app preview, admin removal and states, against SH7a's real contract (mocked).
 * - Category and action-label filters come from the answer's facets ("SIEM (49)"). Changing one asks for the first
 *   page again and replaces the list; a pending typed search goes with it in one request.
 * - The search box takes 100 characters (the server's limit) and says so.
 * - "Show actions" reads an app's preview once per customer and app, and lists each action whole. Excluded actions
 *   are tagged, and the risk note is shown.
 * - An admin's "Remove from Shuffle" is confirmed (app and customer named). A 409 in_use names the saved playbooks;
 *   "Remove anyway" re-sends with force=true.
 * - A 503 is busy (the server's words, Try again, no automatic retry), a 404 means the library is turned off (no
 *   search), and a 502 is a failure with Try again. installed_unknown is said.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { ShuffleLibraryPreviewResponse, ShuffleLibraryResponse } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { NSelect } from "naive-ui"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { resetMemoryPrefs } from "../prefs"
import { INSTALLED_RISK_TEXT, INSTALLED_UNKNOWN_TEXT, LIBRARY_OFF_TEXT, QUERY_LIMIT_TEXT } from "../shuffleLibrary"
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
	shuffleLibraryPreview: vi.fn(),
	shuffleLibraryDeactivate: vi.fn()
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

const LONG_DESC = `${"Contains every word Shuffle sent about this action, never cut. ".repeat(10)}The end.`
const FACETS = { categories: { SIEM: 49, EDR: 12 }, labels: { "Isolate host": 5 } }

function page(apps: ShuffleLibraryResponse["apps"], over: Partial<ShuffleLibraryResponse> = {}): { data: ShuffleLibraryResponse } {
	return { data: { success: true, message: "ok", apps, total: 3, page: 0, has_more: false, facets: FACETS, ...over } }
}

const FIRST = [
	{ library_id: "lib-cs", name: "CrowdStrike Falcon", description: "EDR", categories: ["EDR"], installed: true, app_id: "org-cs", actions_count: 12 },
	{ library_id: "lib/x", name: "Okta", description: "Identity provider", categories: ["IAM"], installed: false, app_id: null, actions_count: 30 }
]
const SIEM_ONLY = [{ library_id: "lib-wazuh", name: "Wazuh", categories: ["SIEM"], installed: false }]

function preview(over: Partial<ShuffleLibraryPreviewResponse["app"]> = {}): { data: ShuffleLibraryPreviewResponse } {
	return {
		data: {
			success: true,
			message: "2 action(s)",
			app: {
				library_id: "lib-cs",
				name: "CrowdStrike Falcon",
				installed: true,
				risk_note: "An action's risk is known once the app is in this customer's Shuffle (from its safety hints)",
				actions: [
					{
						name: "contain_host",
						label: "Contain host",
						description: LONG_DESC,
						parameters: [{ name: "host_id", required: true }, { name: "comment" }, { name: "ticket", required: false }]
					},
					{ name: "run_script", label: "Run script", description: "Runs a script on the host.", parameters: [], excluded: true, excluded_reason: "runs code" }
				],
				...over
			}
		}
	}
}

function failure(status: number, data: Record<string, unknown>) {
	return Object.assign(new Error("x"), { response: { status, data } })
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
	api.shuffleLibraryPreview.mockImplementation(async () => preview())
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
function rowIds(w: VueWrapper): (string | undefined)[] {
	return w.findAll(".rb-shl-row").map(r => r.attributes("data-library-id"))
}
function selects(w: VueWrapper) {
	const all = w.findAllComponents(NSelect)
	return { category: all[0], label: all[1] }
}
function lastOpts(): unknown {
	return api.shuffleLibrary.mock.calls.at(-1)?.[1]
}

describe("sH9: category and label filters", () => {
	it("offers the answer's facets with their counts, as text", async () => {
		const w = await openLibrary()
		const { category, label } = selects(w)
		expect(category.props("options")).toEqual([
			{ label: "SIEM (49)", value: "SIEM" },
			{ label: "EDR (12)", value: "EDR" }
		])
		expect(label.props("options")).toEqual([{ label: "Isolate host (5)", value: "Isolate host" }])
		expect(category.props("filterable")).toBe(true)
		expect(category.props("clearable")).toBe(true)
		expect(w.find("[data-test='shuffle-library-category']").text()).toContain("Category")
		expect(w.find("[data-test='shuffle-library-label']").text()).toContain("Action label")
		w.unmount()
	})

	it("picking a category asks for the first page with it and replaces the list; the foot names it whole", async () => {
		const w = await openLibrary()
		api.shuffleLibrary.mockImplementation(async () => page(SIEM_ONLY, { total: 1 }))
		selects(w).category.vm.$emit("update:value", "SIEM")
		await flushPromises()
		expect(api.shuffleLibrary).toHaveBeenCalledTimes(2)
		expect(api.shuffleLibrary.mock.calls[1][0]).toBe("acme")
		expect(lastOpts()).toEqual({ q: "", page: null, category: "SIEM" })
		expect(rowIds(w)).toEqual(["lib-wazuh"])
		expect(w.find("[data-test='shuffle-library-active-filters']").text()).toBe("Filtered by Category: SIEM")
		expect(selects(w).category.props("value")).toBe("SIEM")
		// cleared: no category sent
		api.shuffleLibrary.mockImplementation(async () => page(FIRST))
		selects(w).category.vm.$emit("update:value", null)
		await flushPromises()
		expect(lastOpts()).toEqual({ q: "", page: null })
		expect(Object.keys(lastOpts() as object)).not.toContain("category")
		expect(w.find("[data-test='shuffle-library-active-filters']").exists()).toBe(false)
		w.unmount()
	})

	it("after Load more, a label resets to the first page and the rows are only the new answer's", async () => {
		api.shuffleLibrary.mockImplementationOnce(async () => page(FIRST, { has_more: true, total: 4, page: 0 }))
		const w = await openLibrary()
		api.shuffleLibrary.mockImplementationOnce(async () => page([{ library_id: "lib-teams", name: "Microsoft Teams", installed: false }], { total: 4, page: 1 }))
		await w.find("[data-test='shuffle-library-more']").trigger("click")
		await flushPromises()
		expect(lastOpts()).toEqual({ q: "", page: 1 })
		expect(rowIds(w)).toEqual(["lib-cs", "lib/x", "lib-teams"])
		api.shuffleLibrary.mockImplementationOnce(async () => page([FIRST[0]], { total: 1 }))
		selects(w).label.vm.$emit("update:value", "Isolate host")
		await flushPromises()
		expect(lastOpts()).toEqual({ q: "", page: null, label: "Isolate host" })
		expect(rowIds(w)).toEqual(["lib-cs"])
		expect(w.find("[data-test='shuffle-library-active-filters']").text()).toBe("Filtered by Action label: Isolate host")
		w.unmount()
	})

	it("a search still waiting on its pause goes with the filter, in one request", async () => {
		const w = await openLibrary()
		vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] })
		await w.find("[data-test='shuffle-library-search']").setValue("crowd")
		selects(w).category.vm.$emit("update:value", "EDR")
		await flushPromises()
		expect(api.shuffleLibrary).toHaveBeenCalledTimes(2)
		expect(lastOpts()).toEqual({ q: "crowd", page: null, category: "EDR" })
		vi.advanceTimersByTime(1000)
		await flushPromises()
		expect(api.shuffleLibrary).toHaveBeenCalledTimes(2)
		w.unmount()
	})

	it("a selected filter the new answer no longer lists stays named in its options", async () => {
		const w = await openLibrary()
		api.shuffleLibrary.mockImplementation(async () => page(SIEM_ONLY, { facets: { categories: { EDR: 3 }, labels: {} } }))
		selects(w).category.vm.$emit("update:value", "SIEM")
		await flushPromises()
		expect(selects(w).category.props("options")).toEqual([
			{ label: "SIEM", value: "SIEM" },
			{ label: "EDR (3)", value: "EDR" }
		])
		w.unmount()
	})

	it("a filtered answer with no app says no match", async () => {
		const w = await openLibrary()
		api.shuffleLibrary.mockImplementation(async () => page([], { total: 0 }))
		selects(w).label.vm.$emit("update:value", "Isolate host")
		await flushPromises()
		expect(w.find("[data-test='shuffle-library-empty']").text()).toBe("No Shuffle app matches")
		w.unmount()
	})
})

describe("sH9: the search's limit", () => {
	it("the box takes 100 characters and says so at the limit", async () => {
		const w = await openLibrary()
		const input = w.find("[data-test='shuffle-library-search']")
		expect(input.attributes("maxlength")).toBe("100")
		expect(w.find("[data-test='shuffle-library-query-limit']").exists()).toBe(false)
		await input.setValue("a".repeat(100))
		expect(w.find("[data-test='shuffle-library-query-limit']").text()).toBe(QUERY_LIMIT_TEXT)
		expect(input.attributes("aria-describedby")).toBe(w.find("[data-test='shuffle-library-query-limit']").attributes("id"))
		w.unmount()
	})

	it("a longer pasted text is clamped to 100 characters before it is sent", async () => {
		const w = await openLibrary()
		vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] })
		const input = w.find("[data-test='shuffle-library-search']")
		await input.setValue("b".repeat(130))
		await flushPromises()
		expect((input.element as HTMLInputElement).value).toHaveLength(100)
		vi.advanceTimersByTime(400)
		await flushPromises()
		expect(api.shuffleLibrary).toHaveBeenCalledTimes(2)
		expect((lastOpts() as { q: string }).q).toHaveLength(100)
		w.unmount()
	})
})

describe("sH9: an app's actions before activation", () => {
	it("show actions reads the preview once and lists each action whole, excluded ones tagged, with the risk note", async () => {
		const w = await openLibrary()
		const toggle = () => row(w, "lib-cs").find("[data-test='shuffle-library-preview-toggle']")
		expect(toggle().text()).toBe("Show actions")
		expect(toggle().attributes("aria-expanded")).toBe("false")
		await toggle().trigger("click")
		await flushPromises()
		expect(api.shuffleLibraryPreview).toHaveBeenCalledTimes(1)
		expect(api.shuffleLibraryPreview.mock.calls[0].slice(0, 2)).toEqual(["lib-cs", "acme"])
		expect(toggle().text()).toBe("Hide actions")
		expect(toggle().attributes("aria-expanded")).toBe("true")
		const pv = row(w, "lib-cs").find("[data-test='shuffle-library-preview']")
		expect(toggle().attributes("aria-controls")).toBe(pv.attributes("id"))
		const actions = pv.findAll("[data-test='shuffle-library-action']")
		expect(actions).toHaveLength(2)
		expect(actions[0].find(".rb-shp-label").text()).toBe("Contain host")
		expect(actions[0].find(".rb-shp-name").text()).toBe("contain_host")
		expect(actions[0].find(".rb-shp-desc").text()).toBe(LONG_DESC)
		expect(actions[0].find("[data-test='shuffle-library-params']").text()).toBe("Required inputs: host_id · 2 optional")
		expect(actions[0].find("[data-test='shuffle-library-excluded']").exists()).toBe(false)
		expect(actions[1].find("[data-test='shuffle-library-params']").text()).toBe("No required inputs")
		expect(actions[1].find("[data-test='shuffle-library-excluded']").text()).toBe("Excluded: runs code")
		// lib-cs is in the customer's Shuffle: the note points to the catalogue rather than saying its risk is unknown
		expect(pv.find("[data-test='shuffle-library-risk-note']").text()).toBe(INSTALLED_RISK_TEXT)
		// hidden and shown again: read once
		await toggle().trigger("click")
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-preview']").exists()).toBe(false)
		await toggle().trigger("click")
		await flushPromises()
		expect(api.shuffleLibraryPreview).toHaveBeenCalledTimes(1)
		expect(row(w, "lib-cs").findAll("[data-test='shuffle-library-action']")).toHaveLength(2)
		w.unmount()
	})

	it("the preview read is kept across a new search for the session", async () => {
		const w = await openLibrary()
		await row(w, "lib-cs").find("[data-test='shuffle-library-preview-toggle']").trigger("click")
		await flushPromises()
		await w.find("[data-test='shuffle-library-search']").setValue("crowd")
		await w.find("[data-test='shuffle-library-search']").trigger("keydown", { key: "Enter" })
		await flushPromises()
		expect(api.shuffleLibrary).toHaveBeenCalledTimes(2)
		const toggle = row(w, "lib-cs").find("[data-test='shuffle-library-preview-toggle']")
		if (toggle.attributes("aria-expanded") !== "true") await toggle.trigger("click")
		await flushPromises()
		expect(api.shuffleLibraryPreview).toHaveBeenCalledTimes(1)
		expect(row(w, "lib-cs").findAll("[data-test='shuffle-library-action']")).toHaveLength(2)
		w.unmount()
	})

	it("a failed preview says the server's words with Try again, which reads it again", async () => {
		api.shuffleLibraryPreview.mockImplementationOnce(async () => {
			throw failure(502, { success: false, message: "Shuffle didn't answer" })
		})
		const w = await openLibrary()
		await row(w, "lib-cs").find("[data-test='shuffle-library-preview-toggle']").trigger("click")
		await flushPromises()
		const err = row(w, "lib-cs").find("[data-test='shuffle-library-preview-error']")
		expect(err.text()).toContain("Couldn't read this app's actions: Shuffle didn't answer")
		await err.find("[data-test='shuffle-library-preview-retry']").trigger("click")
		await flushPromises()
		expect(api.shuffleLibraryPreview).toHaveBeenCalledTimes(2)
		expect(row(w, "lib-cs").findAll("[data-test='shuffle-library-action']")).toHaveLength(2)
		w.unmount()
	})

	it("every string of a preview is text, never markup", async () => {
		api.shuffleLibraryPreview.mockImplementation(async () =>
			preview({ actions: [{ name: "x", label: "<b>x</b>", description: "<img src=x onerror=alert(1)>", parameters: [{ name: "<i>p</i>", required: true }] }] })
		)
		const w = await openLibrary()
		await row(w, "lib-cs").find("[data-test='shuffle-library-preview-toggle']").trigger("click")
		await flushPromises()
		const pv = row(w, "lib-cs").find("[data-test='shuffle-library-preview']")
		expect(pv.find(".rb-shp-label").text()).toBe("<b>x</b>")
		expect(pv.find("b").exists()).toBe(false)
		expect(pv.find("img").exists()).toBe(false)
		expect(pv.find("i:not(.icon-stub)").exists()).toBe(false)
		expect(pv.find("[data-test='shuffle-library-params']").text()).toBe("Required inputs: <i>p</i>")
		w.unmount()
	})
})

describe("sH9: removing an app (admin)", () => {
	it("a non-admin sees no removal", async () => {
		const w = await openLibrary()
		expect(w.find("[data-test='shuffle-library-deactivate']").exists()).toBe(false)
		w.unmount()
	})

	it("an admin confirms (app and customer named, Cancel focused); Cancel and Escape send nothing", async () => {
		auth.admin = true
		const w = await openLibrary()
		const cs = () => row(w, "lib-cs")
		expect(cs().find("[data-test='shuffle-library-deactivate']").text()).toBe("Remove from Shuffle")
		await cs().find("[data-test='shuffle-library-deactivate']").trigger("click")
		await flushPromises()
		const confirm = cs().find("[data-test='shuffle-library-deactivate-confirm']")
		expect(confirm.text()).toContain("This removes CrowdStrike Falcon from acme's Shuffle organization.")
		expect(document.activeElement).toBe(cs().find("[data-test='shuffle-library-deactivate-cancel']").element)
		await cs().find("[data-test='shuffle-library-deactivate-cancel']").trigger("click")
		expect(cs().find("[data-test='shuffle-library-deactivate-confirm']").exists()).toBe(false)
		await cs().find("[data-test='shuffle-library-deactivate']").trigger("click")
		await cs().find("[data-test='shuffle-library-deactivate-confirm']").trigger("keydown", { key: "Escape" })
		await flushPromises()
		expect(cs().find("[data-test='shuffle-library-deactivate-confirm']").exists()).toBe(false)
		expect(document.activeElement).toBe(cs().find("[data-test='shuffle-library-deactivate']").element)
		expect(api.shuffleLibraryDeactivate).not.toHaveBeenCalled()
		w.unmount()
	})

	it("in use: the playbooks are named as text, then Remove anyway re-sends with force; done, the row and list are read again", async () => {
		auth.admin = true
		api.shuffleLibraryDeactivate.mockImplementationOnce(async () => {
			throw failure(409, {
				success: false,
				message: "Saved playbooks use this app; remove it anyway only if they no longer need it",
				code: "in_use",
				playbooks: ["Isolate host playbook", "<b>Phishing triage</b>"]
			})
		})
		api.shuffleLibraryDeactivate.mockImplementationOnce(async () => ({
			data: { success: true, message: "CrowdStrike Falcon removed from this customer's Shuffle", app_id: "org-cs", name: "CrowdStrike Falcon", library_id: "lib-cs", playbooks: ["Isolate host playbook"] }
		}))
		const w = await openLibrary()
		const cs = () => row(w, "lib-cs")
		await cs().find("[data-test='shuffle-library-deactivate']").trigger("click")
		await cs().find("[data-test='shuffle-library-confirm-deactivate']").trigger("click")
		await flushPromises()
		expect(api.shuffleLibraryDeactivate).toHaveBeenCalledTimes(1)
		expect(api.shuffleLibraryDeactivate.mock.calls[0].slice(0, 3)).toEqual(["lib-cs", "acme", { force: false }])
		const inUse = cs().find("[data-test='shuffle-library-in-use']")
		expect(inUse.findAll("li").map(li => li.text())).toEqual(["Isolate host playbook", "<b>Phishing triage</b>"])
		expect(inUse.find("b").exists()).toBe(false)
		expect(cs().find("[data-test='shuffle-library-in-use-message']").text()).toBe(
			"Saved playbooks use this app; remove it anyway only if they no longer need it"
		)
		expect(document.activeElement).toBe(cs().find("[data-test='shuffle-library-deactivate-cancel']").element)
		const catalogueCalls = api.shuffleCatalogue.mock.calls.length
		const libraryCalls = api.shuffleLibrary.mock.calls.length
		api.shuffleLibrary.mockImplementation(async () => page([{ ...FIRST[0], installed: false, app_id: null }, FIRST[1]]))
		await cs().find("[data-test='shuffle-library-remove-anyway']").trigger("click")
		await flushPromises()
		expect(api.shuffleLibraryDeactivate.mock.calls.at(-1)?.slice(0, 3)).toEqual(["lib-cs", "acme", { force: true }])
		expect(api.shuffleCatalogue.mock.calls.length).toBeGreaterThan(catalogueCalls)
		expect(api.shuffleLibrary.mock.calls.length).toBe(libraryCalls + 1)
		expect(lastOpts()).toEqual({ q: "", page: null })
		expect(cs().find("[data-test='shuffle-library-not-activated']").exists()).toBe(true)
		// a forced removal names the saved playbooks that still use the app
		expect(cs().find("[data-test='shuffle-library-status']").text()).toBe(
			"CrowdStrike Falcon removed from this customer's Shuffle. Saved playbooks that still use it: Isolate host playbook"
		)
		expect(cs().find("[data-test='shuffle-library-deactivate']").exists()).toBe(false)
		w.unmount()
	})

	it("a 409 not_installed marks the row not activated in the server's words", async () => {
		auth.admin = true
		api.shuffleLibraryDeactivate.mockImplementation(async () => {
			throw failure(409, { success: false, message: "This customer's Shuffle doesn't have this app", code: "not_installed" })
		})
		const w = await openLibrary()
		await row(w, "lib-cs").find("[data-test='shuffle-library-deactivate']").trigger("click")
		await row(w, "lib-cs").find("[data-test='shuffle-library-confirm-deactivate']").trigger("click")
		await flushPromises()
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-not-activated']").exists()).toBe(true)
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-status']").text()).toBe("This customer's Shuffle doesn't have this app")
		w.unmount()
	})

	it("a 502 is a row error, as text, the app still installed", async () => {
		auth.admin = true
		api.shuffleLibraryDeactivate.mockImplementation(async () => {
			throw failure(502, { success: false, message: "<b>Shuffle</b> refused: app in use by a workflow" })
		})
		const w = await openLibrary()
		await row(w, "lib-cs").find("[data-test='shuffle-library-deactivate']").trigger("click")
		await row(w, "lib-cs").find("[data-test='shuffle-library-confirm-deactivate']").trigger("click")
		await flushPromises()
		const err = row(w, "lib-cs").find("[data-test='shuffle-library-row-error']")
		expect(err.text()).toBe("<b>Shuffle</b> refused: app in use by a workflow")
		expect(err.find("b").exists()).toBe(false)
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-installed']").exists()).toBe(true)
		w.unmount()
	})
})

describe("sH9: the library's states", () => {
	it("busy (503): the server's words and Try again, never asked again on its own", async () => {
		api.shuffleLibrary.mockImplementationOnce(async () => {
			throw failure(503, { success: false, message: "Shuffle's app library is busy; try again in a few minutes" })
		})
		const w = await openLibrary()
		vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval"] })
		const err = w.find("[data-test='shuffle-library-error']")
		expect(err.attributes("data-kind")).toBe("busy")
		expect(err.find("span").text()).toBe("Shuffle's app library is busy; try again in a few minutes")
		expect(err.find("[data-test='shuffle-library-retry']").text()).toBe("Try again")
		vi.advanceTimersByTime(60_000)
		await flushPromises()
		expect(api.shuffleLibrary).toHaveBeenCalledTimes(1)
		await err.find("[data-test='shuffle-library-retry']").trigger("click")
		await flushPromises()
		expect(api.shuffleLibrary).toHaveBeenCalledTimes(2)
		expect(w.find("[data-test='shuffle-library-error']").exists()).toBe(false)
		expect(rowIds(w)).toEqual(["lib-cs", "lib/x"])
		w.unmount()
	})

	it("turned off (404): said, with no search, filters or list", async () => {
		api.shuffleLibrary.mockImplementation(async () => {
			throw failure(404, { success: false, message: "The Shuffle app library is turned off in this deployment" })
		})
		const w = await openLibrary()
		expect(w.find("[data-test='shuffle-library-off']").text()).toBe(LIBRARY_OFF_TEXT)
		expect(w.find("[data-test='shuffle-library-search']").exists()).toBe(false)
		expect(w.findAllComponents(NSelect)).toHaveLength(0)
		expect(w.find(".rb-shl-results").exists()).toBe(false)
		expect(w.find("[data-test='shuffle-library-more']").exists()).toBe(false)
		expect(w.find("[data-test='shuffle-library-error']").exists()).toBe(false)
		w.unmount()
	})

	it("failed (502): the server's message and Try again", async () => {
		api.shuffleLibrary.mockImplementationOnce(async () => {
			throw failure(502, { success: false, message: "The Shuffle app library could not be searched" })
		})
		const w = await openLibrary()
		const err = w.find("[data-test='shuffle-library-error']")
		expect(err.attributes("data-kind")).toBe("failed")
		expect(err.text()).toContain("Couldn't read the Shuffle library: The Shuffle app library could not be searched")
		expect(err.find("[data-test='shuffle-library-retry']").text()).toBe("Try again")
		await err.find("[data-test='shuffle-library-retry']").trigger("click")
		await flushPromises()
		expect(rowIds(w)).toEqual(["lib-cs", "lib/x"])
		w.unmount()
	})

	it("says when installed tags may be missing", async () => {
		api.shuffleLibrary.mockImplementation(async () => page(FIRST, { installed_unknown: true }))
		const w = await openLibrary()
		expect(w.find("[data-test='shuffle-library-installed-unknown']").text()).toBe(INSTALLED_UNKNOWN_TEXT)
		w.unmount()
	})

	it("never fetches an app's image", async () => {
		api.shuffleLibrary.mockImplementation(async () => page([{ ...FIRST[0], image_url: "https://third-party.example/logo.png" }]))
		const w = await openLibrary()
		expect(w.find("img").exists()).toBe(false)
		expect(w.html()).not.toContain("third-party.example")
		w.unmount()
	})
})

describe("sH9 review: activation refusals, rows and names", () => {
	it("a 409 no_shuffle adds nothing: the row stays not activated with the server's words as an error", async () => {
		auth.admin = true
		api.shuffleLibraryActivate.mockImplementation(async () => {
			throw failure(409, { success: false, message: "This customer has no Shuffle organization", code: "no_shuffle" })
		})
		const w = await openLibrary()
		const calls = api.shuffleCatalogue.mock.calls.length
		await row(w, "lib/x").find("[data-test='shuffle-library-activate']").trigger("click")
		await row(w, "lib/x").find("[data-test='shuffle-library-confirm-activate']").trigger("click")
		await flushPromises()
		expect(row(w, "lib/x").find("[data-test='shuffle-library-not-activated']").exists()).toBe(true)
		expect(row(w, "lib/x").find("[data-test='shuffle-library-installed']").exists()).toBe(false)
		expect(row(w, "lib/x").find("[data-test='shuffle-library-row-error']").text()).toBe("This customer has no Shuffle organization")
		expect(row(w, "lib/x").find("[data-test='shuffle-library-status']").exists()).toBe(false)
		expect(api.shuffleCatalogue.mock.calls.length).toBe(calls)
		w.unmount()
	})

	it("a 409 already_installed takes the organization's app id", async () => {
		auth.admin = true
		api.shuffleLibraryActivate.mockImplementation(async () => {
			throw failure(409, { success: false, message: "Okta is already there", code: "already_installed", app_id: "org-okta" })
		})
		const w = await openLibrary()
		await row(w, "lib/x").find("[data-test='shuffle-library-activate']").trigger("click")
		await row(w, "lib/x").find("[data-test='shuffle-library-confirm-activate']").trigger("click")
		await flushPromises()
		await row(w, "lib/x").find("[data-test='shuffle-library-installed']").trigger("click")
		expect(w.emitted("jump")?.at(-1)).toEqual(["org-okta", "Okta"])
		w.unmount()
	})

	it("each row lists its action labels whole, as text", async () => {
		api.shuffleLibrary.mockImplementation(async () => page([{ ...FIRST[0], labels: ["Isolate host", "<b>Get alerts</b>"] }, FIRST[1]]))
		const w = await openLibrary()
		const labels = row(w, "lib-cs").find("[data-test='shuffle-library-labels']")
		expect(labels.text()).toBe("Action labels: Isolate host, <b>Get alerts</b>")
		expect(labels.find("b").exists()).toBe(false)
		expect(row(w, "lib/x").find("[data-test='shuffle-library-labels']").exists()).toBe(false)
		w.unmount()
	})

	it("each row's buttons name their app", async () => {
		auth.admin = true
		const w = await openLibrary()
		const toggle = row(w, "lib-cs").find("[data-test='shuffle-library-preview-toggle']")
		expect(toggle.attributes("aria-label")).toBe("Show the actions of CrowdStrike Falcon")
		await toggle.trigger("click")
		await flushPromises()
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-preview-toggle']").attributes("aria-label")).toBe("Hide the actions of CrowdStrike Falcon")
		expect(row(w, "lib/x").find("[data-test='shuffle-library-preview-toggle']").attributes("aria-label")).toBe("Show the actions of Okta")
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-deactivate']").attributes("aria-label")).toBe("Remove CrowdStrike Falcon from Shuffle")
		w.unmount()
	})

	it("a pasted text whose emoji straddles the limit is cut before it, never in half", async () => {
		const w = await openLibrary()
		vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] })
		const input = w.find("[data-test='shuffle-library-search']")
		await input.setValue(`${"a".repeat(99)}\u{1F600}more`)
		await flushPromises()
		vi.advanceTimersByTime(400)
		await flushPromises()
		const q = (lastOpts() as { q: string }).q
		expect(q).toBe("a".repeat(99))
		w.unmount()
	})
})

describe("sH9 review: the preview", () => {
	it("shows a loading line while the preview is read, then the actions", async () => {
		let release: (v: ReturnType<typeof preview>) => void = () => {}
		api.shuffleLibraryPreview.mockImplementation(() => new Promise(resolve => (release = resolve)))
		const w = await openLibrary()
		await row(w, "lib-cs").find("[data-test='shuffle-library-preview-toggle']").trigger("click")
		await flushPromises()
		const pv = () => row(w, "lib-cs").find("[data-test='shuffle-library-preview']")
		expect(pv().find("[data-test='shuffle-library-preview-loading']").text()).toBe("Loading actions")
		expect(pv().find("[data-test='shuffle-library-action']").exists()).toBe(false)
		release(preview())
		await flushPromises()
		expect(pv().find("[data-test='shuffle-library-preview-loading']").exists()).toBe(false)
		expect(pv().findAll("[data-test='shuffle-library-action']")).toHaveLength(2)
		w.unmount()
	})

	it("an app not in the customer's Shuffle shows the server's risk note", async () => {
		api.shuffleLibraryPreview.mockImplementation(async () => preview({ library_id: "lib/x", name: "Okta", installed: false }))
		const w = await openLibrary()
		await row(w, "lib/x").find("[data-test='shuffle-library-preview-toggle']").trigger("click")
		await flushPromises()
		expect(row(w, "lib/x").find("[data-test='shuffle-library-risk-note']").text()).toBe(
			"An action's risk is known once the app is in this customer's Shuffle (from its safety hints)"
		)
		w.unmount()
	})

	it("a read started before an activation never overwrites the read made after it", async () => {
		auth.admin = true
		const releases: ((v: ReturnType<typeof preview>) => void)[] = []
		api.shuffleLibraryPreview.mockImplementation(() => new Promise(resolve => releases.push(resolve)))
		api.shuffleLibraryActivate.mockImplementation(async () => ({ data: { success: true, message: "Okta was added", app_id: "org-okta" } }))
		const w = await openLibrary()
		await row(w, "lib/x").find("[data-test='shuffle-library-preview-toggle']").trigger("click")
		await flushPromises()
		await row(w, "lib/x").find("[data-test='shuffle-library-activate']").trigger("click")
		await row(w, "lib/x").find("[data-test='shuffle-library-confirm-activate']").trigger("click")
		await flushPromises()
		expect(releases).toHaveLength(2)
		const after = preview({ library_id: "lib/x", name: "Okta", installed: true, actions: [{ name: "after", label: "After activation", parameters: [] }] })
		const before = preview({ library_id: "lib/x", name: "Okta", installed: false, actions: [{ name: "before", label: "Before activation", parameters: [] }] })
		releases[1](after)
		await flushPromises()
		releases[0](before)
		await flushPromises()
		const labels = row(w, "lib/x").findAll(".rb-shp-label").map(l => l.text())
		expect(labels).toEqual(["After activation"])
		w.unmount()
	})

	it("is kept per customer: another customer reads its own, the first customer's is reused", async () => {
		const catalog = await catalogLoaded()
		const w = mount(ShuffleLibrary, { props: { catalog }, attachTo: document.body })
		await w.find("[data-test='shuffle-library-toggle']").trigger("click")
		await flushPromises()
		const open = async () => {
			await row(w, "lib-cs").find("[data-test='shuffle-library-preview-toggle']").trigger("click")
			await flushPromises()
		}
		await open()
		expect(api.shuffleLibraryPreview.mock.calls.map(c => c[1])).toEqual(["acme"])
		catalog.setShuffleCustomer(() => "globex")
		await flushPromises()
		await open()
		expect(api.shuffleLibraryPreview.mock.calls.map(c => c[1])).toEqual(["acme", "globex"])
		catalog.setShuffleCustomer(() => "acme")
		await flushPromises()
		await open()
		expect(api.shuffleLibraryPreview.mock.calls.map(c => c[1])).toEqual(["acme", "globex"])
		expect(row(w, "lib-cs").findAll("[data-test='shuffle-library-action']")).toHaveLength(2)
		w.unmount()
	})
})

describe("sH9 review: after a removal", () => {
	it("a row loaded with Load more stays, with its status line focused, and no other row is dropped", async () => {
		auth.admin = true
		const TEAMS = { library_id: "lib-teams", name: "Microsoft Teams", installed: true, app_id: "org-teams" }
		api.shuffleLibrary.mockImplementationOnce(async () => page(FIRST, { has_more: true, total: 3, page: 0 }))
		api.shuffleLibrary.mockImplementationOnce(async () => page([TEAMS], { total: 3, page: 1 }))
		api.shuffleLibraryDeactivate.mockImplementation(async () => ({
			data: { success: true, message: "Microsoft Teams removed", app_id: "org-teams", name: "Microsoft Teams", library_id: "lib-teams", playbooks: [] }
		}))
		const w = await openLibrary()
		await w.find("[data-test='shuffle-library-more']").trigger("click")
		await flushPromises()
		expect(rowIds(w)).toEqual(["lib-cs", "lib/x", "lib-teams"])
		// the first page read again: lib-cs now reads as not installed
		api.shuffleLibrary.mockImplementation(async () => page([{ ...FIRST[0], installed: false, app_id: null }, FIRST[1]], { has_more: true, total: 3, page: 0 }))
		await row(w, "lib-teams").find("[data-test='shuffle-library-deactivate']").trigger("click")
		await row(w, "lib-teams").find("[data-test='shuffle-library-confirm-deactivate']").trigger("click")
		await flushPromises()
		expect(lastOpts()).toEqual({ q: "", page: null })
		expect(rowIds(w)).toEqual(["lib-cs", "lib/x", "lib-teams"])
		const status = row(w, "lib-teams").find("[data-test='shuffle-library-status']")
		expect(status.text()).toBe("Microsoft Teams removed")
		expect(document.activeElement).toBe(status.element)
		expect(row(w, "lib-teams").find("[data-test='shuffle-library-not-activated']").exists()).toBe(true)
		// the rows the refresh listed are updated in place
		expect(row(w, "lib-cs").find("[data-test='shuffle-library-not-activated']").exists()).toBe(true)
		// the paging is unchanged: nothing more to load
		expect(w.find("[data-test='shuffle-library-more']").exists()).toBe(false)
		w.unmount()
	})
})

describe("sH9 review: more states", () => {
	it("busy on Load more: Try again asks for that page again, the rows kept", async () => {
		api.shuffleLibrary.mockImplementationOnce(async () => page(FIRST, { has_more: true, total: 3, page: 0 }))
		api.shuffleLibrary.mockImplementationOnce(async () => {
			throw failure(503, { success: false, message: "Shuffle's app library is busy; try again in a few minutes" })
		})
		const w = await openLibrary()
		await w.find("[data-test='shuffle-library-more']").trigger("click")
		await flushPromises()
		expect(w.find("[data-test='shuffle-library-error']").attributes("data-kind")).toBe("busy")
		expect(rowIds(w)).toEqual(["lib-cs", "lib/x"])
		api.shuffleLibrary.mockImplementation(async () => page([{ library_id: "lib-teams", name: "Microsoft Teams", installed: false }], { total: 3, page: 1 }))
		await w.find("[data-test='shuffle-library-retry']").trigger("click")
		await flushPromises()
		expect(lastOpts()).toEqual({ q: "", page: 1 })
		expect(rowIds(w)).toEqual(["lib-cs", "lib/x", "lib-teams"])
		w.unmount()
	})

	it("a 400 (a refused search or filter) is a failure with Try again", async () => {
		api.shuffleLibrary.mockImplementationOnce(async () => {
			throw failure(400, { success: false, message: "Search text is not allowed" })
		})
		const w = await openLibrary()
		const err = w.find("[data-test='shuffle-library-error']")
		expect(err.attributes("data-kind")).toBe("failed")
		expect(err.text()).toContain("Couldn't read the Shuffle library: Search text is not allowed")
		expect(err.find("[data-test='shuffle-library-retry']").exists()).toBe(true)
		w.unmount()
	})

	it("the opened category menu shows each facet's count as text", async () => {
		// jsdom has no scrollTo; naive-ui's menu scrolls to its pending option when it opens
		Object.defineProperty(Element.prototype, "scrollTo", { value: () => {}, configurable: true, writable: true })
		const w = await openLibrary()
		await w.find("[data-test='shuffle-library-category'] .n-base-selection").trigger("click")
		await flushPromises()
		const text = document.body.textContent ?? ""
		expect(text).toContain("SIEM (49)")
		expect(text).toContain("EDR (12)")
		w.unmount()
		Reflect.deleteProperty(Element.prototype, "scrollTo")
	})
})
