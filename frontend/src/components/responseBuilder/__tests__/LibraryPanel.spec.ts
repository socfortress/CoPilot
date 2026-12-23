/**
 * LibraryPanel (D18): the library page (board A1): a navigation on the left, the open entry's rows, a preview column.
 * A full description renders with a working More/Less toggle and the collapse is a max-height idiom (no
 * line-clamp/ellipsis); a full run id renders with a Copy button that reaches the clipboard; Delete goes through
 * deletePlaybook (named); a recent-run row shows the playbook name when present; Preview shows a row's flow beside
 * the list, stepped with Previous / Next and closed by its button, Esc or Preview again.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import LibraryPanel from "../LibraryPanel.vue"
import { ENTRY, navEntries, openEntry, sectionHeads } from "./libraryPage"

const writeClipboard = vi.fn(async (_text: string) => true)
vi.mock("../clipboard", () => ({ writeClipboard: (text: string) => writeClipboard(text) }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("../Breakable.vue", () => ({
	default: defineComponent({ name: "Breakable", props: { text: [String, Number], mono: Boolean }, setup: p => () => h("span", { class: "brk" }, String(p.text)) })
}))
vi.mock("naive-ui", () => {
	const passthrough = (name: string, cls: string) => defineComponent({ name, setup: (_p, { slots }) => () => h("div", { class: cls }, slots.default?.()) })
	return {
		NDrawer: passthrough("NDrawer", "n-drawer"),
		NDrawerContent: passthrough("NDrawerContent", "n-drawer-content"),
		NTabs: passthrough("NTabs", "n-tabs"),
		NTabPane: passthrough("NTabPane", "n-tabpane"),
		NTag: passthrough("NTag", "n-tag"),
		NInput: defineComponent({ name: "NInput", props: { value: String, size: String, placeholder: String, clearable: Boolean }, setup: () => () => h("input", { class: "n-input-stub" }) }),
		useMessage: () => ({ success() {}, error() {}, info() {}, warning() {} })
	}
})

const LONG_DESC = "This is a long playbook description ".repeat(6)

function ctx(over: Record<string, unknown> = {}) {
	const templates = [{ id: "template:x", name: "Isolate host", description: LONG_DESC, tags: ["ir"], customer_code: null, enabled: true, is_template: true, node_count: 4, suggested: true, created_by: "soc", updated_at: null }]
	const saved = [{ id: "7", name: "My playbook", description: LONG_DESC, tags: ["custom"], customer_code: "acme", enabled: true, is_template: false, node_count: 3, suggested: false, created_by: "alice", updated_at: null }]
	return {
		libraryOpen: ref(true),
		librarySearch: ref(""),
		templates: ref(templates),
		savedPlaybooks: ref(saved),
		filteredTemplates: ref(templates),
		filteredSavedPlaybooks: ref(saved),
		libraryLoading: ref(false),
		history: ref([
			{ run_id: "run_abc123def456", status: "completed", dry_run: false, playbook_name: "My playbook", alert_id: 7, customer_code: "acme", node_count: 3, ok_count: 3, created_by: "alice", created_at: "2026-01-01T00:00:00Z", completed_at: null }
		]),
		loadPlaybook: vi.fn(),
		deletePlaybook: vi.fn(),
		canDeletePlaybook: () => true,
		openRun: vi.fn(),
		runAge: (iso?: string | null) => (iso ? "2m ago" : ""),
		...over
	}
}

function render(c: Record<string, unknown>) {
	return mount(LibraryPanel, { global: { provide: { [BuilderKey]: c } } })
}

describe("libraryPanel (D18)", () => {
	it("renders a full description with a working More/Less toggle and no clamp when open", async () => {
		const w = render(ctx())
		const desc = w.find(".rb-lib-desc")
		expect(desc.exists()).toBe(true)
		expect(desc.text()).toContain("long playbook description")
		// jsdom reports 0 heights, so force an overflow and re-measure
		Object.defineProperty(desc.element, "scrollHeight", { value: 300, configurable: true })
		Object.defineProperty(desc.element, "clientHeight", { value: 60, configurable: true })
		window.dispatchEvent(new Event("resize"))
		await nextTick()
		const more = w.find(".rb-lib-more")
		expect(more.exists()).toBe(true)
		expect(desc.classes()).toContain("clamped")
		await more.trigger("click")
		expect(w.find(".rb-lib-desc").classes()).not.toContain("clamped")
	})

	it("renders a full run id with a Copy button that reaches the clipboard", async () => {
		const w = render(ctx())
		await openEntry(w, ENTRY.runs)
		expect(w.text()).toContain("run_abc123def456")
		const copy = w.find('[aria-label="Copy run id"]')
		expect(copy.exists()).toBe(true)
		await copy.trigger("click")
		expect(writeClipboard).toHaveBeenCalledWith("run_abc123def456")
	})

	it("a recent-run row shows the playbook name when the item carries it", async () => {
		const w = render(ctx())
		await openEntry(w, ENTRY.runs)
		expect(w.find('[data-test="rb-run-name"]').text()).toBe("My playbook")
	})

	it("lists one place at a time: the navigation names each with its count, and the open one is marked", async () => {
		const w = render(ctx())
		// the listing marks a row for an alert: "For this alert" is offered, first, and open
		expect(navEntries(w).map(e => [e.key, e.label, e.count, e.current, e.tag])).toEqual([
			["alert", "For this alert", "1", true, "BUTTON"],
			["saved", "Saved playbooks", "1", false, "BUTTON"],
			["runs", "Recent runs", "1", false, "BUTTON"],
			["scenario:other", "Other", "1", false, "BUTTON"],
			["usecases", "Shuffle use-cases", "", false, "BUTTON"]
		])
		expect(w.find('[data-test="lib-nav-templates"]').text()).toBe("Templates · 1")
		expect(w.find('[data-test="lib-title"]').text()).toBe("Playbooks for this alert")
		expect(sectionHeads(w)).toEqual(["Suggested for this alert · 1"])
		await openEntry(w, ENTRY.saved)
		expect(navEntries(w).filter(e => e.current).map(e => e.key)).toEqual(["saved"])
		expect(w.find('[data-test="lib-title"]').text()).toBe("Saved playbooks")
		expect(sectionHeads(w)).toEqual(["Saved playbooks · 1"])
		expect(w.findAll(".rb-lib-title").map(t => t.text())).toEqual(["My playbook"])
		await openEntry(w, ENTRY.other)
		expect(w.find('[data-test="lib-title"]').text()).toBe("Templates · Other")
		expect(w.findAll(".rb-lib-title").map(t => t.text())).toEqual(["Isolate host"])
	})

	it("without an alert there is no 'For this alert': the saved playbooks open, else the first scenario", () => {
		const plain = { id: "template:y", name: "Triage", description: "", tags: ["scenario:windows"], customer_code: null, enabled: true, is_template: true, node_count: 2, suggested: false }
		const w = render(ctx({ templates: ref([plain]), filteredTemplates: ref([plain]) }))
		expect(navEntries(w).map(e => e.key)).toEqual(["saved", "runs", "scenario:windows", "usecases"])
		expect(navEntries(w).find(e => e.current)?.key).toBe("saved")
		const none = render(ctx({ templates: ref([plain]), filteredTemplates: ref([plain]), savedPlaybooks: ref([]), filteredSavedPlaybooks: ref([]) }))
		expect(navEntries(none).find(e => e.current)?.key).toBe("scenario:windows")
		expect(none.findAll(".rb-lib-title").map(t => t.text())).toEqual(["Triage"])
	})

	it("a row is not draggable: the library is a page, and a sub-playbook block is added from the catalogue", () => {
		const w = render(ctx())
		expect(w.find(".rb-lib-item").attributes("draggable")).toBeUndefined()
	})

	it("is a page shown only while the library is open", async () => {
		const open = ref(true)
		const w = render(ctx({ libraryOpen: open }))
		expect(w.find('[data-testid="rb-library"]').exists()).toBe(true)
		open.value = false
		await nextTick()
		expect(w.find('[data-testid="rb-library"]').exists()).toBe(false)
	})

	it("a row opens in Run from its Run button and in Build from Edit, without also loading through the row", async () => {
		const c = ctx()
		const w = render(c)
		const item = w.find(".rb-lib-item")
		await item.find('[data-test="lib-run"]').trigger("click")
		expect(c.loadPlaybook).toHaveBeenCalledTimes(1)
		expect(c.loadPlaybook).toHaveBeenLastCalledWith("template:x", "run")
		await item.find('[data-test="lib-edit"]').trigger("click")
		expect(c.loadPlaybook).toHaveBeenCalledTimes(2)
		expect(c.loadPlaybook).toHaveBeenLastCalledWith("template:x")
		// the buttons name the playbook they open
		expect(item.find('[data-test="lib-run"]').attributes("aria-label")).toBe("Run Isolate host")
	})

	function previewCtx() {
		const tpl = (id: string, name: string) => ({ id, name, description: `About ${name}.`, tags: [], customer_code: null, enabled: true, is_template: true, node_count: 2, suggested: true })
		const list = [tpl("template:a", "First"), tpl("template:b", "Second"), tpl("template:c", "Third")]
		return ctx({ templates: ref(list), filteredTemplates: ref(list) })
	}
	function renderPreview(c: Record<string, unknown>) {
		return mount(LibraryPanel, {
			attachTo: document.body,
			global: {
				provide: { [BuilderKey]: c },
				stubs: { LibraryPreview: defineComponent({ name: "LibraryPreview", props: { id: String, name: String }, setup: p => () => h("div", { "class": "preview-stub", "data-id": p.id }) }) }
			}
		})
	}

	it("preview opens the row's flow in the preview column without loading the row, one row at a time", async () => {
		const c = previewCtx()
		const w = renderPreview(c)
		const buttons = w.findAll('[data-test="lib-preview"]')
		expect(buttons).toHaveLength(3)
		expect(buttons[0].attributes("aria-expanded")).toBe("false")
		expect(w.find('[data-test="lib-preview-pane"]').exists()).toBe(false)
		await buttons[0].trigger("click")
		await nextTick()
		expect(buttons[0].attributes("aria-expanded")).toBe("true")
		expect(c.loadPlaybook).not.toHaveBeenCalled()
		// the column says what it is, shows the name and the whole description, and reads the row's flow
		const pane = w.find('[data-test="lib-preview-pane"]')
		expect(pane.text()).toContain("Read only")
		expect(pane.text()).toContain("Nothing is opened or changed.")
		expect(pane.find('[data-test="lib-preview-name"]').text()).toBe("First")
		expect(pane.find('[data-test="lib-preview-desc"]').text()).toBe("About First.")
		expect(pane.find(".preview-stub").attributes("data-id")).toBe("template:a")
		// the previewed row is marked in the list
		expect(w.findAll(".rb-lib-item")[0].classes()).toContain("on")
		// another row's Preview takes its place
		await buttons[1].trigger("click")
		await nextTick()
		expect(buttons[0].attributes("aria-expanded")).toBe("false")
		expect(buttons[1].attributes("aria-expanded")).toBe("true")
		expect(w.find(".preview-stub").attributes("data-id")).toBe("template:b")
		// a second click closes it
		await buttons[1].trigger("click")
		await nextTick()
		expect(buttons[1].attributes("aria-expanded")).toBe("false")
		expect(w.find('[data-test="lib-preview-pane"]').exists()).toBe(false)
		w.unmount()
	})

	it("the preview steps through the listed rows with Previous / Next, and closes by its button or Esc", async () => {
		const c = previewCtx()
		const w = renderPreview(c)
		const rowButton = (i: number) => w.findAll('[data-test="lib-preview"]')[i]
		await rowButton(0).trigger("click")
		const prev = () => w.find('[data-test="lib-preview-prev"]')
		const next = () => w.find('[data-test="lib-preview-next"]')
		expect(prev().attributes("disabled")).toBeDefined()
		expect(next().attributes("disabled")).toBeUndefined()
		await next().trigger("click")
		expect(w.find(".preview-stub").attributes("data-id")).toBe("template:b")
		await next().trigger("click")
		expect(w.find(".preview-stub").attributes("data-id")).toBe("template:c")
		expect(next().attributes("disabled")).toBeDefined()
		await prev().trigger("click")
		expect(w.find(".preview-stub").attributes("data-id")).toBe("template:b")
		expect(rowButton(1).attributes("aria-expanded")).toBe("true")
		// the close button closes it and hands the focus back to the row's Preview button
		await w.find('[data-test="lib-preview-close"]').trigger("click")
		await nextTick()
		expect(w.find('[data-test="lib-preview-pane"]').exists()).toBe(false)
		expect(document.activeElement).toBe(rowButton(1).element)
		// Esc closes it too, and is not passed on
		await rowButton(2).trigger("click")
		expect(w.find('[data-test="lib-preview-pane"]').exists()).toBe(true)
		const esc = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })
		rowButton(2).element.dispatchEvent(esc)
		await nextTick()
		expect(esc.defaultPrevented).toBe(true)
		expect(w.find('[data-test="lib-preview-pane"]').exists()).toBe(false)
		expect(c.loadPlaybook).not.toHaveBeenCalled()
		w.unmount()
	})

	it("the preview's own Edit and Run open the previewed row, and a row no longer listed takes its preview with it", async () => {
		const c = previewCtx()
		const w = renderPreview(c)
		await w.findAll('[data-test="lib-preview"]')[1].trigger("click")
		await w.find('[data-test="lib-preview-run"]').trigger("click")
		expect(c.loadPlaybook).toHaveBeenLastCalledWith("template:b", "run")
		await w.find('[data-test="lib-preview-edit"]').trigger("click")
		expect(c.loadPlaybook).toHaveBeenLastCalledWith("template:b")
		expect(c.loadPlaybook).toHaveBeenCalledTimes(2)
		// Recent runs lists no playbook: the preview goes
		await openEntry(w, ENTRY.runs)
		await nextTick()
		expect(w.find('[data-test="lib-preview-pane"]').exists()).toBe(false)
		w.unmount()
	})

	it("a saved row and its preview say who saved it, for whom and what uses it", async () => {
		const base = { description: "", tags: ["containment"], enabled: true, is_template: false, node_count: 1, created_by: "alice", updated_at: null }
		const saved = [
			{ ...base, id: "7", name: "Acme's", customer_code: "acme", used_by: 1 },
			{ ...base, id: "8", name: "Shared", customer_code: null, used_by: 0 }
		]
		const w = renderPreview(ctx({ savedPlaybooks: ref(saved), filteredSavedPlaybooks: ref(saved) }))
		await openEntry(w, ENTRY.saved)
		const facts = w.findAll(".rb-lib-item .rb-lib-meta").map(m => m.findAll("span").map(x => x.text()).join(" "))
		expect(facts).toEqual(["Saved by alice · customer acme · Used by 1 playbook", "Saved by alice · all customers"])
		await w.findAll('[data-test="lib-preview"]')[0].trigger("click")
		expect(w.find('[data-test="lib-preview-meta"]').text()).toBe("Saved by alice · customer acme · Used by 1 playbook")
		expect(w.find('[data-test="lib-preview-tags"]').text()).toBe("containment")
		w.unmount()
	})

	it("the alert's strip names the host and the user the run inputs hold", () => {
		const w = render(ctx({ alertSummary: ref({ alert_id: 5, alert_name: "Suspicious PowerShell", source: "wazuh", customer_code: "acme" }), entities: { host: "WIN-ACME-01", user: "j.doe", ip: "" } }))
		expect(w.find('[data-test="lib-for-alert"]').text()).toContain("Suspicious PowerShell · WIN-ACME-01 · j.doe · wazuh · customer acme")
	})

	it("says which alert a playbook is being chosen for", () => {
		const w = render(ctx({ alertSummary: ref({ alert_id: 5, alert_name: "Suspicious PowerShell", source: "wazuh", customer_code: "acme" }) }))
		expect(w.find('[data-test="lib-for-alert"]').text()).toContain("alert #5")
		expect(w.find('[data-test="lib-for-alert"]').text()).toContain("Suspicious PowerShell · wazuh · customer acme")
		expect(render(ctx()).find('[data-test="lib-for-alert"]').exists()).toBe(false)
		// a context without the alert commands offers neither
		expect(w.find('[data-test="lib-alert-change"]').exists()).toBe(false)
		expect(w.find('[data-test="lib-alert-clear"]').exists()).toBe(false)
	})

	it("the alert's strip clears the alert, and loads another one by its number", async () => {
		const clearAlert = vi.fn()
		const testAgainstAlert = vi.fn(async () => true)
		const cat = { reload: vi.fn(async () => {}) }
		const w = mount(LibraryPanel, {
			attachTo: document.body,
			global: {
				provide: { [BuilderKey]: ctx({ alertSummary: ref({ alert_id: 5, alert_name: "Suspicious PowerShell", customer_code: "acme" }), clearAlert, testAgainstAlert, alertLoading: ref(false), cat }) }
			}
		})
		await w.find('[data-test="lib-alert-clear"]').trigger("click")
		expect(clearAlert).toHaveBeenCalledTimes(1)
		// the library was listed for that alert: it is listed again
		expect(cat.reload).toHaveBeenCalledTimes(1)
		expect(cat.reload).toHaveBeenLastCalledWith("library")
		await w.find('[data-test="lib-alert-change"]').trigger("click")
		await nextTick()
		const input = w.find('[data-test="lib-alert-input"]')
		expect(document.activeElement).toBe(input.element)
		// only a positive whole number is an alert id
		const load = () => w.find('[data-test="lib-alert-load"]')
		expect(load().attributes("disabled")).toBeDefined()
		await input.setValue("12a")
		expect(load().attributes("disabled")).toBeDefined()
		await input.setValue("12")
		expect(load().attributes("disabled")).toBeUndefined()
		await w.find('[data-test="lib-alert-form"]').trigger("submit")
		expect(testAgainstAlert).toHaveBeenCalledWith(12)
		await nextTick()
		await nextTick()
		// it loaded: the form closes, the library is listed for the new alert, and the focus is back on Change alert
		expect(w.find('[data-test="lib-alert-form"]').exists()).toBe(false)
		expect(cat.reload).toHaveBeenCalledTimes(2)
		expect(document.activeElement).toBe(w.find('[data-test="lib-alert-change"]').element)
		// Cancel closes it without loading
		await w.find('[data-test="lib-alert-change"]').trigger("click")
		await w.find('[data-test="lib-alert-cancel"]').trigger("click")
		expect(w.find('[data-test="lib-alert-form"]').exists()).toBe(false)
		expect(testAgainstAlert).toHaveBeenCalledTimes(1)
		w.unmount()
	})

	it("a failed load of another alert keeps the form open on the number typed", async () => {
		const testAgainstAlert = vi.fn(async () => false)
		const cat = { reload: vi.fn(async () => {}) }
		const w = render(ctx({ alertSummary: ref({ alert_id: 5, alert_name: "x", customer_code: "acme" }), clearAlert: vi.fn(), testAgainstAlert, alertLoading: ref(false), cat }))
		await w.find('[data-test="lib-alert-change"]').trigger("click")
		await w.find('[data-test="lib-alert-input"]').setValue("77")
		await w.find('[data-test="lib-alert-form"]').trigger("submit")
		await nextTick()
		expect(testAgainstAlert).toHaveBeenCalledWith(77)
		expect((w.find('[data-test="lib-alert-input"]').element as HTMLInputElement).value).toBe("77")
		expect(cat.reload).not.toHaveBeenCalled()
	})

	it("delete calls deletePlaybook with the playbook's summary (D36: its used_by reaches the confirmation)", async () => {
		const deletePlaybook = vi.fn()
		const w = render(ctx({ deletePlaybook }))
		await openEntry(w, ENTRY.saved)
		const del = w.find('[aria-label="Delete My playbook"]')
		expect(del.exists()).toBe(true)
		await del.trigger("click")
		expect(deletePlaybook).toHaveBeenCalledTimes(1)
		expect(deletePlaybook.mock.calls[0][0]).toMatchObject({ id: "7", name: "My playbook" })
	})

	it("delete is disabled, naming who can, on a playbook the caller may not delete (D36)", async () => {
		const deletePlaybook = vi.fn()
		const w = render(ctx({ deletePlaybook, canDeletePlaybook: () => false }))
		await openEntry(w, ENTRY.saved)
		// a starter template has no Delete: only the saved row carries one
		expect(w.findAll('[data-testid="rb-lib-delete"]')).toHaveLength(1)
		const del = w.find('[data-testid="rb-lib-delete"]')
		expect(del.attributes("disabled")).toBeDefined()
		expect(del.attributes("title")).toBe("Only alice or an admin can delete this playbook")
		await del.trigger("click")
		expect(deletePlaybook).not.toHaveBeenCalled()
	})

	it("a saved row says how many playbooks use it, and nothing at 0 (D36)", async () => {
		const base = { description: "", tags: [], customer_code: "acme", enabled: true, is_template: false, node_count: 1, created_by: "alice", updated_at: null }
		const saved = [
			{ ...base, id: "7", name: "Used twice", used_by: 2 },
			{ ...base, id: "8", name: "Used once", used_by: 1 },
			{ ...base, id: "9", name: "Unused", used_by: 0 }
		]
		const w = render(ctx({ savedPlaybooks: ref(saved), filteredSavedPlaybooks: ref(saved) }))
		await openEntry(w, ENTRY.saved)
		const used = w.findAll(".rb-lib-used").map(e => e.text())
		expect(used).toEqual(["· Used by 2 playbooks", "· Used by 1 playbook"])
	})
})

// D26: a recent run that faked a change action carries a "Simulated" badge; a live one doesn't.
describe("libraryPanel recent runs (D26)", () => {
	function item(simulated: boolean) {
		return { run_id: simulated ? "run_sim" : "run_live", status: "completed", dry_run: false, mode: simulated ? "simulated" : "live", simulated, node_count: 1, ok_count: 1 }
	}

	it("badges a simulated run, and only that one", async () => {
		const w = render(ctx({ history: ref([item(true), item(false)]) }))
		await openEntry(w, ENTRY.runs)
		const rows = w.findAll(".rb-lib-item").filter(r => r.text().includes("run_"))
		const sim = rows.find(r => r.text().includes("run_sim"))
		const live = rows.find(r => r.text().includes("run_live"))
		expect(sim?.find(".rb-run-sim").text()).toBe("Simulated")
		expect(live?.find(".rb-run-sim").exists()).toBe(false)
	})
})

// D34: Recent runs flags an interrupted run that needs a resume.
describe("libraryPanel needs resume (D34)", () => {
	const base = { status: "interrupted", dry_run: false, playbook_name: null, alert_id: null, customer_code: "acme", node_count: 2, ok_count: 1, created_by: "alice", created_at: null, completed_at: null }
	it("shows 'Needs resume' only on a run that needs it", async () => {
		const w = render(ctx({ history: ref([{ ...base, run_id: "run_one", needs_resume: true }, { ...base, run_id: "run_two", status: "completed", needs_resume: false }]) }))
		await openEntry(w, ENTRY.runs)
		const items = w.findAll(".rb-lib-item")
		const one = items.find(i => i.text().includes("run_one"))
		const two = items.find(i => i.text().includes("run_two"))
		expect(one?.find(".rb-run-resume").text()).toBe("Needs resume")
		expect(two?.find(".rb-run-resume").exists()).toBe(false)
	})
})

// DE-3: a dry run in Recent runs is never "completed · 4/4" in green: it finished, and its blocks were previewed.
// DE-9: the status is the shared chip (an icon and a word), no longer a dot.
describe("libraryPanel: a dry run in Recent runs (DE-3)", () => {
	const runMeta = (w: ReturnType<typeof render>) => w.find("[data-test=rb-run-meta]").text()
	const chip = (w: ReturnType<typeof render>) => w.find("[data-test=rb-run-status]")
	const dry = (status: string) => ({
		run_id: "run_dry0001",
		status,
		dry_run: true,
		playbook_name: "My playbook",
		alert_id: 7,
		customer_code: "acme",
		node_count: 4,
		ok_count: 4,
		created_by: "alice",
		created_at: "2026-01-01T00:00:00Z",
		completed_at: null
	})

	it("a finished dry run reads 'Dry run finished' in the info tone, its blocks '4 of 4 previewed'", async () => {
		const w = render(ctx({ history: ref([dry("completed")]) }))
		await openEntry(w, ENTRY.runs)
		expect(chip(w).text()).toBe("Dry run finished")
		expect(chip(w).classes()).toContain("tone-info")
		const meta = runMeta(w)
		expect(meta).toContain("4 of 4 previewed")
		expect(meta).not.toContain("dry run")
		expect(meta).not.toContain("ompleted")
		expect(w.find(".rb-run-dot").exists()).toBe(false)
	})

	it("a dry run that failed says so and that it was a dry run", async () => {
		const w = render(ctx({ history: ref([dry("failed")]) }))
		await openEntry(w, ENTRY.runs)
		expect(chip(w).text()).toBe("Failed")
		const meta = runMeta(w)
		expect(meta).toContain("4 of 4 previewed · dry run")
	})

	it("a live run reads 'Completed' in the success tone with its OK count", async () => {
		const w = render(ctx())
		await openEntry(w, ENTRY.runs)
		expect(chip(w).text()).toBe("Completed")
		expect(chip(w).classes()).toContain("tone-success")
		const meta = runMeta(w)
		expect(meta).toContain("3 of 3 OK")
		expect(meta).not.toContain("previewed")
	})
})

// DE-P1: each place's empty line says why it is empty (nothing there, or the search found nothing).
describe("libraryPanel empty lines (DE-P1)", () => {
	it("with no starter templates the navigation says so under Templates", () => {
		const w = render(ctx({ templates: ref([]), filteredTemplates: ref([]) }))
		expect(w.find('[data-test="lib-nav-templates"]').text()).toBe("Templates · 0")
		expect(w.find(".rb-lib-nav").text()).toContain("No starter templates.")
	})

	it("an entry with no match for the search says it was the search, and offers every match", async () => {
		const search = ref("")
		const none = ref<unknown[]>([])
		const c = ctx({ librarySearch: search })
		const w = render({ ...c, filteredSavedPlaybooks: none })
		search.value = "zzz"
		await nextTick()
		// a typed search lists every match; picking an entry narrows it to that entry
		expect(w.find('[data-test="lib-title"]').text()).toBe("Search results")
		await openEntry(w, ENTRY.saved)
		expect(w.find('[data-test="lib-title"]').text()).toBe("Saved playbooks")
		expect(sectionHeads(w)).toEqual(["Saved playbooks · 0 of 1"])
		expect(w.findAll(".rb-lib-empty").map(e => e.text())).toContain("No saved playbook matches the search.")
		await w.find('[data-test="lib-search-all"]').trigger("click")
		expect(w.find('[data-test="lib-title"]').text()).toBe("Search results")
		expect(navEntries(w).some(e => e.current)).toBe(false)
	})

	it("a search that hides every template and saved playbook says it was the search", () => {
		const w = render(ctx({ librarySearch: ref("zzz"), filteredTemplates: ref([]), filteredSavedPlaybooks: ref([]) }))
		const lines = w.findAll(".rb-lib-empty").map(e => e.text())
		expect(lines).toContain("No template matches the search.")
		expect(lines).toContain("No saved playbook matches the search.")
	})

	it("an empty Recent runs reads 'No runs yet.' (the same list shows when its load failed, so no launch hint)", async () => {
		const w = render(ctx({ history: ref([]) }))
		await openEntry(w, ENTRY.runs)
		const lines = w.findAll(".rb-lib-empty").map(e => e.text())
		expect(lines).toContain("No runs yet.")
	})
})
