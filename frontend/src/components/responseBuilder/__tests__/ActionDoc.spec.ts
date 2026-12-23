/**
 * The action documentation (D05): every parameter's description, type, required word and default written
 * out (never only in a title), the artifact facts and degraded line, Copy, the buttons, untrusted text as
 * text, and the risk and data safety lines.
 */
import type { CatalogApp, CatalogEntry, CatalogModel } from "../catalog"
import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import ActionDoc from "../ActionDoc.vue"
import { buildCatalog } from "../catalog"
import { actionsData, fixtureSources, loaded, nodeTypesData } from "./fixtures/catalogSources"
import { nodeTypesD13 } from "./fixtures/d13"

const copy = vi.fn(async (_text: string): Promise<boolean> => true)
vi.mock("../clipboard", () => ({ writeClipboard: (text: string) => copy(text) }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const IP_BLOCK = "copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION"
const RLO = String.fromCharCode(0x202E)

let model: CatalogModel

beforeEach(() => {
	copy.mockClear()
	model = buildCatalog(fixtureSources({ nodeTypes: loaded(nodeTypesD13()) }))
})

function entryOf(key: string, m: CatalogModel = model): CatalogEntry {
	const e = m.byKey.get(key)
	if (!e) throw new Error(`no entry ${key}`)
	return e
}
function appOf(id: string, m: CatalogModel = model): CatalogApp {
	const a = m.apps.find(x => x.id === id)
	if (!a) throw new Error(`no app ${id}`)
	return a
}

function render(key: string, props: Record<string, unknown> = {}, m: CatalogModel = model) {
	const entry = entryOf(key, m)
	return mount(ActionDoc, { props: { entry, app: appOf(entry.appId, m), ...props }, attachTo: document.body })
}

function button(w: ReturnType<typeof render>, text: string) {
	const b = w.findAll("button").find(x => x.text().trim() === text)
	if (!b) throw new Error(`no button ${text}`)
	return b
}

describe("actionDoc component", () => {
	it("writes out every Firewall IP block parameter: label, name, type, required word, default and description", () => {
		const w = render(IP_BLOCK)
		const a = actionsData().actions.find(x => x.name === "WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		if (!a) throw new Error("fixture")
		const rows = w.findAll("tr.rb-doc-param")
		expect(rows).toHaveLength(a.parameters.length)
		a.parameters.forEach((p, i) => {
			const text = rows[i].text()
			expect(text).toContain(p.label)
			expect(text).toContain(p.type || "")
			expect(text).toContain(p.required ? "Required" : "Optional")
			expect(text).toContain(p.default ?? "—")
			expect(text).toContain(p.description || "")
		})
		// nothing is only in a title attribute
		for (const el of w.findAll("[title]")) expect(el.attributes("title")).toBe("")
		expect(w.text()).toContain(a.description)
		expect(w.text()).toContain("windows-firewall-ip-block.ps1")
		expect(w.text()).toContain("1.0.0")
		w.unmount()
	})

	it("shows Pslist's real name, OS, category, six parameters and the degraded line", () => {
		const w = render("velociraptor:collect:Windows.System.Pslist")
		const text = w.text()
		expect(w.find(".rb-doc-ident").text()).toContain("Windows.System.Pslist")
		expect(text).toContain("Windows")
		expect(text).toContain("System")
		expect(w.findAll("tr.rb-doc-param")).toHaveLength(6)
		expect(text).toContain(`Degraded: ${appOf("velociraptor").statusText.replace(/^Degraded: /, "")}`)
		w.unmount()
	})

	it("copies the identifier and a datapath exactly, and says so", async () => {
		const w = render("node:virustotal_ioc")
		await button(w, "Copy identifier").trigger("click")
		await flushPromises()
		expect(copy).toHaveBeenLastCalledWith("virustotal_ioc")
		expect(w.find("[role=status]").text()).toBe("Copied identifier")
		const row = w.findAll("tr.rb-doc-output").find(r => r.text().includes("last_analysis_stats.malicious"))
		await row?.find("button").trigger("click")
		await flushPromises()
		// the path alone: what the inspector's path box takes after choosing 'Output of' this block
		expect(copy).toHaveBeenLastCalledWith("last_analysis_stats.malicious")
		expect(w.find("[role=status]").text()).toBe("Copied path last_analysis_stats.malicious")
		copy.mockResolvedValueOnce(false)
		await button(w, "Copy identifier").trigger("click")
		await flushPromises()
		expect(w.find("[role=status]").text()).toBe("Couldn't copy; select the text instead")
		w.unmount()
	})

	it("adds, adds after the selected block only when there is one, stars and goes back", async () => {
		const w = render(IP_BLOCK)
		expect(w.findAll("button").some(b => b.text().startsWith("Add after"))).toBe(false)
		await button(w, "Add to playbook").trigger("click")
		expect((w.emitted("add")?.[0]?.[0] as CatalogEntry).key).toBe(IP_BLOCK)
		await w.setProps({ addAfterLabel: "Filter", favourite: true, showBack: true })
		await button(w, "Add after Filter").trigger("click")
		expect((w.emitted("add-after")?.[0]?.[0] as CatalogEntry).key).toBe(IP_BLOCK)
		const star = w.find(".rb-doc-star")
		expect(star.attributes("aria-pressed")).toBe("true")
		await star.trigger("click")
		expect(w.emitted("star")?.[0]).toEqual([IP_BLOCK])
		await button(w, "Back").trigger("click")
		expect(w.emitted("back")).toHaveLength(1)
		w.unmount()
	})

	it("disables Add for an unavailable entry and writes why", () => {
		const nt = nodeTypesD13()
		const vt = nt.node_types.find(t => t.type === "virustotal_ioc")
		if (!vt) throw new Error("fixture")
		vt.available = false
		vt.unavailable_reason = "VirusTotal connector is not configured"
		const m = buildCatalog(fixtureSources({ nodeTypes: loaded(nt) }))
		const w = render("node:virustotal_ioc", {}, m)
		expect(button(w, "Add to playbook").attributes("disabled")).toBeDefined()
		expect(w.text()).toContain("Not available: VirusTotal connector is not configured")
		w.unmount()
	})

	it("renders a description holding markup and a bidi override as text, with a marker", () => {
		const nt = nodeTypesD13()
		const vt = nt.node_types.find(t => t.type === "virustotal_ioc")
		if (!vt) throw new Error("fixture")
		vt.description = `<img src=x onerror=alert(1)> evil${RLO}txt.exe`
		const m = buildCatalog(fixtureSources({ nodeTypes: loaded(nt) }))
		const w = render("node:virustotal_ioc", {}, m)
		expect(w.find("img").exists()).toBe(false)
		expect(w.find(".rb-doc-desc").text()).toContain("<img src=x onerror=alert(1)>")
		expect(w.find(".rb-doc-desc").text()).toContain("⟨U+202E⟩")
		expect(w.html()).not.toContain(RLO)
		w.unmount()
	})

	it("links the script's source only when it is a clean https URL", () => {
		const w = render(IP_BLOCK)
		const a = w.find("a.rb-doc-link")
		expect(a.attributes("href")).toMatch(/^https:\/\/raw\.githubusercontent\.com\//)
		expect(a.attributes("rel")).toBe("noopener noreferrer")
		w.unmount()
		const acts = actionsData()
		const ip = acts.actions.find(x => x.name === "WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		if (!ip) throw new Error("fixture")
		ip.repo_url = "http://example.org/script.ps1"
		const m = buildCatalog(fixtureSources({ nodeTypes: loaded(nodeTypesD13()), actions: loaded(acts) }))
		const plain = render(IP_BLOCK, {}, m)
		expect(plain.find("a").exists()).toBe(false)
		expect(plain.text()).toContain("http://example.org/script.ps1")
		plain.unmount()
	})

	it("says Comment on alert is customer-visible and capped at 10 per run, and where VirusTotal's data comes from", () => {
		const c = render("node:alert_comment")
		expect(c.find(".rb-doc-callout").text()).toContain("visible to the customer")
		expect(c.find(".rb-doc-callout").text()).toContain("at most 10 comments per run")
		c.unmount()
		const v = render("node:virustotal_ioc")
		expect(v.text()).toContain("fetched from VirusTotal")
		expect(v.text()).toContain("virustotal_reputation_1:last_analysis_stats.malicious")
		v.unmount()
	})

	it("keeps table semantics on the stacked layout and labels each cell", () => {
		const w = render(IP_BLOCK)
		const table = w.findAll("table.rb-doc-table").find(t => t.find("tr.rb-doc-param").exists())
		if (!table) throw new Error("no parameters table")
		expect(table.attributes("role")).toBe("table")
		expect(table.findAll("[role=columnheader]").map(th => th.text())).toEqual(["Parameter", "Required", "Type", "Default", "Description"])
		const cells = table.findAll("tbody [role=cell]")
		expect(cells.every(c => c.find(".rb-doc-cell-label").exists())).toBe(true)
		// the stacked layout hides the header row: each cell's own label is what a screen reader reads then
		expect(w.findAll(".rb-doc-cell-label").every(l => l.attributes("aria-hidden") === undefined)).toBe(true)
		w.unmount()
	})

	it("names the primary Add by what it does once a block is selected", async () => {
		const w = render(IP_BLOCK)
		expect(w.findAll("button").some(b => b.text().trim() === "Add as a new block")).toBe(false)
		await w.setProps({ addAfterLabel: "Filter" })
		await button(w, "Add as a new block").trigger("click")
		expect((w.emitted("add")?.[0]?.[0] as CatalogEntry).key).toBe(IP_BLOCK)
		expect(w.findAll("button").some(b => b.text().trim() === "Add to playbook")).toBe(false)
		w.unmount()
	})
})

describe("writeClipboard", () => {
	it("says false when neither the Clipboard API nor the legacy copy worked, true when one did", async () => {
		const { writeClipboard } = await vi.importActual<typeof import("../clipboard")>("../clipboard")
		const nav = navigator as Navigator & { clipboard?: unknown }
		const before = Object.getOwnPropertyDescriptor(nav, "clipboard")
		const doc = document as Document & { execCommand?: unknown }
		const exec = doc.execCommand
		try {
			Object.defineProperty(nav, "clipboard", { configurable: true, value: { writeText: vi.fn(async () => Promise.reject(new Error("denied"))) } })
			doc.execCommand = vi.fn(() => false)
			expect(await writeClipboard("x")).toBe(false)
			doc.execCommand = vi.fn(() => true)
			expect(await writeClipboard("x")).toBe(true)
			Object.defineProperty(nav, "clipboard", { configurable: true, value: { writeText: vi.fn(async () => undefined) } })
			doc.execCommand = vi.fn(() => false)
			expect(await writeClipboard("x")).toBe(true)
		} finally {
			if (before) Object.defineProperty(nav, "clipboard", before)
			else delete (nav as { clipboard?: unknown }).clipboard
			doc.execCommand = exec
		}
	})
})

// D23: the action doc of a block that sends indicators out names where, as the backend gives it.
describe("actionDoc egress line (D23)", () => {
	it("a VirusTotal action's doc shows 'Sends indicators to: VirusTotal'", () => {
		const nt = nodeTypesData()
		const vt = nt.node_types.find(t => t.type === "virustotal_ioc")
		if (!vt) throw new Error("virustotal_ioc missing from the fixture")
		vt.egress = "indicator"
		vt.egress_to = ["VirusTotal"]
		const m = buildCatalog(fixtureSources({ nodeTypes: loaded(nt) }))
		const w = render("node:virustotal_ioc", {}, m)
		const badge = w.findAll(".rb-doc-badge").find(b => b.text() === "Sends indicators to: VirusTotal")
		expect(badge?.classes()).toContain("tone-warning")
		expect(badge?.find(".icon-stub").attributes("data-icon")).toBe("carbon:data-share")
		w.unmount()
	})
})
