/**
 * DE-9: one run-status vocabulary. RUN_STATUS_VIEW / runStatusView say a run's status as an icon, a word and a tone,
 * the statuses a run shares with its blocks being STATUS_VIEW's very views, so "Awaiting approval" reads amber with a
 * lock everywhere. Recent runs rows lead with the playbook's name (recentRunRow), its status chip, its facts, the run
 * id in full and the time without milliseconds (UTC ISO in the title). No pane keeps a STATUS_LABELS map of its own.
 */
import type { PlaybookNodeRun, RunHistoryItem } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { clockText, DRY_RUN_OK_VIEW, recentRunRow, RUN_STATUS_VIEW, runStatusView, STATUS_VIEW } from "../blockView"
import { runOutcomeText } from "../graphView"
import LibraryPanel from "../LibraryPanel.vue"
import { entryTime } from "../runLog"
import { runDoneView } from "../runState"
import { WAITING_INPUT_VIEW } from "../shuffleWaiting"
import { ENTRY, openEntry } from "./libraryPage"

vi.mock("../clipboard", () => ({ writeClipboard: async () => true }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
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
		NInput: defineComponent({ name: "NInput", props: { value: String }, setup: () => () => h("input", { class: "n-input-stub" }) }),
		useMessage: () => ({ success() {}, error() {}, info() {}, warning() {} })
	}
})

function run(over: Partial<RunHistoryItem> = {}): RunHistoryItem {
	return {
		run_id: "run_0123456789abcdef0123456789abcdef",
		status: "completed",
		dry_run: false,
		mode: "live",
		simulated: false,
		playbook_name: "Isolate host",
		alert_id: 12,
		customer_code: "acme",
		node_count: 4,
		ok_count: 3,
		created_by: "admin",
		created_at: "2026-11-13T14:02:11.123Z",
		completed_at: null,
		...over
	} as RunHistoryItem
}

describe("the run-status vocabulary (DE-9)", () => {
	it("shares STATUS_VIEW's views for the statuses a run and its blocks have in common", () => {
		expect(RUN_STATUS_VIEW.awaiting_approval).toBe(STATUS_VIEW.awaiting_approval)
		expect(RUN_STATUS_VIEW.awaiting_approval).toEqual({ word: "Awaiting approval", icon: "carbon:locked", tone: "warning" })
		expect(RUN_STATUS_VIEW.interrupted).toBe(STATUS_VIEW.interrupted)
		expect(RUN_STATUS_VIEW.cancelled).toBe(STATUS_VIEW.cancelled)
		expect(RUN_STATUS_VIEW.running).toBe(STATUS_VIEW.running)
		expect(RUN_STATUS_VIEW.awaiting_prompt).toBe(STATUS_VIEW.awaiting_prompt)
	})
})

describe("runStatusView (DE-9)", () => {
	it("a live run completed is success; with a block in a problem state, a warning", () => {
		const success = { word: "Completed", icon: "carbon:checkmark-filled", tone: "success" }
		const warning = { word: "Completed", icon: "carbon:warning-alt", tone: "warning" }
		expect(runStatusView("completed", { okCount: 4, nodeCount: 4 })).toEqual(success)
		// the counts alone never decide (ok_count counts only `ok` rows): a history item reads as a success
		expect(runStatusView("completed", { okCount: 3, nodeCount: 4 })).toEqual(success)
		for (const bad of ["error", "denied", "expired", "withdrawn", "dismissed", "interrupted", "cancelled"]) {
			expect(runStatusView("completed", { okCount: 1, nodeCount: 2, nodes: [{ status: "ok" }, { status: bad }] })).toEqual(warning)
		}
		expect(runStatusView("completed", { nodes: [{ status: "error", data: { may_have_run: true } }] })).toEqual(warning)
	})

	it("a Decision's False branch, its untaken branch and an empty search are a clean run, never a warning", () => {
		const nodes = [{ status: "ok" }, { status: "blocked" }, { status: "skipped" }, { status: "empty" }]
		expect(runStatusView("completed", { okCount: 1, nodeCount: 4, nodes })).toEqual({
			word: "Completed",
			icon: "carbon:checkmark-filled",
			tone: "success"
		})
	})

	it("a finished dry run reads 'Dry run finished' in the info tone", () => {
		expect(runStatusView("completed", { dryRun: true, okCount: 3, nodeCount: 4 })).toEqual({ word: "Dry run finished", icon: DRY_RUN_OK_VIEW.icon, tone: "info" })
	})

	it("a live run interrupted only by Shuffle User Input waits reads as waiting", () => {
		const nodes = [{ status: "interrupted", data: { shuffle_waiting: true } }]
		expect(runStatusView("interrupted", { nodes })).toEqual(WAITING_INPUT_VIEW)
	})

	it("a run awaiting nothing but answers to prompts reads 'Waiting for answer'", () => {
		const nodes = [{ status: "ok" }, { status: "awaiting_prompt" }]
		expect(runStatusView("awaiting_approval", { nodes }).word).toBe("Waiting for answer")
		expect(runStatusView("awaiting_approval", { nodes: [...nodes, { status: "awaiting_approval" }] }).word).toBe("Awaiting approval")
	})

	it("an unknown status is said plainly, every underscore a space, in the muted tone", () => {
		expect(runStatusView("some_new_status")).toEqual({ word: "Some new status", icon: "carbon:circle-dash", tone: "muted" })
	})

	it("returns a copy: changing it never changes the shared vocabulary", () => {
		const v = runStatusView("failed")
		v.word = "changed"
		expect(RUN_STATUS_VIEW.failed.word).toBe("Failed")
	})
})

describe("human-facing times carry no milliseconds (DE-9)", () => {
	it("clockText has no milliseconds by default; { ms: true } keeps them; the UTC ISO keeps its own", () => {
		const t = clockText("2026-11-13T14:02:11.123Z")
		expect(t?.local).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/)
		expect(t?.utc).toBe("2026-11-13T14:02:11.123Z")
		expect(clockText("2026-11-13T14:02:11.123Z", { ms: true })?.local).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.123$/)
	})

	it("the debugger's log keeps its milliseconds", () => {
		expect(entryTime(Date.parse("2026-11-13T14:02:11.123Z"))).toMatch(/\.123$/)
	})
})

describe("recentRunRow (DE-9)", () => {
	it("leads with the playbook's name, then the status, the facts, the run id and the time", () => {
		const row = recentRunRow(run())
		expect(row.name).toBe("Isolate host")
		// a history item carries only the counts: a success, its "3 of 4 OK" fact saying the rest
		expect(row.view).toEqual({ word: "Completed", icon: "carbon:checkmark-filled", tone: "success" })
		expect(row.meta).toEqual(["3 of 4 OK", "alert #12", "admin"])
		expect(row.runId).toBe("run_0123456789abcdef0123456789abcdef")
		expect(row.time?.local).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/)
	})

	it("an unnamed run reads 'Unsaved playbook'", () => {
		expect(recentRunRow(run({ playbook_name: null })).name).toBe("Unsaved playbook")
		expect(recentRunRow(run({ playbook_name: "   " })).name).toBe("Unsaved playbook")
	})

	it("a dry run counts what it previewed, and says 'dry run' only when the status doesn't", () => {
		expect(recentRunRow(run({ dry_run: true, ok_count: 4 })).meta).toEqual(["4 of 4 previewed", "alert #12", "admin"])
		expect(recentRunRow(run({ dry_run: true, status: "failed" })).meta).toEqual(["3 of 4 previewed", "dry run", "alert #12", "admin"])
	})
})

describe("libraryPanel Recent runs (DE-9)", () => {
	/** The page on its Recent runs entry. */
	async function render(history: RunHistoryItem[]) {
		const ctx = {
			libraryOpen: ref(true),
			librarySearch: ref(""),
			templates: ref([]),
			savedPlaybooks: ref([]),
			filteredTemplates: ref([]),
			filteredSavedPlaybooks: ref([]),
			libraryLoading: ref(false),
			history: ref(history),
			loadPlaybook: vi.fn(),
			deletePlaybook: vi.fn(),
			canDeletePlaybook: () => true,
			openRun: vi.fn(),
			runAge: (iso?: string | null) => (iso ? "2m ago" : "")
		}
		const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: ctx } } })
		await openEntry(w, ENTRY.runs)
		return w
	}

	it("a row leads with the name, then a status chip (icon + word), its facts, the whole run id and the time", async () => {
		const w = await render([run({ simulated: true, needs_resume: true, status: "interrupted" })])
		const item = w.get(".rb-lib-item .rb-lib-main")
		const texts = item.findAll("span, time").map(e => e.text()).filter(Boolean)
		expect(item.text().startsWith("Isolate host")).toBe(true)
		expect(texts[0]).toContain("Isolate host")
		const chip = item.get("[data-test=rb-run-status]")
		expect(chip.text()).toBe("Interrupted")
		expect(chip.find(".icon-stub").exists()).toBe(true)
		expect(chip.classes()).toContain("tone-warning")
		expect(item.find(".rb-run-dot").exists()).toBe(false)
		expect(item.get("[data-test=rb-run-meta]").text()).toBe("3 of 4 OK · alert #12 · admin")
		expect(item.get("[data-test=rb-run-id]").text()).toBe("run_0123456789abcdef0123456789abcdef")
		expect(item.get(".rb-run-sim").text()).toBe("Simulated")
		expect(item.get(".rb-run-resume").text()).toBe("Needs resume")
		const time = item.get("time.rb-run-time")
		expect(time.text()).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} · 2m ago$/)
		expect(time.attributes("title")).toBe("UTC 2026-11-13T14:02:11.123Z")
		expect(time.attributes("datetime")).toBe("2026-11-13T14:02:11.123Z")
		w.unmount()
	})

	it("an awaiting-approval run reads amber with the lock, as everywhere else", async () => {
		const w = await render([run({ status: "awaiting_approval" })])
		const chip = w.get("[data-test=rb-run-status]")
		expect(chip.text()).toBe("Awaiting approval")
		expect(chip.classes()).toContain("tone-warning")
		expect(chip.get(".icon-stub").attributes("data-icon")).toBe("carbon:locked")
		w.unmount()
	})

	it("an unnamed run leads with 'Unsaved playbook'", async () => {
		const w = await render([run({ playbook_name: null })])
		expect(w.get("[data-test=rb-run-name]").text()).toBe("Unsaved playbook")
		w.unmount()
	})
})

describe("no pane keeps a status map of its own (DE-9)", () => {
	it("dataPanel, RunHistory, RunOutcome, LibraryPanel and DebuggerPanel name no STATUS_LABELS and use the shared vocabulary", () => {
		const dir = join(__dirname, "..")
		for (const f of ["DataPanel.vue", "RunHistory.vue", "RunOutcome.vue", "LibraryPanel.vue", "DebuggerPanel.vue"]) {
			const src = readFileSync(join(dir, f), "utf-8")
			expect(src, f).not.toContain("STATUS_LABELS")
			expect(src, f).not.toContain("rb-run-dot")
			expect(/StatusChip|RUN_STATUS_VIEW|runStatusView|recentRunRow/.test(src), f).toBe(true)
		}
		// the Run pane says no status of its own: the top bar, its history (RunHistory) and its outcome (RunOutcome) do
		const pane = readFileSync(join(dir, "RunPane.vue"), "utf-8")
		expect(pane).not.toContain("STATUS_LABELS")
		expect(pane).not.toContain("rb-run-dot")
	})
})

// DE-9 review: the End card (runOutcomeText) and the run-end toast (runDoneView) take their icon and tone from the
// same vocabulary as the run outcome's status line (runStatusView, given the block rows), so one run never shows
// three tones.
describe("the End card, the toast and the run outcome agree on a run's status (DE-9 review)", () => {
	interface Row { node_id: string; node_type: string; status: string; summary: string; data?: unknown }
	const row = (id: string, status: string, data?: unknown): Row => ({ node_id: id, node_type: "x", status, summary: "", data })
	const cases: [string, string, Row[]][] = [
		["awaiting_approval, prompts only", "awaiting_approval", [row("a", "ok"), row("p", "awaiting_prompt")]],
		["awaiting_approval", "awaiting_approval", [row("a", "ok"), row("q", "awaiting_approval")]],
		["interrupted", "interrupted", [row("a", "ok"), row("b", "interrupted", { may_have_run: true })]],
		["cancelled", "cancelled", [row("a", "ok"), row("b", "cancelled")]],
		["completed clean", "completed", [row("a", "ok"), row("d", "blocked"), row("s", "skipped"), row("e", "empty")]],
		["completed with an error", "completed", [row("a", "ok"), row("b", "error")]]
	]
	const toastType = (tone: string) => (tone === "success" || tone === "warning" || tone === "error" ? tone : "info")

	it.each(cases)("%s", (_label, status, nodes) => {
		const ok = nodes.filter(n => n.status === "ok").length
		const view = runStatusView(status, { okCount: ok, nodeCount: nodes.length, nodes })
		const card = runOutcomeText(status, false, ok, nodes.length, nodes as PlaybookNodeRun[])
		expect({ icon: card.icon, tone: card.tone }).toEqual({ icon: view.icon, tone: view.tone })
		const toast = runDoneView({ dry_run: false, status, nodes: nodes as PlaybookNodeRun[], node_count: nodes.length, simulated: false } as Parameters<typeof runDoneView>[0])
		expect(toast.type).toBe(toastType(view.tone))
	})

	it("a run waiting only for answers says so on the End card, as the run outcome does", () => {
		const nodes = [row("p", "awaiting_prompt")] as PlaybookNodeRun[]
		expect(runOutcomeText("awaiting_approval", false, 0, 1, nodes)).toEqual({ icon: "carbon:help-filled", tone: "warning", text: "Waiting for answer" })
		expect(runOutcomeText("awaiting_approval", false, 0, 1).text).toBe("Awaiting approval")
	})

	it("a clean run with a Decision and an empty search is a success everywhere", () => {
		const nodes = [row("a", "ok"), row("d", "blocked"), row("s", "skipped"), row("e", "empty")] as PlaybookNodeRun[]
		expect(runOutcomeText("completed", false, 1, 4, nodes)).toMatchObject({ icon: "carbon:checkmark-filled", tone: "success" })
		expect(runDoneView({ dry_run: false, status: "completed", nodes, node_count: 4, simulated: false } as Parameters<typeof runDoneView>[0]).type).toBe("success")
	})
})
