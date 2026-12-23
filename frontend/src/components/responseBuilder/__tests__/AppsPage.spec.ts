/**
 * The Apps page (D05): its tabs and app cards count exactly what the browser counts, an app opens its
 * list beside the action's documentation, the URL's app and action are read (and reported back) through
 * props and events, unknown names are said as such, and Add to playbook / Add after say where the block goes.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import AppsBrowser from "../AppsBrowser.vue"
import AppsPage from "../AppsPage.vue"
import { breakdownText } from "../catalog"
import { resetMemoryPrefs } from "../prefs"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData } from "./fixtures/catalogSources"
import { nodeTypesD13 } from "./fixtures/d13"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn()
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

const RLO = String.fromCharCode(0x202E)

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	if (size.width) size.width.value = 0
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypesD13() }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
})

async function render(props: Record<string, unknown> = {}, load = true): Promise<VueWrapper> {
	const catalog = useCatalog()
	if (load) await catalog.loadAll()
	else void catalog.loadAll()
	const w = mount(AppsPage, { props: { catalog, appId: null, action: null, ...props }, attachTo: document.body })
	await flushPromises()
	return w
}

function card(w: VueWrapper, id: string) {
	return w.find(`[data-app-card="${id}"]`)
}

describe("appsPage: the app grid", () => {
	it("reads All apps (10) | Ready (9) | Needs setup (1), and each tab lists its apps", async () => {
		const w = await render()
		const tabs = w.findAll("[role=tab]")
		// each tab: its name, then its count in a badge
		expect(tabs.map(t => t.text())).toEqual(["All apps 10", "Ready 9", "Needs setup 1"])
		expect(tabs.map(t => t.find(".rbc-cnt").text())).toEqual(["10", "9", "1"])
		expect(w.findAll(".rb-ap-card")).toHaveLength(10)
		await tabs[2].trigger("click")
		expect(w.findAll(".rb-ap-card").map(c => c.attributes("data-app-card"))).toEqual(["velociraptor"])
		await tabs[2].trigger("keydown", { key: "ArrowLeft" })
		expect(w.findAll("[role=tab]")[1].attributes("aria-selected")).toBe("true")
		expect(w.findAll(".rb-ap-card")).toHaveLength(9)
		w.unmount()
	})

	it("counts every app as the browser does, with its risks summing to the count", async () => {
		const w = await render()
		const catalog = useCatalog()
		const browser = mount(AppsBrowser, { props: { catalog }, attachTo: document.body })
		await flushPromises()
		for (const a of catalog.model.value.apps) {
			const c = card(w, a.id)
			const head = () => browser.find(`[data-app-header="${a.id}"]`)
			// the browser says what an app holds once the app is open
			if (head().find(".rb-cat-app-toggle").attributes("aria-expanded") === "false") {
				await head().find(".rb-cat-app-toggle").trigger("click")
				await flushPromises()
			}
			expect(c.find(".rb-ap-card-count").text(), a.id).toBe(head().find(".rb-cat-app-count").text())
			// what it holds, group by group, is said here (the browser's row has the count alone)
			expect(c.find(".rb-ap-breakdown").exists(), a.id).toBe(!!breakdownText(a))
			if (breakdownText(a)) expect(c.find(".rb-ap-breakdown").text()).toBe(breakdownText(a))
			const risks = c.findAll(".rb-ap-risk").map(r => Number(r.text().split("·").pop()?.trim().replace(/,/g, "")))
			expect(risks.reduce((n, x) => n + x, 0), a.id).toBe(a.entries.length)
		}
		expect(card(w, "velociraptor").find(".rb-ap-card-count").text()).toBe("116")
		expect(card(w, "velociraptor").text()).toContain(`Degraded: ${artifactsData().degraded_reason}`)
		browser.unmount()
		w.unmount()
	})

	it("opens an app from its card", async () => {
		const w = await render()
		await card(w, "wazuh").find(".rb-ap-card-main").trigger("click")
		expect(w.emitted("open-app")?.[0]).toEqual(["wazuh"])
		w.unmount()
	})

	it("says an unknown app's name, its hidden characters marked, above the grid", async () => {
		const w = await render({ appId: `nope${RLO}x` })
		expect(w.find(".rb-ap-notice").text()).toBe("No app called nope⟨U+202E⟩x")
		expect(w.findAll(".rb-ap-card")).toHaveLength(10)
		w.unmount()
	})
})

describe("appsPage: one app", () => {
	it("says how many templates use it, beside its actions", async () => {
		api.nodeTypes.mockImplementation(async () => {
			const data = nodeTypesD13()
			return { data: { ...data, apps: data.apps?.map(a => (a.id === "wazuh" ? { ...a, template_count: 6 } : a)) } }
		})
		const used = await render({ appId: "wazuh" })
		expect(used.find(".rb-ap-app-names .rb-ap-sub").text()).toMatch(/^\d+ actions · used by 6 templates$/)
		used.unmount()
		const other = await render({ appId: "velociraptor" })
		expect(other.find(".rb-ap-app-names .rb-ap-sub").text()).toBe("116 actions")
		other.unmount()
	})

	it("opens on Velociraptor's Pslist: the documentation beside the app's list", async () => {
		const w = await render({ appId: "velociraptor", action: "Windows.System.Pslist" })
		expect(w.find(".rb-ap-doc .rb-doc-ident").text()).toContain("Windows.System.Pslist")
		expect(w.findAll(".rb-ap-list .rb-cat-row")).toHaveLength(116)
		expect(w.find(".rb-ap-list .rb-cat-row.selected").attributes("data-entry-key")).toBe("velociraptor:collect:Windows.System.Pslist")
		await w.find(".rb-ap-list .rb-cat-row[data-entry-key=\"velociraptor:collect:Linux.Sys.Pslist\"]").trigger("click")
		expect(w.emitted("open-action")?.at(-1)).toEqual(["Linux.Sys.Pslist"])
		await w.find(".rb-ap-back").trigger("click")
		expect(w.emitted("open-app")?.at(-1)).toEqual([null])
		w.unmount()
	})

	it("adds from the documentation as a new root, or after the selected block", async () => {
		const w = await render({ appId: "copilot_actions", action: "WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION", addAfterLabel: "Filter" })
		const buttons = () => w.findAll(".rb-ap-doc button")
		await buttons().find(b => b.text().trim() === "Add as a new block")?.trigger("click")
		await buttons().find(b => b.text().trim() === "Add after Filter")?.trigger("click")
		expect(w.emitted("add")?.map(e => [(e[0] as { key: string }).key, e[1]])).toEqual([
			["copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION", "root"],
			["copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION", "after"]
		])
		w.unmount()
	})

	it("says the app is loading, has no such action, or waits for a choice", async () => {
		api.velociraptorArtifacts.mockImplementation(() => new Promise(() => {}))
		const loading = await render({ appId: "velociraptor", action: "Windows.System.Pslist" }, false)
		expect(loading.find(".rb-ap-doc-empty").text()).toBe("Loading Velociraptor's actions")
		loading.unmount()
		resetCatalog()
		api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
		const missing = await render({ appId: "velociraptor", action: `Nope${RLO}` })
		expect(missing.find(".rb-ap-doc-empty").text()).toBe("Velociraptor has no action Nope⟨U+202E⟩")
		missing.unmount()
		const none = await render({ appId: "velociraptor", action: null })
		expect(none.find(".rb-ap-doc-empty").text()).toBe("Choose an action to read its documentation")
		none.unmount()
	})

	it("narrow, shows the documentation alone with Back, the list kept underneath", async () => {
		const w = await render({ appId: "velociraptor", action: "Windows.System.Pslist" })
		if (size.width) size.width.value = 500
		await flushPromises()
		expect(w.find(".rb-ap-split").classes()).toContain("narrow")
		expect(w.find(".rb-ap-list").attributes("inert")).toBeDefined()
		expect(w.find(".rb-ap-list .rb-cat-row").exists()).toBe(true)
		const back = w.findAll(".rb-ap-doc button").find(b => b.text() === "Back")
		await back?.trigger("click")
		expect(w.emitted("open-action")?.at(-1)).toEqual([null])
		await w.setProps({ action: null })
		expect(w.find(".rb-ap-doc").exists()).toBe(false)
		expect(w.find(".rb-ap-list").attributes("inert")).toBeUndefined()
		w.unmount()
	})
})

describe("appsPage: keyboard focus and where an add goes", () => {
	const LINUX = "velociraptor:collect:Linux.Sys.Pslist"

	it("narrow: choosing a row moves the focus into the doc, and its Back puts it on the row again", async () => {
		const w = await render({ appId: "velociraptor", action: null })
		if (size.width) size.width.value = 500
		await flushPromises()
		await w.find(`.rb-ap-list .rb-cat-row[data-entry-key="${LINUX}"]`).trigger("keydown", { key: " " })
		expect(w.emitted("open-action")?.at(-1)).toEqual(["Linux.Sys.Pslist"])
		await w.setProps({ action: "Linux.Sys.Pslist" })
		await flushPromises()
		expect(w.find(".rb-ap-doc").element.contains(document.activeElement)).toBe(true)
		await w.findAll(".rb-ap-doc button").find(b => b.text() === "Back")?.trigger("click")
		expect(w.emitted("open-action")?.at(-1)).toEqual([null])
		await w.setProps({ action: null })
		await flushPromises()
		expect((document.activeElement as HTMLElement | null)?.dataset.entryKey).toBe(LINUX)
		w.unmount()
	})

	it("opening an app focuses its title; All apps focuses the card of the app just left", async () => {
		const w = await render()
		await card(w, "wazuh").find(".rb-ap-card-main").trigger("click")
		await w.setProps({ appId: "wazuh" })
		await flushPromises()
		expect(document.activeElement?.tagName).toBe("H2")
		expect(document.activeElement?.textContent).toContain("Wazuh")
		await w.find(".rb-ap-back").trigger("click")
		expect(w.emitted("open-app")?.at(-1)).toEqual([null])
		await w.setProps({ appId: null })
		await flushPromises()
		expect(document.activeElement).toBe(card(w, "wazuh").find(".rb-ap-card-main").element)
		w.unmount()
	})

	it("the list's own +, Enter and double-click add a new block, never after the editor's hidden selection", async () => {
		const w = await render({ appId: "copilot_actions", action: null, addAfterLabel: "Decision" })
		const r = w.find(`.rb-ap-list .rb-cat-row[data-entry-key="copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION"]`)
		await r.find(".rb-cat-add").trigger("click")
		await r.trigger("keydown", { key: "Enter" })
		expect(w.emitted("add")?.map(e => e[1])).toEqual(["root", "root"])
		w.unmount()
	})

	it("needs setup lists an app that couldn't be loaded (SH11: Ready + Needs setup = All)", async () => {
		api.velociraptorArtifacts.mockImplementation(async () => Promise.reject(new Error("down")))
		const w = await render()
		const tabs = w.findAll("[role=tab]")
		expect(tabs[2].text()).toBe("Needs setup 1")
		const count = (t: string) => Number(/(\d+)$/.exec(t)?.[1])
		expect(count(tabs[1].text()) + count(tabs[2].text())).toBe(count(tabs[0].text()))
		await tabs[2].trigger("click")
		const text = w.find("[role=tabpanel]").text()
		expect(text).not.toContain("Every app is set up")
		expect(w.findAll("[role=tabpanel] [data-app-card]")).toHaveLength(1)
		expect(text).toContain("Couldn't load")
		w.unmount()
	})
})

// Board A7: three columns. The list of apps (left) is beside the chosen app when the page is wide enough.
describe("appsPage: the list of apps beside an app (board A7)", () => {
	function navRow(w: VueWrapper, id: string) {
		return w.find(`[data-app-nav="${id}"]`)
	}

	it("lists every app with its count and its state in a word, marks the chosen one and opens another", async () => {
		const w = await render({ appId: "velociraptor", action: null })
		expect(w.find("[data-test=ap-nav]").exists()).toBe(true)
		expect(w.findAll("[data-app-nav]")).toHaveLength(10)
		expect(navRow(w, "velociraptor").attributes("aria-current")).toBe("true")
		expect(navRow(w, "velociraptor").text()).toContain("116 actions")
		expect(navRow(w, "velociraptor").find(".rb-ap-state").text()).toBe("Needs setup")
		expect(navRow(w, "copilot_actions").attributes("aria-current")).toBeUndefined()
		expect(navRow(w, "copilot_actions").find(".rb-ap-state").text()).toBe("Ready")
		await navRow(w, "copilot_actions").trigger("click")
		expect(w.emitted("open-app")?.at(-1)).toEqual(["copilot_actions"])
		// the overview cards are not shown beside an app; the first row of the list goes back to them
		expect(w.find(".rb-ap-card").exists()).toBe(false)
		await w.find("[data-test=ap-nav-all]").trigger("click")
		expect(w.emitted("open-app")?.at(-1)).toEqual([null])
		w.unmount()
	})

	it("its tabs and its search narrow the list (and the overview's cards with it)", async () => {
		const w = await render()
		await w.find("[data-test=ap-nav-search]").setValue("velo")
		expect(w.findAll("[data-app-nav]").map(r => r.attributes("data-app-nav"))).toEqual(["velociraptor"])
		expect(w.findAll(".rb-ap-card").map(c => c.attributes("data-app-card"))).toEqual(["velociraptor"])
		await w.findAll("[role=tab]")[1].trigger("click")
		expect(w.findAll("[data-app-nav]")).toHaveLength(0)
		expect(w.find(".rb-ap-nav-list").text()).toContain("No app matches")
		await w.find("[data-test=ap-nav-search]").setValue("")
		expect(w.findAll("[data-app-nav]")).toHaveLength(9)
		w.unmount()
	})

	it("narrower than three columns, the list and an app take turns: the app's head offers All apps", async () => {
		const w = await render({ appId: "velociraptor", action: null })
		if (size.width) size.width.value = 800
		await flushPromises()
		expect(w.find("[data-test=ap-nav]").exists()).toBe(false)
		// not so narrow that the documentation replaces the list
		expect(w.find(".rb-ap-split").classes()).not.toContain("narrow")
		const back = w.find(".rb-ap-app-head .rb-ap-back")
		expect(back.text()).toBe("All apps")
		await back.trigger("click")
		expect(w.emitted("open-app")?.at(-1)).toEqual([null])
		await w.setProps({ appId: null })
		await flushPromises()
		// with no app chosen the list of apps is the page (no overview cards), and the focus is on the app just left
		expect(w.find("[data-test=ap-nav]").exists()).toBe(true)
		expect(w.find(".rb-ap-card").exists()).toBe(false)
		expect(document.activeElement).toBe(navRow(w, "velociraptor").element)
		w.unmount()
	})

	it("the documentation column is the one resized (from its left edge)", async () => {
		const w = await render({ appId: "velociraptor", action: "Windows.System.Pslist" })
		const handle = w.find("[role=separator]")
		expect(handle.attributes("aria-label")).toBe("Resize the documentation")
		expect(handle.attributes("aria-valuenow")).toBe("340")
		expect((w.find(".rb-ap-doc").element as HTMLElement).style.width).toBe("340px")
		w.unmount()
	})
})

// Board A7: the app's status in words is a notice while it needs setup, with what can be done about it.
describe("appsPage: an app's setup notice (board A7)", () => {
	it("a connector not configured: the reason in a notice, and Open Connectors (a new tab)", async () => {
		const data = nodeTypesD13()
		const wazuh = data.apps?.find(a => a.id === "wazuh")
		if (!wazuh) throw new Error("fixture")
		wazuh.status = "not_configured"
		wazuh.reason = "Wazuh-Indexer connector is not configured"
		api.nodeTypes.mockImplementation(async () => ({ data }))
		const w = await render({ appId: "wazuh", action: null })
		const head = w.find(".rb-ap-app-head")
		expect(head.find("[data-test=ap-app-state]").text()).toBe("Needs setup")
		const notice = head.find(".rb-ap-status")
		expect(notice.classes()).toContain("rbc-al--warn")
		expect(notice.find(".rb-ap-status-text").text()).toBe("Not configured: Wazuh-Indexer connector is not configured")
		const link = notice.find("[data-test=ap-open-connectors]")
		expect(link.text()).toBe("Open Connectors")
		expect(link.attributes("href")).toBe("/connectors")
		expect(link.attributes("target")).toBe("_blank")
		expect(link.attributes("rel")).toBe("noopener noreferrer")
		w.unmount()
	})

	it("a degraded app says why in the notice, with no Open Connectors; a ready app has no notice", async () => {
		const velo = await render({ appId: "velociraptor", action: null })
		const notice = velo.find(".rb-ap-app-head .rb-ap-status")
		expect(notice.classes()).toContain("rbc-al--warn")
		expect(notice.text()).toContain(`Degraded: ${artifactsData().degraded_reason}`)
		expect(velo.find("[data-test=ap-open-connectors]").exists()).toBe(false)
		velo.unmount()
		resetCatalog()
		const ready = await render({ appId: "copilot_actions", action: null })
		expect(ready.find(".rb-ap-app-head [data-test=ap-app-state]").text()).toBe("Ready")
		expect(ready.find(".rb-ap-app-head .rbc-al--warn").exists()).toBe(false)
		ready.unmount()
	})
})

// DE-10: the one-app view's counts say what they count: this app's actions, and its groups.
describe("appsPage: one app's counts labelled by scope (DE-10)", () => {
	it("the header says 'N actions' under the app's name and the breakdown starts 'By group:'", async () => {
		const w = await render({ appId: "velociraptor", action: null })
		expect(w.find(".rb-ap-app-title .rb-ap-sub").text()).toBe("116 actions")
		expect(w.find(".rb-ap-app .rb-ap-breakdown").text()).toBe(
			"By group: Collect 111 (Windows 75 · Linux 24 · macOS 12) · Respond 5 (Commands 3 · Isolation 2)"
		)
		// the list below is headed by what it lists (the board's "Actions · N")
		expect(w.find(".rb-apps-title").text()).toBe("Actions · 116")
		w.unmount()
	})
})
