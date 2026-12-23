/**
 * The Apps & Actions browser (D04): the apps with their counts and status, every CoPilot Action's full
 * name and identifier, "+" adding exactly once, an unavailable action's reason written inline, the drag
 * payload, stars kept across a remount, and the "Adding after" chip.
 */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import AppsBrowser from "../AppsBrowser.vue"
import { ENTRY_MIME } from "../catalog"
import { FAVOURITES_FULL_TEXT, resetMemoryPrefs } from "../prefs"
import { resetCatalog, useCatalog } from "../useCatalog"
import { actionsData, artifactsData, libraryData, nodeTypesData } from "./fixtures/catalogSources"

const api = vi.hoisted(() => ({
	nodeTypes: vi.fn(),
	velociraptorArtifacts: vi.fn(),
	copilotActions: vi.fn(),
	library: vi.fn()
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
afterAll(() => vi.unstubAllGlobals())

let nodeTypes = nodeTypesData()

beforeEach(() => {
	resetCatalog()
	resetMemoryPrefs()
	localStorage.clear()
	nodeTypes = nodeTypesData()
	api.nodeTypes.mockImplementation(async () => ({ data: nodeTypes }))
	api.velociraptorArtifacts.mockImplementation(async () => ({ data: artifactsData() }))
	api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
	api.library.mockImplementation(async () => ({ data: libraryData() }))
})

async function render(props: Record<string, unknown> = {}): Promise<VueWrapper> {
	const catalog = useCatalog()
	await catalog.loadAll()
	const w = mount(AppsBrowser, { props: { catalog, ...props }, attachTo: document.body })
	await flushPromises()
	return w
}

function header(w: VueWrapper, appId: string) {
	return w.find(`[data-app-header="${appId}"]`)
}

/** Opens an app and, when its list is cut short ("Show all N actions"), asks for all of it. */
async function openApp(w: VueWrapper, appId: string) {
	await header(w, appId).find(".rb-cat-app-toggle").trigger("click")
	await flushPromises()
	const more = w.find(`[data-row-key="more:${appId}"] [data-test=cat-show-all]`)
	if (more.exists()) {
		await more.trigger("click")
		await flushPromises()
	}
}

/** Favourites and Recently used are folded until opened: opens one (`fav`, `recent`). */
async function openPin(w: VueWrapper, id: "fav" | "recent") {
	await w.find(`[data-row-key="pin:${id}"] .rb-cat-pin-toggle`).trigger("click")
	await flushPromises()
}

function tile(w: VueWrapper, name: string) {
	return w.findAll(".rb-tile").find(t => t.find(".rb-tile-name").text() === name)
}

function row(w: VueWrapper, key: string) {
	return w.find(`.rb-cat-row[data-entry-key="${key}"]`)
}

const IP_BLOCK = "copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION"

/** A click as the browser sends it: `detail` is 1 for a single click, 2 for a double-click's second, 0 from a key. */
async function click(target: { element: Element } | undefined, detail: number) {
	if (!target) throw new Error("nothing to click")
	target.element.dispatchEvent(new MouseEvent("click", { detail, bubbles: true, cancelable: true }))
	await flushPromises()
}

describe("appsBrowser", () => {
	it("lists every app with its count, and Velociraptor's degraded reason", async () => {
		const w = await render()
		// the search says what it searches (the pane has no title of its own: BuildPane's header is "Add block")
		expect(w.find("input").attributes("placeholder")).toBe("Search 205 actions in 10 apps")
		// a folded app is one row: its name, its count and its state in a word (the status in full is the tag's title)
		expect(header(w, "copilot_actions").text()).toContain("CoPilot Actions")
		expect(header(w, "copilot_actions").find(".rb-cat-app-count").text()).toBe("44")
		expect(header(w, "copilot_actions").find("[data-test=cat-app-state]").text()).toBe("Ready")
		expect(header(w, "velociraptor").find(".rb-cat-app-count").text()).toBe("116")
		const state = header(w, "velociraptor").find("[data-test=cat-app-state]")
		expect(state.text()).toBe("Needs setup")
		expect(state.attributes("title")).toBe(`Degraded: ${artifactsData().degraded_reason}`)
		expect(header(w, "velociraptor").text()).not.toContain("Degraded")
		// opened, the row says the status in full (what the app holds, group by group, is on its Apps page)
		await header(w, "velociraptor").find(".rb-cat-app-toggle").trigger("click")
		await flushPromises()
		const velo = header(w, "velociraptor").text()
		expect(velo).toContain(`Degraded: ${artifactsData().degraded_reason}`)
		w.unmount()
	})

	it("shows every CoPilot Action's full name and real identifier once opened", async () => {
		const w = await render()
		await openApp(w, "copilot_actions")
		const rows = w.findAll(".rb-cat-row").filter(r => (r.attributes("data-entry-key") || "").startsWith("copilot-actions:"))
		expect(rows).toHaveLength(44)
		for (const a of actionsData().actions) {
			const r = row(w, `copilot-actions:${a.name}`)
			expect(r.find(".rb-cat-name").text()).toBe(a.display_name)
			expect(r.find(".rb-cat-ident").text()).toBe(a.name)
		}
		expect(w.text()).not.toMatch(/…|\.\.\.\B/)
		w.unmount()
	})

	it("adds once per click on +, and once for a real double-click of +", async () => {
		const w = await render()
		await openApp(w, "copilot_actions")
		const r = row(w, IP_BLOCK)
		await click(r.find(".rb-cat-add"), 1)
		expect(w.emitted("add")).toHaveLength(1)
		expect((w.emitted("add")?.[0]?.[0] as { key: string }).key).toBe(IP_BLOCK)
		// a real double-click: click (detail 1), click (detail 2), dblclick
		await click(r.find(".rb-cat-add"), 1)
		await click(r.find(".rb-cat-add"), 2)
		await r.find(".rb-cat-add").trigger("dblclick")
		expect(w.emitted("add")).toHaveLength(2)
		// keyboard activation of the button has detail 0 and still adds
		await click(r.find(".rb-cat-add"), 0)
		expect(w.emitted("add")).toHaveLength(3)
		w.unmount()
	})

	it("adds on Enter or a double-click of the row, selects on a click", async () => {
		const w = await render()
		await openApp(w, "copilot_actions")
		const r = row(w, IP_BLOCK)
		await r.find(".rb-cat-add").trigger("click")
		expect(w.emitted("add")).toHaveLength(1)
		await r.find(".rb-cat-add").trigger("dblclick")
		expect(w.emitted("add")).toHaveLength(1)
		await r.trigger("keydown", { key: "Enter" })
		expect(w.emitted("add")).toHaveLength(2)
		await r.trigger("dblclick")
		expect(w.emitted("add")).toHaveLength(3)
		await r.trigger("click")
		expect(w.emitted("select")).toHaveLength(1)
		expect(w.emitted("add")).toHaveLength(3)
		w.unmount()
	})

	it("keeps an unavailable action listed, with + disabled and the reason written", async () => {
		const vt = nodeTypes.node_types.find(t => t.type === "virustotal_ioc")
		if (!vt) throw new Error("fixture")
		vt.available = false
		vt.unavailable_reason = "VirusTotal connector is not configured"
		const w = await render()
		const r = row(w, "node:virustotal_ioc")
		expect(r.exists()).toBe(true)
		expect(r.find(".rb-cat-add").attributes("disabled")).toBeDefined()
		expect(r.find(".rb-cat-unavailable").text()).toBe("Not available: VirusTotal connector is not configured")
		expect(r.attributes("draggable")).toBe("false")
		await r.trigger("keydown", { key: "Enter" })
		expect(w.emitted("add")).toBeUndefined()
		w.unmount()
	})

	it("drags only the entry key, as the builder's own type", async () => {
		const w = await render()
		const setData = vi.fn()
		const dataTransfer = { setData, effectAllowed: "", types: [] as string[] }
		const r = row(w, "node:epss_cve")
		expect(r.attributes("draggable")).toBe("true")
		await r.trigger("dragstart", { dataTransfer })
		expect(setData).toHaveBeenCalledTimes(1)
		expect(setData).toHaveBeenCalledWith(ENTRY_MIME, "node:epss_cve")
		expect(dataTransfer.effectAllowed).toBe("copy")
		w.unmount()
	})

	it("toggles a star once on a double-click, and a tile adds once", async () => {
		const w = await render()
		const star = () => row(w, "node:epss_cve").find(".rb-cat-star")
		await click(star(), 1)
		await click(star(), 2)
		await star().trigger("dblclick")
		expect(star().attributes("aria-pressed")).toBe("true")
		const filter = tile(w, "Filter")
		if (!filter) throw new Error("no Filter tile")
		await click(filter, 1)
		await click(filter, 2)
		await filter.trigger("dblclick")
		expect(w.emitted("add")).toHaveLength(1)
		expect((w.emitted("add")?.[0]?.[0] as { key: string }).key).toBe("node:filter")
		w.unmount()
	})

	it("names a row by its name and identifier, describes it by its badges and why it is unavailable", async () => {
		const vt = nodeTypes.node_types.find(t => t.type === "virustotal_ioc")
		if (!vt) throw new Error("fixture")
		vt.available = false
		vt.unavailable_reason = "VirusTotal connector is not configured"
		const w = await render()
		await openApp(w, "copilot_actions")
		const r = row(w, IP_BLOCK)
		expect(r.attributes("aria-label")).toBeUndefined()
		expect(r.attributes("role")).toBe("group")
		const ids = (el: typeof r, attr: string) => (el.attributes(attr) || "").split(" ").filter(Boolean)
		const text = (id: string) => w.find(`[id="${id}"]`).text()
		expect(ids(r, "aria-labelledby").map(text)).toEqual(["Firewall IP block", "WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION"])
		expect(ids(r, "aria-describedby").map(text).join(" ")).toContain("Needs approval · admin or responder")
		const v = row(w, "node:virustotal_ioc")
		expect(ids(v, "aria-describedby").map(text).join(" ")).toContain("Not available: VirusTotal connector is not configured")
		// ids are unique on the page
		const all = w.findAll("[id]").map(e => e.attributes("id"))
		expect(new Set(all).size).toBe(all.length)
		w.unmount()
	})

	it("marks hidden characters in the star and + labels as in the visible text", async () => {
		const lib = libraryData()
		const saved = lib.playbooks[0]
		saved.name = `Contain ${String.fromCharCode(0x202E)}host`
		api.library.mockImplementation(async () => ({ data: lib }))
		const w = await render()
		await openApp(w, "playbooks")
		const r = row(w, `playbooks:${saved.id}`)
		const star = r.find(".rb-cat-star").attributes("aria-label") || ""
		const add = r.find(".rb-cat-add").attributes("aria-label") || ""
		expect(star).toBe("Star Contain ⟨U+202E⟩host")
		expect(add).toBe("Add Contain ⟨U+202E⟩host to the playbook")
		expect(add).not.toContain(String.fromCharCode(0x202E))
		w.unmount()
	})

	it("puts each app's rows in its own group, every row a list item of the one list", async () => {
		const w = await render()
		const list = w.find(".rb-apps-plain")
		expect(list.attributes("role")).toBe("list")
		const items = list.findAll(".rb-apps-item")
		expect(items.length).toBeGreaterThan(0)
		expect(items.every(i => i.attributes("role") === "listitem")).toBe(true)
		expect(list.findAll("[role=listitem] [role=listitem]")).toHaveLength(0)
		for (const g of list.findAll(".rb-apps-group")) {
			expect(g.attributes("role")).toBe("none")
			const rows = g.findAll(".rb-apps-item")
			if (rows[0].attributes("data-row-kind") !== "app") continue
			expect(new Set(rows.map(r => r.attributes("data-row-app"))).size).toBe(1)
			expect(rows.filter(r => r.classes("sticky"))).toHaveLength(1)
		}
		expect(list.find("[data-group-key=\"g:app:wazuh\"]").findAll(".rb-cat-row")).toHaveLength(3)
		w.unmount()
	})

	it("hides a loading app's count instead of saying 0, and keeps it closed", async () => {
		api.copilotActions.mockImplementation(() => new Promise(() => {}))
		const catalog = useCatalog()
		void catalog.loadAll()
		await flushPromises()
		const w = mount(AppsBrowser, { props: { catalog }, attachTo: document.body })
		await flushPromises()
		const h = header(w, "copilot_actions")
		expect(h.find(".rb-cat-app-count").exists()).toBe(false)
		expect(h.text()).toContain("Loading")
		expect(h.find(".rb-cat-app-toggle").attributes("aria-expanded")).toBe("false")
		expect(h.find(".rb-cat-app-toggle").attributes("aria-label")).toBe("CoPilot Actions: Loading, expand")
		w.unmount()
	})

	it("by action, says which apps are loading, failed (with Retry) or degraded", async () => {
		api.copilotActions.mockImplementation(async () => {
			throw Object.assign(new Error("x"), { response: { data: { success: false, message: "boom" } } })
		})
		const w = await render()
		await w.findAll(".rb-seg button").find(b => b.text() === "By action")?.trigger("click")
		// a search keeps it a plain list (jsdom lays out no virtual rows); the status rows stay on top
		await w.find("input").setValue("firewall")
		await new Promise(r => setTimeout(r, 200))
		await flushPromises()
		expect(w.find(".rb-apps-vlist").exists()).toBe(false)
		expect(w.find("[data-row-key]").attributes("data-row-kind")).toBe("status")
		const status = w.findAll(".rb-cat-status").map(s => s.text())
		expect(status.some(t => t.includes("CoPilot Actions: Couldn't load: boom") && t.includes("Retry"))).toBe(true)
		expect(status.some(t => t.startsWith(`Velociraptor: Degraded: ${artifactsData().degraded_reason}`))).toBe(true)
		api.copilotActions.mockImplementation(async () => ({ data: actionsData() }))
		const retry = w.findAll(".rb-cat-status").find(s => s.text().includes("CoPilot Actions"))?.find(".rb-cat-retry")
		await retry?.trigger("click")
		await flushPromises()
		expect(w.findAll(".rb-cat-status").some(s => s.text().includes("CoPilot Actions"))).toBe(false)
		expect(row(w, IP_BLOCK).exists()).toBe(true)
		w.unmount()
	})

	it("the Playbook tile clears a search that hides the playbooks and opens them", async () => {
		const w = await render()
		await w.find("input").setValue("firewall")
		await new Promise(r => setTimeout(r, 200))
		await flushPromises()
		expect(header(w, "playbooks").exists()).toBe(false)
		const playbooks = tile(w, "Playbook")
		// jsdom has no scrollIntoView: record which row it is asked of
		const scrolledTo: string[] = []
		const proto = Element.prototype as unknown as { scrollIntoView?: unknown }
		proto.scrollIntoView = function (this: HTMLElement) {
			scrolledTo.push(this.dataset.rowKey || "")
		}
		try {
			await click(playbooks, 1)
			await flushPromises()
		} finally {
			delete proto.scrollIntoView
		}
		expect(scrolledTo).toEqual(["app:playbooks"])
		expect((w.find("input").element as HTMLInputElement).value).toBe("")
		expect(w.text()).not.toContain("Showing")
		expect(header(w, "playbooks").find(".rb-cat-app-toggle").attributes("aria-expanded")).toBe("true")
		w.unmount()
	})

	it("keeps a star across a remount", async () => {
		const w = await render()
		const r = row(w, "node:epss_cve")
		await r.find(".rb-cat-star").trigger("click")
		expect(r.find(".rb-cat-star").attributes("aria-pressed")).toBe("true")
		expect(JSON.parse(localStorage.getItem("rb.catalog.favs.ana") || "[]")).toEqual(["node:epss_cve"])
		w.unmount()
		resetCatalog()
		const again = await render()
		expect(again.find(".rb-cat-pin .rb-cat-pin-name").text()).toBe("Favourites")
		expect(again.find(".rb-cat-pin .rbc-cnt").text()).toBe("1")
		// folded until opened; once opened it stays open across a remount (kept with the list's view)
		expect(again.find(".rb-cat-pin-toggle").attributes("aria-expanded")).toBe("false")
		expect(again.find("[data-row-key=\"fav:node:epss_cve\"]").exists()).toBe(false)
		await openPin(again, "fav")
		expect(again.find(".rb-cat-pin-toggle").attributes("aria-expanded")).toBe("true")
		expect(again.find("[data-row-key=\"fav:node:epss_cve\"] .rb-cat-star").attributes("aria-pressed")).toBe("true")
		again.unmount()
		resetCatalog()
		const third = await render()
		expect(third.find(".rb-cat-pin-toggle").attributes("aria-expanded")).toBe("true")
		expect(third.find("[data-row-key=\"fav:node:epss_cve\"]").exists()).toBe(true)
		third.unmount()
	})

	it("says which block a new one is added after, and lets it go", async () => {
		const w = await render({ addAfterLabel: "VirusTotal reputation" })
		const chip = w.find(".rb-add-after")
		expect(chip.text()).toContain("Adding after VirusTotal reputation")
		await chip.find("button").trigger("click")
		expect(w.emitted("clear-add-after")).toHaveLength(1)
		w.unmount()
	})

	it("searches by name and opens the apps with hits", async () => {
		const w = await render()
		await w.find("input").setValue("firewall")
		await new Promise(r => setTimeout(r, 200))
		await flushPromises()
		expect(w.text()).toContain("Showing")
		const keys = w.findAll(".rb-cat-row").map(r => r.attributes("data-entry-key"))
		expect(keys.slice(0, 4).sort()).toEqual([ // rb-allow-slice: test
			"copilot-actions:WINDOWS-FIREWALL-APP-BLOCK-COPILOT-ACTION",
			"copilot-actions:WINDOWS-FIREWALL-APP-UNBLOCK-COPILOT-ACTION",
			"copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION",
			"copilot-actions:WINDOWS-FIREWALL-IP-UNBLOCK-COPILOT-ACTION"
		])
		expect(header(w, "copilot_actions").text()).toMatch(/\d+ \/ 44/)
		expect(w.findAll("mark.rb-mark").length).toBeGreaterThan(0)
		w.unmount()
	})
})

// --- D05: the documentation inside the pane, and the Apps page's one-app list -----------------------
const naiveMsg = vi.hoisted(() => ({ warning: vi.fn() }))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	useMessage: () => naiveMsg
}))

async function searchFor(w: VueWrapper, q: string) {
	await w.find("input").setValue(q)
	vi.advanceTimersByTime(200)
	await flushPromises()
}

describe("appsBrowser: the documentation in the pane (D05)", () => {
	beforeEach(() => {
		vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] })
		naiveMsg.warning.mockClear()
	})
	afterEach(() => vi.useRealTimers())

	it("selects at once on a click, and opens the documentation 250 ms later over the list", async () => {
		const w = await render()
		await openApp(w, "copilot_actions")
		await click(row(w, IP_BLOCK), 1)
		expect(w.emitted("select")).toHaveLength(1)
		expect(w.find(".rb-apps-doc").exists()).toBe(false)
		vi.advanceTimersByTime(260)
		await flushPromises()
		expect(w.find(".rb-apps-doc .rb-doc-ident").text()).toContain("WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		expect(w.find(".rb-apps").classes()).toContain("doc-open")
		expect(w.find(".rb-apps-head").attributes("inert")).toBeDefined()
		expect(w.find(".rb-apps-list").attributes("inert")).toBeDefined()
		w.unmount()
	})

	it("adds once on a real double-click of a row and never opens the documentation", async () => {
		const w = await render()
		await openApp(w, "copilot_actions")
		const r = row(w, IP_BLOCK)
		await click(r, 1)
		await click(r, 2)
		await r.trigger("dblclick")
		vi.advanceTimersByTime(1000)
		await flushPromises()
		expect(w.emitted("add")).toHaveLength(1)
		expect(w.emitted("add")?.[0]).toEqual([expect.objectContaining({ key: IP_BLOCK }), "default"])
		expect(w.find(".rb-apps-doc").exists()).toBe(false)
		w.unmount()
	})

	it("adds once on a slow double-click whose second click lands on the opened documentation", async () => {
		const w = await render()
		await openApp(w, "copilot_actions")
		await click(row(w, IP_BLOCK), 1)
		vi.advanceTimersByTime(300)
		await flushPromises()
		expect(w.find(".rb-apps-doc").classes()).toContain("arming")
		await w.find(".rb-apps").trigger("dblclick")
		expect(w.emitted("add")).toHaveLength(1)
		expect((w.emitted("add")?.[0]?.[0] as { key: string }).key).toBe(IP_BLOCK)
		expect(w.find(".rb-apps-doc").exists()).toBe(false)
		// after the arming window a double-click on the browser adds nothing
		await click(row(w, IP_BLOCK), 1)
		vi.advanceTimersByTime(1000)
		await flushPromises()
		expect(w.find(".rb-apps-doc").classes()).not.toContain("arming")
		await w.find(".rb-apps").trigger("dblclick")
		expect(w.emitted("add")).toHaveLength(1)
		w.unmount()
	})

	it("opens at once on Space; Back and Esc bring the list back as it was, focus on the row", async () => {
		const w = await render()
		await searchFor(w, "firewall")
		const plain = w.find(".rb-apps-plain").element as HTMLElement
		Object.defineProperty(plain, "scrollTop", { value: 120, writable: true, configurable: true })
		const before = w.findAll(".rb-cat-row").map(x => x.attributes("data-entry-key"))
		await row(w, IP_BLOCK).trigger("keydown", { key: " " })
		await flushPromises()
		expect(w.find(".rb-apps-doc").exists()).toBe(true)
		await w.findAll(".rb-apps-doc button").find(b => b.text() === "Back")?.trigger("click")
		await flushPromises()
		expect(w.find(".rb-apps-doc").exists()).toBe(false)
		expect((w.find("input").element as HTMLInputElement).value).toBe("firewall")
		expect(w.findAll(".rb-cat-row").map(x => x.attributes("data-entry-key"))).toEqual(before)
		expect(w.find(".rb-apps-plain").element).toBe(plain)
		expect(plain.scrollTop).toBe(120)
		expect(document.activeElement).toBe(row(w, IP_BLOCK).element)
		// Esc closes it too
		await row(w, IP_BLOCK).trigger("keydown", { key: " " })
		await flushPromises()
		await w.find(".rb-apps-doc").trigger("keydown", { key: "Escape" })
		await flushPromises()
		expect(w.find(".rb-apps-doc").exists()).toBe(false)
		w.unmount()
	})

	it("adds from the documentation as a new root, or after the selected block", async () => {
		const w = await render({ addAfterLabel: "Filter" })
		await openApp(w, "copilot_actions")
		await row(w, IP_BLOCK).trigger("keydown", { key: " " })
		await flushPromises()
		const buttons = () => w.findAll(".rb-apps-doc button")
		await buttons().find(b => b.text().trim() === "Add as a new block")?.trigger("click")
		await buttons().find(b => b.text().trim() === "Add after Filter")?.trigger("click")
		expect(w.emitted("add")?.map(e => e[1])).toEqual(["root", "after"])
		w.unmount()
	})

	it("back focuses the very row the doc was opened from, not its Recently used copy, without scrolling", async () => {
		localStorage.setItem("rb.catalog.recent.ana", JSON.stringify([IP_BLOCK]))
		resetCatalog()
		const w = await render()
		await openPin(w, "recent")
		await openApp(w, "copilot_actions")
		const copies = w.findAll(`.rb-cat-row[data-entry-key="${IP_BLOCK}"]`)
		expect(copies.length).toBeGreaterThanOrEqual(2)
		const own = copies.at(-1)
		if (!own) throw new Error("no row")
		const plain = w.find(".rb-apps-plain").element as HTMLElement
		Object.defineProperty(plain, "scrollTop", { value: 640, writable: true, configurable: true })
		await own.trigger("keydown", { key: " " })
		await flushPromises()
		expect(w.find(".rb-apps-doc").exists()).toBe(true)
		const focus = vi.spyOn(own.element as HTMLElement, "focus")
		await w.findAll(".rb-apps-doc button").find(b => b.text() === "Back")?.trigger("click")
		await flushPromises()
		expect(document.activeElement).toBe(own.element)
		expect(document.activeElement).not.toBe(copies[0].element)
		expect(focus).toHaveBeenCalledWith({ preventScroll: true })
		expect(plain.scrollTop).toBe(640)
		w.unmount()
	})

	it("warns when a 15th star is refused", async () => {
		localStorage.setItem("rb.catalog.favs.ana", JSON.stringify(actionsData().actions.slice(0, 14).map(a => `copilot-actions:${a.name}`))) // rb-allow-slice: test
		resetCatalog()
		const w = await render()
		await row(w, "node:epss_cve").trigger("keydown", { key: " " })
		await flushPromises()
		await w.find(".rb-apps-doc .rb-doc-star").trigger("click")
		expect(naiveMsg.warning).toHaveBeenCalledWith(FAVOURITES_FULL_TEXT)
		w.unmount()
	})

	it("says an action is no longer listed when its entry goes away, with Back", async () => {
		const w = await render()
		await openApp(w, "playbooks")
		const saved = libraryData().playbooks[0]
		await row(w, `playbooks:${saved.id}`).trigger("keydown", { key: " " })
		await flushPromises()
		api.library.mockImplementation(async () => ({ data: { ...libraryData(), playbooks: [] } }))
		await useCatalog().reload("library")
		await flushPromises()
		expect(w.find(".rb-apps-doc").text()).toContain("This action is no longer listed")
		await w.findAll(".rb-apps-doc button").find(b => b.text() === "Back")?.trigger("click")
		await flushPromises()
		expect(w.find(".rb-apps-doc").exists()).toBe(false)
		w.unmount()
	})
})

describe("appsBrowser: one app's list on the Apps page (D05)", () => {
	it("lists Velociraptor's 116 actions with no app headers, tiles or pins, rows not draggable", async () => {
		localStorage.setItem("rb.catalog.favs.ana", JSON.stringify(["node:epss_cve"]))
		resetCatalog()
		const w = await render({ density: "page", scopeAppId: "velociraptor" })
		expect(w.text()).toContain("Velociraptor")
		// DE-10: the Apps page header counts the app's actions; the list header no longer repeats it
		expect(w.find(".rb-apps-title").text()).not.toContain("actions")
		expect(w.find("input").attributes("placeholder")).toBe("Search 116 actions in Velociraptor")
		expect(w.findAll(".rb-cat-row")).toHaveLength(116)
		expect(w.find("[data-app-header]").exists()).toBe(false)
		expect(w.find(".rb-tile").exists()).toBe(false)
		expect(w.find(".rb-cat-pin").exists()).toBe(false)
		expect(w.findAll(".rb-cat-row").every(r => r.attributes("draggable") === "false")).toBe(true)
		w.unmount()
	})

	it("shows three-line descriptions, marks the active action, emits select without opening a doc, and writes no view prefs", async () => {
		const w = await render({ density: "page", scopeAppId: "copilot_actions", activeKey: IP_BLOCK })
		expect(w.findAll(".rb-seg button").map(b => b.text())).toContain("3 lines")
		expect(w.findAll(".rb-cat-desc.lines-3").length).toBeGreaterThan(0)
		expect(row(w, IP_BLOCK).classes()).toContain("selected")
		await row(w, IP_BLOCK).trigger("click")
		await new Promise(r => setTimeout(r, 300))
		await flushPromises()
		expect(w.emitted("select")).toHaveLength(1)
		expect(w.find(".rb-apps-doc").exists()).toBe(false)
		await w.findAll(".rb-seg button").find(b => b.text() === "Full")?.trigger("click")
		await w.findAll(".rb-seg button").find(b => b.text() === "By action")?.trigger("click")
		expect(localStorage.getItem("rb.catalog.view.v1.ana")).toBeNull()
		expect(w.findAll(".rb-cat-desc.clamped")).toHaveLength(0)
		w.unmount()
	})
})

// Board A2: every filter and display option sits behind one Filters button, folded until asked for.
describe("appsBrowser: Filters (board A2)", () => {
	it("is folded at first; the button opens the chips and how descriptions show, and counts the chips on", async () => {
		const w = await render()
		const toggle = w.find("[data-test=filters-toggle]")
		const panel = w.find("[data-test=filters-panel]")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		expect(toggle.attributes("aria-controls")).toBe(panel.attributes("id"))
		expect(panel.isVisible()).toBe(false)
		expect(w.find("[data-test=filters-count]").exists()).toBe(false)
		await toggle.trigger("click")
		expect(toggle.attributes("aria-expanded")).toBe("true")
		expect(panel.isVisible()).toBe(true)
		// in the panel: Descriptions (Off, 2 lines, Full) and the chips with their counts
		expect(panel.findAll(".rb-seg button").map(b => b.text())).toEqual(["Off", "2 lines", "Full"])
		expect(panel.findAll(".rb-facet").length).toBeGreaterThan(3)
		const chip = panel.findAll(".rb-facet").find(c => c.text().startsWith("Needs approval"))
		await chip?.trigger("click")
		await flushPromises()
		expect(chip?.attributes("aria-pressed")).toBe("true")
		expect(w.find("[data-test=filters-count]").text()).toBe("1")
		expect(toggle.attributes("aria-label")).toBe("Filters, 1 on")
		// folded again, the filter stays on, the button still counts it, and "Clear filters" is beside the count shown
		await toggle.trigger("click")
		expect(panel.isVisible()).toBe(false)
		expect(w.find("[data-test=filters-count]").text()).toBe("1")
		expect(w.find(".rb-apps-count").text()).toContain("Showing")
		await w.find(".rb-apps-count button").trigger("click")
		await flushPromises()
		expect(w.find("[data-test=filters-count]").exists()).toBe(false)
		expect(w.find(".rb-apps-count").exists()).toBe(false)
		w.unmount()
	})

	it("the search says what it searches, with the editor's / key while it is empty", async () => {
		const w = await render()
		expect(w.find("input").attributes("placeholder")).toBe("Search 205 actions in 10 apps")
		expect(w.find(".rb-apps-search .rbc-kbd").text()).toBe("/")
		await w.find("input").setValue("firewall")
		expect(w.find(".rb-apps-search .rbc-kbd").exists()).toBe(false)
		w.unmount()
	})

	it("each block type is a tile with the editor's number key where it has one (none invented for Shuffle)", async () => {
		const w = await render()
		const keys = w.findAll(".rb-tile").map(t => [t.find(".rb-tile-name").text(), t.find(".rb-tile-key").exists() ? t.find(".rb-tile-key").text() : ""])
		expect(keys).toEqual([
			["Action", "1"],
			["Playbook", "2"],
			["Utility", "4"],
			["Filter", "5"],
			["Decision", "6"],
			["Format", "7"],
			["Prompt", "8"]
		])
		w.unmount()
	})
})

// Board A2: an app with many actions lists its first few, then "Show all N actions".
describe("appsBrowser: an app's list is cut short until asked for (board A2)", () => {
	const actionRows = (w: VueWrapper) => w.findAll(".rb-cat-row").filter(r => (r.attributes("data-entry-key") || "").startsWith("copilot-actions:"))

	it("lists the first 8 of 44 with 'Show all 44 actions'; the row lists the rest and focuses the first one left out", async () => {
		const w = await render()
		await header(w, "copilot_actions").find(".rb-cat-app-toggle").trigger("click")
		await flushPromises()
		expect(actionRows(w)).toHaveLength(8)
		const more = w.find("[data-row-key=\"more:copilot_actions\"] [data-test=cat-show-all]")
		expect(more.text()).toBe("Show all 44 actions")
		await more.trigger("click")
		await flushPromises()
		expect(actionRows(w)).toHaveLength(44)
		expect(w.find("[data-test=cat-show-all]").exists()).toBe(false)
		expect(document.activeElement).toBe(actionRows(w)[8].element)
		// folded and opened again, the app lists its first actions again
		await header(w, "copilot_actions").find(".rb-cat-app-toggle").trigger("click")
		await header(w, "copilot_actions").find(".rb-cat-app-toggle").trigger("click")
		await flushPromises()
		expect(actionRows(w)).toHaveLength(8)
		w.unmount()
	})

	it("never cuts a search's matches, the list by action, or one app's own page", async () => {
		const w = await render()
		await w.find("input").setValue("windows")
		await new Promise(r => setTimeout(r, 200))
		await flushPromises()
		expect(w.find("[data-test=cat-show-all]").exists()).toBe(false)
		expect(actionRows(w).length).toBeGreaterThan(8)
		w.unmount()
		resetCatalog()
		const page = await render({ density: "page", scopeAppId: "copilot_actions" })
		expect(page.find("[data-test=cat-show-all]").exists()).toBe(false)
		expect(page.findAll(".rb-cat-row")).toHaveLength(44)
		page.unmount()
	})
})

// DE-10: the facet chips count every action in their scope, so the row says which scope it is.
describe("appsBrowser: the facets say their scope (DE-10)", () => {
	it("on one app's list: 'All actions in this app:'; in the pane: 'Across apps:'", async () => {
		const page = await render({ density: "page", scopeAppId: "velociraptor" })
		expect(page.find("[data-test=facets-scope]").text()).toBe("All actions in this app:")
		// the Apps page names the app above the list; the list's own header counts its actions
		expect(page.find(".rb-apps-title").text()).toBe("Actions · 116")
		expect(page.find("input").attributes("placeholder")).toBe("Search 116 actions in Velociraptor")
		page.unmount()
		const pane = await render()
		expect(pane.find("[data-test=facets-scope]").text()).toBe("Across apps:")
		pane.unmount()
	})
})

// DE-10 review: with a search typed or a chip picked the chips count only the matches, so the label says "Matching".
describe("appsBrowser: the facets' label follows what they count (DE-10 review)", () => {
	it("a search and a picked chip turn the label to 'Matching …'; clearing both turns it back", async () => {
		const page = await render({ density: "page", scopeAppId: "velociraptor" })
		await page.find("input").setValue("windows")
		await new Promise(r => setTimeout(r, 200))
		await flushPromises()
		expect(page.find("[data-test=facets-scope]").text()).toBe("Matching in this app:")
		await page.find("input").setValue("")
		await new Promise(r => setTimeout(r, 200))
		await flushPromises()
		expect(page.find("[data-test=facets-scope]").text()).toBe("All actions in this app:")
		await page.findAll(".rb-facet")[0].trigger("click")
		await flushPromises()
		expect(page.find("[data-test=facets-scope]").text()).toBe("Matching in this app:")
		page.unmount()

		const pane = await render()
		await pane.find("input").setValue("firewall")
		await new Promise(r => setTimeout(r, 200))
		await flushPromises()
		expect(pane.find("[data-test=facets-scope]").text()).toBe("Matching across apps:")
		pane.unmount()
	})

	it("no label when no chip shows (a search matching nothing)", async () => {
		const w = await render()
		await w.find("input").setValue("zzqqxxnothingmatchesthis")
		await new Promise(r => setTimeout(r, 200))
		await flushPromises()
		expect(w.findAll(".rb-facet")).toHaveLength(0)
		expect(w.find("[data-test=facets-scope]").exists()).toBe(false)
		w.unmount()
	})
})
