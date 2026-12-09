/**
 * LibraryPanel (D18): the three-tab library drawer. A full description renders with a working More/Less
 * toggle and the collapse is a max-height idiom (no line-clamp/ellipsis); a full run id renders with a Copy
 * button that reaches the clipboard; a row dragstart carries the ENTRY_MIME `playbooks:<id>` for the canvas
 * drop path; Delete goes through deletePlaybook (named); a recent-run row shows the playbook name when present.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import LibraryPanel from "../LibraryPanel.vue"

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
		expect(w.text()).toContain("run_abc123def456")
		const copy = w.find('[aria-label="Copy run id"]')
		expect(copy.exists()).toBe(true)
		await copy.trigger("click")
		expect(writeClipboard).toHaveBeenCalledWith("run_abc123def456")
	})

	it("a recent-run row shows the playbook name when the item carries it", () => {
		expect(render(ctx()).text()).toContain("My playbook")
	})

	it("a row dragstart carries the ENTRY_MIME playbooks:<id> key", async () => {
		const w = render(ctx())
		const setData = vi.fn()
		const dataTransfer = { setData, effectAllowed: "" }
		await w.find(".rb-lib-item").trigger("dragstart", { dataTransfer })
		expect(setData).toHaveBeenCalledWith("application/x-copilot-rb-entry", "playbooks:template:x")
	})

	it("delete calls deletePlaybook with the playbook's summary (D36: its used_by reaches the confirmation)", async () => {
		const deletePlaybook = vi.fn()
		const w = render(ctx({ deletePlaybook }))
		const del = w.find('[aria-label="Delete My playbook"]')
		expect(del.exists()).toBe(true)
		await del.trigger("click")
		expect(deletePlaybook).toHaveBeenCalledTimes(1)
		expect(deletePlaybook.mock.calls[0][0]).toMatchObject({ id: "7", name: "My playbook" })
	})

	it("delete is disabled, naming who can, on a playbook the caller may not delete (D36)", async () => {
		const deletePlaybook = vi.fn()
		const w = render(ctx({ deletePlaybook, canDeletePlaybook: () => false }))
		const del = w.find('[data-testid="rb-lib-delete"]')
		expect(del.attributes("disabled")).toBeDefined()
		expect(del.attributes("title")).toBe("Only alice or an admin can delete this playbook")
		await del.trigger("click")
		expect(deletePlaybook).not.toHaveBeenCalled()
	})

	it("a saved row says how many playbooks use it, and nothing at 0 (D36)", () => {
		const base = { description: "", tags: [], customer_code: "acme", enabled: true, is_template: false, node_count: 1, created_by: "alice", updated_at: null }
		const saved = [
			{ ...base, id: "7", name: "Used twice", used_by: 2 },
			{ ...base, id: "8", name: "Used once", used_by: 1 },
			{ ...base, id: "9", name: "Unused", used_by: 0 }
		]
		const w = render(ctx({ savedPlaybooks: ref(saved), filteredSavedPlaybooks: ref(saved) }))
		const used = w.findAll(".rb-lib-used").map(e => e.text())
		expect(used).toEqual(["· Used by 2 playbooks", "· Used by 1 playbook"])
	})
})

// D26: a recent run that faked a change action carries a "Simulated" badge; a live one doesn't.
describe("libraryPanel recent runs (D26)", () => {
	function item(simulated: boolean) {
		return { run_id: simulated ? "run_sim" : "run_live", status: "completed", dry_run: false, mode: simulated ? "simulated" : "live", simulated, node_count: 1, ok_count: 1 }
	}

	it("badges a simulated run, and only that one", () => {
		const w = render(ctx({ history: ref([item(true), item(false)]) }))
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
	it("shows 'Needs resume' only on a run that needs it", () => {
		const w = render(ctx({ history: ref([{ ...base, run_id: "run_one", needs_resume: true }, { ...base, run_id: "run_two", status: "completed", needs_resume: false }]) }))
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

	it("a finished dry run reads 'Dry run finished' in the info tone, its blocks '4 of 4 previewed'", () => {
		const w = render(ctx({ history: ref([dry("completed")]) }))
		expect(chip(w).text()).toBe("Dry run finished")
		expect(chip(w).classes()).toContain("tone-info")
		const meta = runMeta(w)
		expect(meta).toContain("4 of 4 previewed")
		expect(meta).not.toContain("dry run")
		expect(meta).not.toContain("ompleted")
		expect(w.find(".rb-run-dot").exists()).toBe(false)
	})

	it("a dry run that failed says so and that it was a dry run", () => {
		const w = render(ctx({ history: ref([dry("failed")]) }))
		expect(chip(w).text()).toBe("Failed")
		const meta = runMeta(w)
		expect(meta).toContain("4 of 4 previewed · dry run")
	})

	it("a live run reads 'Completed' in the success tone with its OK count", () => {
		const w = render(ctx())
		expect(chip(w).text()).toBe("Completed")
		expect(chip(w).classes()).toContain("tone-success")
		const meta = runMeta(w)
		expect(meta).toContain("3 of 3 OK")
		expect(meta).not.toContain("previewed")
	})
})

// DE-P1: each tab's empty line says why it is empty (nothing there, or the search found nothing).
describe("libraryPanel empty lines (DE-P1)", () => {
	it("an empty Templates tab says there are no starter templates", () => {
		const w = render(ctx({ templates: ref([]), filteredTemplates: ref([]) }))
		expect(w.text()).toContain("No starter templates.")
	})

	it("a search that hides every template and saved playbook says it was the search", () => {
		const w = render(ctx({ librarySearch: ref("zzz"), filteredTemplates: ref([]), filteredSavedPlaybooks: ref([]) }))
		const lines = w.findAll(".rb-lib-empty").map(e => e.text())
		expect(lines).toContain("No template matches the search.")
		expect(lines).toContain("No saved playbook matches the search.")
	})

	it("an empty Runs tab reads 'No runs yet.' (the same list shows when its load failed, so no launch hint)", () => {
		const w = render(ctx({ history: ref([]) }))
		const lines = w.findAll(".rb-lib-empty").map(e => e.text())
		expect(lines).toContain("No runs yet.")
	})
})
