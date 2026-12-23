/**
 * The editor's left pane (D10), as the two modes split it. Build: BuildPane is always the Apps & Actions browser
 * (the catalogue), with a footer saying how many apps are ready and a way to the Apps page. Run: RunPane holds
 * what the run acts on (the alert's card under "Runs on", and behind "Change" the run inputs), the run's controls
 * and timeline with each block's decisions under its own row, and the run's outcome (RunOutcome, the End block's
 * view): what the playbook will do before a run, the status + counts after, and a progress line while a launch is
 * in flight. The Post summary button is wired to `postSummary` (which routes through the customer-visible-comment
 * confirmation), never to `submitSummary` directly. Covers acceptance #1 (the run inputs; what the run does) and #2
 * (the outcome's counts + Post summary).
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BuildPane from "../BuildPane.vue"
import RunOutcome from "../RunOutcome.vue"
import RunPane from "../RunPane.vue"

// the node ids the DebuggerPanel stand-in lists as timeline rows (set before a mount)
const timeline = vi.hoisted(() => ({ rows: [] as string[] }))

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("../AppsBrowser.vue", () => ({ default: defineComponent({ name: "AppsBrowser", setup: () => () => h("div", { class: "apps-stub" }) }) }))
vi.mock("../RunInputsPanel.vue", () => ({
	default: defineComponent({ name: "RunInputsPanel", setup: () => () => h("div", { class: "ri-stub" }, "run inputs") })
}))
// The run's controls and timeline: a stand-in that renders RunPane's slots as DebuggerPanel's `run` variant does:
// what the run acts on (`runs-on`), its inputs (`inputs`), then the run's rows with `row-after` under each (through
// RunTimeline).
vi.mock("../DebuggerPanel.vue", () => ({
	default: defineComponent({
		name: "DebuggerPanel",
		props: { variant: String, editInputs: { type: Boolean, default: undefined } },
		setup: (p, { slots }) => () =>
			h("div", { "class": "dbg-stub", "data-variant": p.variant, "data-edit-inputs": String(p.editInputs) }, [
				slots["runs-on"]?.(),
				slots.inputs?.(),
				...timeline.rows.map(id => h("div", { "class": "row-stub", "data-row": id }, slots["row-after"]?.({ nodeId: id })))
			])
	})
}))
// the past runs (a popover of its own, RunHistory.spec.ts)
vi.mock("../RunHistory.vue", () => ({ default: defineComponent({ name: "RunHistory", setup: () => () => h("button", { class: "history-stub" }) }) }))
vi.mock("../BlockDecisions.vue", () => ({
	default: defineComponent({
		name: "BlockDecisions",
		props: { node: { type: Object, required: true } },
		setup: p => () => h("div", { class: "decisions-stub", "data-node": (p.node as { id: string }).id })
	})
}))
vi.mock("../Breakable.vue", () => ({
	default: defineComponent({ name: "Breakable", props: { text: String, mono: Boolean }, setup: p => () => h("span", {}, p.text) })
}))
vi.mock("naive-ui", () => ({
	NButton: defineComponent({
		name: "NButton",
		emits: ["click"],
		setup: (_p, { slots, emit }) => () => h("button", { class: "n-button-stub", onClick: () => emit("click") }, slots.default?.())
	}),
	useMessage: () => ({ success() {}, error() {}, info() {}, warning() {} })
}))

function ctx(over: Record<string, unknown> = {}) {
	return {
		selectedNode: ref(null),
		selectedId: ref<string | null>(null),
		cat: {},
		addAfterLabel: ref(null),
		addEntry: vi.fn(),
		clearAddAfter: vi.fn(),
		apps: { enterApps: vi.fn() },
		nodes: ref<unknown[]>([]),
		runNodes: ref<{ node_id: string }[]>([]),
		alertSummary: ref<Record<string, unknown> | null>(null),
		customerCode: ref(""),
		entities: reactive<Record<string, string>>({ host: "", user: "" }),
		ENTITY_TYPES: [
			{ key: "host", label: "Host" },
			{ key: "user", label: "User" }
		],
		runInputsOpen: ref<boolean | null>(null),
		running: ref(false),
		runProgress: ref<{ done: number; total: number } | null>(null),
		runStatus: ref<Record<string, unknown> | null>(null),
		runId: ref<string | null>(null),
		runAlertId: ref<number | null>(null),
		summaryButton: ref("idle"),
		summaryButtonLabel: ref("Post summary"),
		summaryPostedHint: ref(""),
		postingSummary: ref(false),
		postSummary: vi.fn(),
		chips: ref<{ key: string; icon: string; text: string }[]>([]),
		...over
	}
}

/** The run's outcome (the End block's view), on its own. */
function render(c: Record<string, unknown>) {
	return mount(RunOutcome, { global: { provide: { [BuilderKey]: c } } })
}
function renderBuild(c: Record<string, unknown>) {
	return mount(BuildPane, { global: { provide: { [BuilderKey]: c } } })
}
function renderRun(c: Record<string, unknown>, rows: string[] = []) {
	timeline.rows = rows
	return mount(RunPane, { global: { provide: { [BuilderKey]: c } } })
}

const completed = { status: "completed", ok_count: 3, node_count: 3, created_by: "alice", alert_id: 7, created_at: null, completed_at: null, dry_run: false }

describe("buildPane (Build mode): the Apps & Actions browser (D10)", () => {
	it("is always the catalogue: no run inputs and no run outcome, whichever block is selected", () => {
		for (const selected of [null, "__start__", "__end__", "n1"]) {
			const w = renderBuild(ctx({ selectedId: ref(selected), runStatus: ref(completed), runId: ref("run_abc") }))
			expect(w.find(".apps-stub").exists()).toBe(true)
			expect(w.find(".ri-stub").exists()).toBe(false)
			expect(w.find("[data-test=run-outcome]").exists()).toBe(false)
			expect(w.text()).not.toContain("No run yet")
			expect(w.text()).not.toContain("succeeded")
		}
	})

	it("the footer says how many apps are ready, and Manage apps opens the Apps page", async () => {
		const enterApps = vi.fn()
		// ready as the Apps page's Ready tab counts it: ready or simulated; anything else needs setup
		const model = ref({
			apps: [
				{ id: "a", status: "ready" },
				{ id: "b", status: "not_configured" },
				{ id: "c", status: "error", retry: "actions" },
				{ id: "d", status: "simulated" },
				{ id: "e", status: "idle" }
			]
		})
		const w = renderBuild(ctx({ cat: { model }, apps: { enterApps } }))
		expect(w.find(".rb-build-foot-note").text()).toBe("2 of 5 apps ready")
		await w.find("[data-test=manage-apps]").trigger("click")
		expect(enterApps).toHaveBeenCalledTimes(1)
	})

	it("a catalogue not loaded yet says nothing of the apps, and still offers Manage apps", () => {
		const w = renderBuild(ctx())
		expect(w.find(".rb-build-foot-note").text()).toBe("")
		expect(w.find("[data-test=manage-apps]").exists()).toBe(true)
	})
})

describe("runPane (Run mode): what the run acts on, its decisions and its outcome (D10)", () => {
	const inputsShown = (w: ReturnType<typeof renderRun>) => (w.find(".ri-stub").element.parentElement as HTMLElement).style.display !== "none"

	it("shows the run inputs under 'Runs on' while there is no alert and no run (acceptance #1)", () => {
		const w = renderRun(ctx())
		// the card says there is no alert; the editor is open under it
		const card = w.find("section[aria-label=\"Runs on\"] [data-test=run-inputs-line]")
		expect(card.text()).toContain("No alert")
		expect(w.find(".ri-stub").text()).toContain("run inputs")
		expect(inputsShown(w)).toBe(true)
		expect(w.find("[data-test=run-inputs-list]").exists()).toBe(false)
		expect(w.find("[data-test=run-inputs-toggle]").attributes("aria-expanded")).toBe("true")
		// the run's controls are told the editor is open (they show the alert number with it)
		expect(w.find(".dbg-stub").attributes("data-edit-inputs")).toBe("true")
	})

	it("folds them once an alert is loaded: the alert's card and the inputs read-only, and 'Change' opens them again", async () => {
		const runInputsOpen = ref<boolean | null>(null)
		const alertSummary = ref({ alert_id: 7, alert_name: "Suspicious logon", customer_code: "acme" })
		const w = renderRun(ctx({ runInputsOpen, alertSummary, entities: reactive({ host: "DC01", user: "" }) }))
		const card = w.find("[data-test=run-inputs-line]")
		expect(card.text()).toContain("Alert #7")
		expect(card.text()).toContain("Suspicious logon")
		expect(card.text()).toContain("customer acme")
		const list = w.find("[data-test=run-inputs-list]")
		expect(list.text()).toContain("Inputs, read from the alert")
		expect(list.text()).toContain("Host")
		expect(list.text()).toContain("DC01")
		expect(list.text()).not.toContain("User")
		expect(inputsShown(w)).toBe(false)
		expect(w.find(".dbg-stub").attributes("data-edit-inputs")).toBe("false")
		const toggle = w.find("[data-test=run-inputs-toggle]")
		expect(toggle.text()).toBe("Change")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		await toggle.trigger("click")
		expect(runInputsOpen.value).toBe(true)
		// the card stays; the read-only list gives way to the editor
		expect(w.find("[data-test=run-inputs-line]").exists()).toBe(true)
		expect(w.find("[data-test=run-inputs-list]").exists()).toBe(false)
		expect(inputsShown(w)).toBe(true)
		expect(w.find("[data-test=run-inputs-toggle]").text()).toBe("Done")
	})

	it("the builder's showRunInputs (runInputsOpen = true) opens them over an open run, and a launch (false) folds them", async () => {
		const runInputsOpen = ref<boolean | null>(true)
		const w = renderRun(ctx({ runInputsOpen, runId: ref("run_abc"), runStatus: ref(completed) }))
		expect(inputsShown(w)).toBe(true)
		runInputsOpen.value = false
		await w.vm.$nextTick()
		expect(inputsShown(w)).toBe(false)
		expect(w.find("[data-test=run-inputs-line]").text()).toContain("No alert")
	})

	it("mounts the run's controls and timeline as DebuggerPanel's `run` half", () => {
		const w = renderRun(ctx())
		expect(w.find(".dbg-stub").attributes("data-variant")).toBe("run")
	})

	it("shows a block's decisions under its own timeline row, and only for a block that waits for a person", () => {
		const block = (id: string, type: string, status: string | null) => ({ id, data: { def: { type }, result: status ? { status } : null } })
		const nodes = ref([
			block("a", "virustotal_ioc", "ok"),
			block("q", "velociraptor_quarantine", "awaiting_approval"),
			block("p", "prompt", "awaiting_prompt"),
			block("c", "alert_comment", "interrupted"),
			block("e", "alert_comment", "error"),
			block("n", "format", null)
		])
		const runNodes = ref(["a", "q", "p", "c", "e"].map(node_id => ({ node_id })))
		const w = renderRun(ctx({ nodes, runNodes, runId: ref("run_abc") }), ["a", "q", "p", "c", "e"])
		const under = (id: string) => w.find(`.row-stub[data-row="${id}"] .decisions-stub`)
		for (const id of ["q", "p", "c"]) {
			expect(under(id).exists()).toBe(true)
			expect(under(id).attributes("data-node")).toBe(id)
		}
		for (const id of ["a", "e"]) expect(under(id).exists()).toBe(false)
		// each card once: under its row, never repeated below the timeline
		expect(w.findAll(".decisions-stub")).toHaveLength(3)
	})

	it("a waiting block the timeline doesn't list yet still shows its decisions, below the run's controls", () => {
		const nodes = ref([{ id: "q", data: { def: { type: "velociraptor_quarantine" }, result: { status: "awaiting_approval" } } }])
		const w = renderRun(ctx({ nodes, runNodes: ref([]), runId: ref("run_abc") }))
		const cards = w.findAll("section[aria-label=\"Run\"] > .decisions-stub")
		expect(cards).toHaveLength(1)
		expect(cards[0].attributes("data-node")).toBe("q")
	})

	it("with no run, the pane says what the run does, above the commands (acceptance #1)", () => {
		const chips = ref([{ key: "blocks", icon: "carbon:flow", text: "4 blocks", tone: "muted" }])
		const w = renderRun(ctx({ chips }))
		const does = w.find(".dbg-stub section[aria-label=\"Outcome\"]")
		expect(does.find(".rb-run-title").text()).toBe("What this run does")
		expect(does.find("[data-test=run-outcome]").text()).toContain("4 blocks")
		expect(does.find(".ri-stub").exists()).toBe(false)
		// nothing to post before a run: no footer
		expect(w.find("[data-test=run-summary]").exists()).toBe(false)
		expect(w.find(".rb-run-head-label").text()).toBe("New run")
	})

	it("after a run the header names it, and the outcome (under the timeline) carries its status and counts", () => {
		const w = renderRun(ctx({ runStatus: ref({ ...completed, created_at: "2026-11-24T10:00:00Z" }), runId: ref("run_abc") }))
		// the run's short id (the whole id is its title), then when it started
		expect(w.find("[data-test=run-pane-id]").text()).toBe("Run #run_ab")
		expect(w.find("[data-test=run-pane-id]").attributes("title")).toBe("run_abc")
		expect(w.find(".rb-run-head-label time").attributes("datetime")).toBe("2026-11-24T10:00:00.000Z")
		const outcome = w.find(".rb-run-pane section.rb-run-outcome[aria-label=\"Outcome\"]")
		expect(outcome.find(".rb-run-title").text()).toBe("Outcome")
		expect(outcome.find("[data-test=run-outcome]").text()).toContain("Completed")
		expect(outcome.find("[data-test=run-outcome]").text()).toContain("3 of 3 succeeded")
		// what the next run does gives way to the run on screen
		expect(w.find(".dbg-stub section[aria-label=\"Outcome\"]").exists()).toBe(false)
		// the expanded view is offered once there is a run
		expect(w.find("[data-test=run-expand]").exists()).toBe(true)
		expect(renderRun(ctx()).find("[data-test=run-expand]").exists()).toBe(false)
	})

	it("an issue to fix before a launch is said above the commands: how many, and the first one", () => {
		const issues = ref([
			{ key: "a", nodeId: "d1", name: "decision_1", kind: "no-branch", detail: "", severity: "error" },
			{ key: "b", nodeId: null, name: "Playbook", kind: "server", detail: "The graph has a cycle", severity: "error" }
		])
		const w = renderRun(ctx({ issues }))
		const note = w.find("[data-test=run-issues]")
		expect(note.attributes("role")).toBe("note")
		expect(note.text()).toContain("2 issues.")
		expect(note.text()).toContain("“decision_1”")
		expect(renderRun(ctx()).find("[data-test=run-issues]").exists()).toBe(false)
		// a run on screen is not the next launch: the note goes
		expect(renderRun(ctx({ issues, runStatus: ref(completed), runId: ref("run_abc") })).find("[data-test=run-issues]").exists()).toBe(false)
	})
})

describe("runOutcome: the End block's view (D10)", () => {
	it("with no run and no block says to add some; it never holds the run inputs (acceptance #1)", () => {
		const w = render(ctx())
		expect(w.text()).toContain("Add some blocks to see what this playbook will do.")
		expect(w.find(".ri-stub").exists()).toBe(false)
	})

	it("end after a run shows the status and counts (acceptance #2)", () => {
		const w = render(ctx({ runStatus: ref(completed), runId: ref("run_abc") }))
		expect(w.text()).toContain("Completed")
		expect(w.text()).toContain("3 of 3 succeeded")
		expect(w.text()).not.toContain("Add some blocks")
	})

	it("end's Post summary button routes through postSummary, not submitSummary (acceptance #2)", async () => {
		const postSummary = vi.fn()
		const w = render(ctx({ runStatus: ref(completed), runId: ref("run_abc"), summaryButton: ref("ready"), postSummary }))
		const post = w.find("[data-test=post-summary]")
		expect(post.text()).toBe("Post summary")
		expect(post.attributes("disabled")).toBeUndefined()
		await post.trigger("click")
		// postSummary is the only summary handler the pane exposes; it wraps confirmSummaryPost (the
		// customer-visible-comment confirmation) before submitSummary runs.
		expect(postSummary).toHaveBeenCalledTimes(1)
	})

	it("end reads who posted the summary and when, as wrapping text instead of a button, once the run records a post (CF-5)", () => {
		const w = render(
			ctx({
				runStatus: ref(completed),
				runId: ref("run_abc"),
				summaryButton: ref("posted"),
				summaryButtonLabel: ref("Summary posted by alice at 2026-11-24 10:00:00.000"),
				summaryPostedHint: ref("Posted to alert #17 by alice at 2026-11-24T10:00:00.000Z")
			})
		)
		expect(w.find("[data-test=post-summary]").exists()).toBe(false)
		expect(w.findAll("button").some(b => b.text().includes("Summary posted"))).toBe(false)
		const done = w.find("[data-testid=rb-summary-posted]")
		expect(done.exists()).toBe(true)
		expect(done.classes()).toContain("rb-end-posted")
		expect(done.text()).toBe("Summary posted by alice at 2026-11-24 10:00:00.000")
		expect(done.attributes("title")).toBe("Posted to alert #17 by alice at 2026-11-24T10:00:00.000Z")
		// the run's log is the right pane's own tab now: the outcome offers no button to it
		expect(w.findAll("button").some(b => b.text().includes("Open debugger"))).toBe(false)
	})

	it("end offers no summary button for a run that gets none (hidden, the run final)", () => {
		const w = render(ctx({ runStatus: ref(completed), runId: ref("run_abc"), summaryButton: ref("hidden") }))
		expect(w.find("[data-testid=rb-summary-posted]").exists()).toBe(false)
		expect(w.find("[data-test=post-summary]").exists()).toBe(false)
	})

	it("end shows Post summary off, saying when it comes, while a run that will get one is not final yet", () => {
		const waiting = { ...completed, status: "awaiting_approval" }
		const postSummary = vi.fn()
		const w = render(ctx({ runStatus: ref(waiting), runId: ref("run_abc"), runAlertId: ref(7), summaryButton: ref("hidden"), postSummary }))
		const post = w.find("[data-test=post-summary]")
		expect(post.attributes("disabled")).toBeDefined()
		expect(w.find(".rb-end-sum-note").text()).toBe("to alert #7, when the run ends")
		expect(post.attributes("aria-describedby")).toBe(w.find(".rb-end-sum-note").attributes("id"))
		// a dry run, and a run of no alert, post none: nothing is promised
		expect(render(ctx({ runStatus: ref({ ...waiting, dry_run: true }), runId: ref("r"), runAlertId: ref(7), summaryButton: ref("hidden") })).find("[data-test=post-summary]").exists()).toBe(false)
		expect(render(ctx({ runStatus: ref(waiting), runId: ref("r"), runAlertId: ref(null), summaryButton: ref("hidden") })).find("[data-test=post-summary]").exists()).toBe(false)
	})

	it("end shows a running line while a launch is in flight", () => {
		const w = render(ctx({ running: ref(true), runProgress: ref({ done: 1, total: 3 }) }))
		expect(w.text()).toContain("Running")
		expect(w.text()).toContain("1 of 3")
		expect(w.text()).not.toContain("Add some blocks")
	})
})

// D23 + D31: the outcome's blast-radius chips (before a run) render in their tone (a close red, egress amber), in full.
describe("runOutcome blast radius tones (D23, D31)", () => {
	it("renders a close in red and egress in amber", () => {
		const chips = ref([
			{ key: "closes-case", tone: "error", text: "Closes the case", icon: "carbon:close-outline" },
			{ key: "write-times", tone: "warning", text: "Writes up to 25 times", icon: "carbon:repeat" },
			{ key: "egress-indicators", tone: "warning", text: "Sends indicators to: VirusTotal, OpenCTI", icon: "carbon:data-share" }
		])
		const w = render(ctx({ chips }))
		const find = (text: string) => w.findAll(".rb-end-chip").find(c => c.text() === text)
		expect(find("Closes the case")?.classes()).toContain("tone-error")
		expect(find("Writes up to 25 times")?.classes()).toContain("tone-warning")
		expect(find("Sends indicators to: VirusTotal, OpenCTI")?.classes()).toContain("tone-warning")
	})
})

// DE-3: the outcome of a finished dry run reads the End card's sentence in the info tone, never "succeeded".
describe("runOutcome: a dry run (DE-3)", () => {
	const dryNodes = [
		{ node_id: "a", node_type: "virustotal_ioc", status: "ok", summary: "Dry run — would execute", data: { dry_run: true } },
		{ node_id: "b", node_type: "opencti_ioc", status: "ok", summary: "Dry run — would execute", data: { dry_run: true } },
		{ node_id: "c", node_type: "epss_cve", status: "ok", summary: "Dry run — would execute", data: { dry_run: true } },
		{ node_id: "d", node_type: "format", status: "skipped", summary: "Dry run — would run only if an upstream block fails", data: { dry_run: true, failure_path: true } }
	]
	const dry = { ...completed, dry_run: true, ok_count: 3, node_count: 4, nodes: dryNodes }

	it("a finished dry run shows what would run, in the info tone", () => {
		const w = render(ctx({ runStatus: ref(dry), runId: ref("run_dry") }))
		const s = w.find(".rb-end-status")
		expect(s.text()).toBe("Dry run finished — 3 of 4 blocks would run · 1 skipped (failure path)")
		expect(s.classes()).toContain("st-dry")
		expect(s.classes()).not.toContain("st-completed")
		expect(w.text()).not.toContain("succeeded")
	})

	it("a dry run still running says how many would run so far, never 'succeeded'", () => {
		const w = render(ctx({ runStatus: ref({ ...dry, status: "failed" }), runId: ref("run_dry") }))
		expect(w.find(".rb-end-status").text()).toBe("Failed · 3 of 4 would run")
		expect(w.text()).not.toContain("succeeded")
	})

	it("a live run's outcome is unchanged", () => {
		const w = render(ctx({ runStatus: ref(completed), runId: ref("run_abc") }))
		expect(w.find(".rb-end-status").classes()).toContain("st-completed")
		expect(w.text()).toContain("3 of 3 succeeded")
	})
})

// DE-9: the outcome says a run's status in the shared vocabulary (icon + word + tone), and its times without ms.
describe("runOutcome: the run-status vocabulary (DE-9)", () => {
	it("an awaiting-approval run reads 'Awaiting approval' in the warning tone, with an icon", () => {
		const waiting = { ...completed, status: "awaiting_approval", ok_count: 1 }
		const w = render(ctx({ runStatus: ref(waiting), runId: ref("run_abc") }))
		const s = w.find(".rb-end-status")
		expect(s.text()).toBe("Awaiting approval · 1 of 3 succeeded")
		expect(s.classes()).toContain("tone-warning")
		expect(s.find(".icon-stub").exists()).toBe(true)
	})

	it("a live run that completed with a block in a problem state reads 'Completed' in the warning tone", () => {
		const nodes = [
			{ node_id: "a", node_type: "x", status: "ok", summary: "" },
			{ node_id: "b", node_type: "x", status: "ok", summary: "" },
			{ node_id: "c", node_type: "x", status: "error", summary: "" }
		]
		const w = render(ctx({ runStatus: ref({ ...completed, ok_count: 2, nodes }), runId: ref("run_abc") }))
		expect(w.find(".rb-end-status").text()).toBe("Completed · 2 of 3 succeeded")
		expect(w.find(".rb-end-status").classes()).toContain("tone-warning")
	})

	it("a clean run with a Decision (blocked + skipped) and an empty search stays a success with the checkmark", () => {
		const nodes = [
			{ node_id: "a", node_type: "x", status: "ok", summary: "" },
			{ node_id: "d", node_type: "decision", status: "blocked", summary: "" },
			{ node_id: "t", node_type: "x", status: "skipped", summary: "" },
			{ node_id: "e", node_type: "x", status: "empty", summary: "" }
		]
		const w = render(ctx({ runStatus: ref({ ...completed, ok_count: 1, node_count: 4, nodes }), runId: ref("run_abc") }))
		const st = w.find(".rb-end-status")
		expect(st.classes()).toContain("tone-success")
		expect(st.classes()).not.toContain("tone-warning")
		expect(st.findComponent({ name: "Icon" }).props("name")).toBe("carbon:checkmark-filled")
	})

	it("started and Finished show local time without milliseconds, the UTC ISO time in the title and datetime", () => {
		const timed = { ...completed, created_at: "2026-11-13T14:02:11.123Z", completed_at: "2026-11-13T14:03:00.987Z" }
		const w = render(ctx({ runStatus: ref(timed), runId: ref("run_abc") }))
		const times = w.findAll("time.rb-end-v")
		expect(times).toHaveLength(2)
		expect(times[0].text()).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/)
		expect(times[0].attributes("title")).toBe("UTC 2026-11-13T14:02:11.123Z")
		expect(times[0].attributes("datetime")).toBe("2026-11-13T14:02:11.123Z")
		expect(times[1].text()).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/)
	})
})
