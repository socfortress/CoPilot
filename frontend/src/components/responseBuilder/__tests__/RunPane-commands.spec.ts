/**
 * The Run pane (the left pane in Run mode) holds what used to sit in the top bar for a run, once:
 * - "Runs on" (DE-P1, RB-14): the card of the alert the run acts on, its id a link to the alert's page, and a real
 *   button (Change / Done) that shows the run inputs editor (never a form submit). An alert without a name keeps both.
 *   Folded, the inputs the run gets are listed read-only; a run on screen makes the card compact.
 * - Launch, Dry run and Cancel run (DebuggerPanel's `run` half): Launch is the guarded launch, Dry run launches dry,
 *   Cancel run shows only when the server says this analyst may cancel (D33) and waits while a decision is sent.
 * - Each block's decision (approval, prompt, recovery) under its own timeline row.
 * - The outcome (RunOutcome): Post summary when ready (CF-5), off with what it waits for before, who posted it and
 *   when as text that wraps once posted; before a run, what the playbook will do, in each chip's tone (D23, D31).
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DebuggerPanel from "../DebuggerPanel.vue"
import RunOutcome from "../RunOutcome.vue"
import RunPane from "../RunPane.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	useMessage: () => ({ success: vi.fn(), error: vi.fn() }),
	NButton: defineComponent({
		name: "NButton",
		props: { disabled: Boolean, loading: Boolean, type: String, size: String, tertiary: Boolean },
		emits: ["click"],
		setup: (p, { slots, emit }) => () => h("button", { class: "n-button-stub", disabled: p.disabled, onClick: () => emit("click") }, slots.default?.())
	})
}))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterAll(() => vi.unstubAllGlobals())

const ENTITY_TYPES = [
	{ key: "host", label: "Host" },
	{ key: "user", label: "User" }
]

// ── the pane itself: what the run acts on, and where each block's decision shows ──

const ROWS = ref<string[]>([])
/**
 * DebuggerPanel's stand-in: the pane's `runs-on` and `inputs` slots, then one row per run node with the pane's
 * `row-after` slot under it.
 */
const DebuggerStub = defineComponent({
	name: "DebuggerPanel",
	props: { variant: String, editInputs: { type: Boolean, default: undefined } },
	setup: (p, { slots }) => () =>
		h("div", { "class": "dbg-stub", "data-variant": p.variant, "data-edit-inputs": String(p.editInputs) }, [
			slots["runs-on"]?.(),
			slots.inputs?.(),
			...ROWS.value.map(id => h("div", { "class": "row-stub", "data-row": id }, slots["row-after"]?.({ nodeId: id })))
		])
})
const HistoryStub = defineComponent({ name: "RunHistory", setup: () => () => h("button", { class: "history-stub" }) })
const DecisionsStub = defineComponent({
	name: "BlockDecisions",
	props: { node: { type: Object, required: true } },
	setup: p => () => h("div", { "class": "decisions-stub", "data-node": (p.node as { id: string }).id })
})
const InputsStub = defineComponent({ name: "RunInputsPanel", setup: () => () => h("div", { class: "inputs-stub" }) })
const OutcomeStub = defineComponent({ name: "RunOutcome", setup: () => () => h("div", { class: "outcome-stub" }) })

function paneCtx(over: Record<string, unknown> = {}) {
	return {
		nodes: ref<{ id: string; data: { def: { type: string }; result?: Record<string, unknown> } }[]>([]),
		runId: ref<string | null>(null),
		runStatus: ref<Record<string, unknown> | null>(null),
		runNodes: ref<{ node_id: string }[]>([]),
		running: ref(false),
		alertSummary: ref<{ alert_id: number; alert_name: string; customer_code: string } | null>(null),
		customerCode: ref(""),
		entities: reactive<Record<string, string>>({ host: "", user: "" }),
		ENTITY_TYPES,
		runInputsOpen: ref<boolean | null>(null),
		...over
	}
}

function renderPane(c: ReturnType<typeof paneCtx>) {
	ROWS.value = c.runNodes.value.map(r => r.node_id)
	return mount(RunPane, {
		global: {
			provide: { [BuilderKey]: c },
			stubs: { DebuggerPanel: DebuggerStub, BlockDecisions: DecisionsStub, RunInputsPanel: InputsStub, RunOutcome: OutcomeStub, RunHistory: HistoryStub }
		}
	})
}

const ALERT = { alert_id: 42, alert_name: "Suspicious logon", customer_code: "acme" }

describe("runPane: the alert the run acts on (DE-P1, RB-14)", () => {
	it("carries the alert id, its name, and a type=button that shows the run inputs", async () => {
		const c = paneCtx({ alertSummary: ref(ALERT) })
		const w = renderPane(c)
		const card = w.find("[data-test=\"run-inputs-line\"]")
		expect(card.exists()).toBe(true)
		expect(card.text()).toContain("Alert #42")
		expect(card.text()).toContain("Suspicious logon")
		expect(card.text()).toContain("customer acme")
		const toggle = w.find("[data-test=\"run-inputs-toggle\"]")
		expect(toggle.element.tagName).toBe("BUTTON")
		expect(toggle.attributes("type")).toBe("button")
		// named by its visible label (no aria-label replacing it)
		expect(toggle.attributes("aria-label")).toBeUndefined()
		expect(toggle.text()).toBe("Change")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		const inputs = w.find(".inputs-stub").element.parentElement as HTMLElement
		expect(toggle.attributes("aria-controls")).toBe(inputs.id)
		expect(inputs.style.display).toBe("none")
		expect(w.find(".dbg-stub").attributes("data-edit-inputs")).toBe("false")
		await toggle.trigger("click")
		expect(c.runInputsOpen.value).toBe(true)
		// the card stays where it is (the button under the pointer is the same one); the editor opens under it
		expect(w.find("[data-test=\"run-inputs-line\"]").exists()).toBe(true)
		expect(inputs.style.display).toBe("")
		expect(w.find(".dbg-stub").attributes("data-edit-inputs")).toBe("true")
		expect(w.find("[data-test=\"run-inputs-toggle\"]").element).toBe(toggle.element)
		expect(toggle.text()).toBe("Done")
		expect(toggle.attributes("aria-expanded")).toBe("true")
		await toggle.trigger("click")
		expect(c.runInputsOpen.value).toBe(false)
		expect(inputs.style.display).toBe("none")
	})

	it("says where the alert came from and its status in words, never the raw status code", () => {
		const w = renderPane(paneCtx({ alertSummary: ref({ ...ALERT, source: "wazuh", status: "PENDING_CUSTOMER" }) }))
		expect(w.find(".rb-run-card-meta").text()).toBe("customer acme · wazuh · Waiting on customer")
	})

	it("says how severe the alert is and since when: its opening, or only its last trigger when CoPilot didn't see it open", () => {
		const today = new Date()
		today.setHours(10, 31, 0, 0)
		const at = today.toISOString()
		const alert = { ...ALERT, severity: "High", opened_at: at as string | null, created: at }
		const w = renderPane(paneCtx({ alertSummary: ref(alert) }))
		expect(w.find("[data-test=\"run-alert-severity\"]").text()).toBe("High")
		expect(w.find("[data-test=\"run-alert-severity\"]").classes()).toContain("rbc-tag--err")
		expect(w.find("[data-test=\"run-alert-meta\"]").text()).toBe("customer acme")
		expect(w.find("[data-test=\"run-alert-when\"]").text()).toBe("Opened today 10:31")
		const old = renderPane(paneCtx({ alertSummary: ref({ ...alert, opened_at: null }) }))
		expect(old.find("[data-test=\"run-alert-when\"]").text()).toBe("Last seen today 10:31")
		// an older backend sends neither: nothing is claimed
		const bare = renderPane(paneCtx({ alertSummary: ref(ALERT) }))
		expect(bare.find("[data-test=\"run-alert-severity\"]").exists()).toBe(false)
		expect(bare.find("[data-test=\"run-alert-when\"]").exists()).toBe(false)
	})

	it("an alert without a name still shows its id and the button to its inputs", async () => {
		for (const name of ["", "   "]) {
			const c = paneCtx({ alertSummary: ref({ alert_id: 7, alert_name: name, customer_code: "acme" }) })
			const w = renderPane(c)
			expect(w.find("[data-test=\"run-inputs-line\"]").text()).toContain("Alert #7")
			const toggle = w.find("[data-test=\"run-inputs-toggle\"]")
			expect(toggle.text()).toBe("Change")
			await toggle.trigger("click")
			expect(c.runInputsOpen.value).toBe(true)
		}
	})

	it("with no alert and no run the inputs are open; the builder's showRunInputs opens them, a launch folds them", async () => {
		const c = paneCtx()
		const w = renderPane(c)
		const inputs = w.find(".inputs-stub").element.parentElement as HTMLElement
		// the card says there is no alert, and what to do about it
		expect(w.find("[data-test=\"run-inputs-line\"]").text()).toContain("No alert")
		expect(w.find("[data-test=\"run-inputs-toggle\"]").text()).toBe("Done")
		expect(inputs.style.display).toBe("")
		// launch() sets runInputsOpen false
		c.runInputsOpen.value = false
		await flushPromises()
		expect(w.find("[data-test=\"run-inputs-line\"]").text()).toContain("No alert")
		expect(inputs.style.display).toBe("none")
		// showRunInputs() sets it true
		c.runInputsOpen.value = true
		await flushPromises()
		expect(inputs.style.display).toBe("")
	})

	it("folded, the inputs that are set are listed read-only, each value whole; the editor replaces the list", async () => {
		const c = paneCtx({ alertSummary: ref(ALERT), entities: reactive({ host: "web-01", user: "" }) })
		const w = renderPane(c)
		const list = w.find("[data-test=\"run-inputs-list\"]")
		expect(list.text()).toContain("Inputs, read from the alert")
		expect(list.findAll(".rb-run-kv").map(r => r.text())).toEqual(["Hostweb-01", "Customeracme"])
		expect(list.text()).not.toContain("User")
		c.runInputsOpen.value = true
		await flushPromises()
		expect(w.find("[data-test=\"run-inputs-list\"]").exists()).toBe(false)
		// with no alert the values were typed here: the list doesn't claim the alert gave them
		const typed = renderPane(paneCtx({ runInputsOpen: ref(false), customerCode: ref("acme") }))
		expect(typed.find("[data-test=\"run-inputs-list\"]").text()).toContain("Inputs")
		expect(typed.find("[data-test=\"run-inputs-list\"]").text()).not.toContain("read from the alert")
	})

	it("a run on screen keeps the same card, with the inputs it was given as rows under it", () => {
		const c = paneCtx({
			alertSummary: ref(ALERT),
			entities: reactive({ host: "web-01", user: "" }),
			runId: ref("r1"),
			runStatus: ref({ run_id: "r1", status: "completed", nodes: [] })
		})
		const w = renderPane(c)
		const card = w.find("[data-test=\"run-inputs-line\"]")
		expect(card.text()).toContain("Alert #42")
		expect(card.text()).toContain("Suspicious logon")
		expect(card.findAll(".rb-run-kv").map(r => r.text())).toEqual(["Hostweb-01", "Customeracme"])
		// the customer is a row now: the line under the name doesn't say it again
		expect(card.find(".rb-run-card-meta").text()).not.toContain("acme")
		// the next run's read-only list and what it does give way to the run
		expect(w.find("[data-test=\"run-inputs-list\"]").exists()).toBe(false)
		expect(w.find("[data-test=\"run-inputs-toggle\"]").text()).toBe("Change")
	})
})

describe("runPane: a block's decision sits under its timeline row", () => {
	const node = (id: string, type: string, status?: string) => ({ id, data: { def: { type }, result: status ? { status } : undefined } })

	it("shows the decisions of a waiting block under its own row, and of none that needs no one", () => {
		const c = paneCtx({
			runId: ref("r1"),
			runStatus: ref({ run_id: "r1", status: "awaiting_approval", nodes: [] }),
			runNodes: ref([{ node_id: "ok1" }, { node_id: "q1" }, { node_id: "p1" }]),
			nodes: ref([node("ok1", "format", "ok"), node("q1", "velociraptor_quarantine", "awaiting_approval"), node("p1", "prompt", "awaiting_prompt"), node("new1", "format")])
		})
		const w = renderPane(c)
		expect(w.find(".dbg-stub").attributes("data-variant")).toBe("run")
		expect(w.find("[data-row=\"q1\"] .decisions-stub").attributes("data-node")).toBe("q1")
		expect(w.find("[data-row=\"p1\"] .decisions-stub").attributes("data-node")).toBe("p1")
		expect(w.find("[data-row=\"ok1\"] .decisions-stub").exists()).toBe(false)
		// each once: nothing repeated outside the rows
		expect(w.findAll(".decisions-stub")).toHaveLength(2)
	})

	it("a waiting block the timeline doesn't list yet still shows its decision", () => {
		const c = paneCtx({
			runId: ref("r1"),
			runStatus: ref({ run_id: "r1", status: "awaiting_approval", nodes: [] }),
			runNodes: ref([]),
			nodes: ref([node("q1", "velociraptor_quarantine", "awaiting_approval")])
		})
		const w = renderPane(c)
		const cards = w.findAll(".decisions-stub")
		expect(cards.map(d => d.attributes("data-node"))).toEqual(["q1"])
		expect(cards[0].element.closest(".row-stub")).toBeNull()
	})
})

// ── Launch, Dry run and Cancel run: DebuggerPanel's `run` half ──

function runCtx(over: Record<string, unknown> = {}) {
	return {
		runId: ref<string | null>("run-1"),
		runStatus: ref<Record<string, unknown> | null>({ run_id: "run-1", status: "awaiting_approval", dry_run: false }),
		runNodes: ref([]),
		nodeLabels: ref({}),
		typeLabels: ref({}),
		selectedId: ref(null),
		nodes: ref([{ id: "a" }]),
		entities: reactive({}),
		customerCode: ref(""),
		launchedAlertId: ref(null),
		runLog: ref([]),
		replayRunId: ref(null),
		replayFrom: ref(null),
		replayWiring: ref(true),
		history: ref([]),
		loadHistory: vi.fn(() => Promise.resolve()),
		openRun: vi.fn(),
		launch: vi.fn(),
		launchGuarded: vi.fn(),
		running: ref(false),
		testAgainstAlert: vi.fn(),
		selectLogBlock: vi.fn(),
		editAsNewPlaybook: vi.fn(),
		canCancelRun: ref(false),
		cancelRun: vi.fn(),
		deciding: ref<{ nodeId: string; kind: string } | null>(null),
		...over
	}
}

async function renderRun(c: ReturnType<typeof runCtx>) {
	const w = mount(DebuggerPanel, { props: { variant: "run" }, global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
	await flushPromises()
	return w
}

describe("runPane: Launch and Dry run", () => {
	it("launch is guarded: it asks exactly as a launch must, never a bare launch", async () => {
		const c = runCtx()
		const w = await renderRun(c)
		const launch = w.find("[data-test=\"run\"]")
		expect(launch.text()).toBe("Launch")
		expect(launch.attributes("type")).toBe("button")
		expect(launch.attributes("disabled")).toBeUndefined()
		await launch.trigger("click")
		expect(c.launchGuarded).toHaveBeenCalledTimes(1)
		expect(c.launch).not.toHaveBeenCalled()
		w.unmount()
	})

	it("dry run launches dry, without the launch gate", async () => {
		const c = runCtx()
		const w = await renderRun(c)
		const dry = w.find("[data-test=\"dry-run\"]")
		expect(dry.text()).toBe("Dry run")
		await dry.trigger("click")
		expect(c.launch).toHaveBeenCalledTimes(1)
		expect(c.launch).toHaveBeenCalledWith(true)
		expect(c.launchGuarded).not.toHaveBeenCalled()
		w.unmount()
	})

	it("both are off with no block, and while a launch is in flight", async () => {
		const empty = await renderRun(runCtx({ nodes: ref([]) }))
		expect(empty.find("[data-test=\"run\"]").attributes("disabled")).toBeDefined()
		expect(empty.find("[data-test=\"dry-run\"]").attributes("disabled")).toBeDefined()
		empty.unmount()
		const c = runCtx({ running: ref(true) })
		const busy = await renderRun(c)
		expect(busy.find("[data-test=\"run\"]").attributes("disabled")).toBeDefined()
		expect(busy.find("[data-test=\"dry-run\"]").attributes("disabled")).toBeDefined()
		busy.unmount()
	})
})

// D33: Cancel run shows only when the server says this analyst may cancel (can_cancel), and calls cancelRun.
describe("runPane: Cancel run (D33)", () => {
	it("renders only with canCancelRun true", async () => {
		const no = await renderRun(runCtx())
		expect(no.find("[data-test=\"cancel-run\"]").exists()).toBe(false)
		no.unmount()
		const yes = await renderRun(runCtx({ canCancelRun: ref(true) }))
		const cancel = yes.find("[data-test=\"cancel-run\"]")
		expect(cancel.exists()).toBe(true)
		expect(cancel.text()).toBe("Cancel run")
		// beside Launch, in the same row
		expect(cancel.element.parentElement).toBe(yes.find("[data-test=\"run\"]").element.parentElement)
		yes.unmount()
	})

	it("calls cancelRun, and is disabled while another decision is being sent", async () => {
		const c = runCtx({ canCancelRun: ref(true) })
		const w = await renderRun(c)
		const cancel = w.find("[data-test=\"cancel-run\"]")
		expect(cancel.attributes("disabled")).toBeUndefined()
		await cancel.trigger("click")
		expect(c.cancelRun).toHaveBeenCalledTimes(1)
		c.deciding.value = { nodeId: "", kind: "resume" }
		await flushPromises()
		expect(w.find("[data-test=\"cancel-run\"]").attributes("disabled")).toBeDefined()
		w.unmount()
	})
})

// ── the outcome: Post summary, and before a run what the playbook will do ──

const completed = { run_id: "run_abc", status: "completed", dry_run: false, ok_count: 2, node_count: 2, nodes: [] }

function outcomeCtx(over: Record<string, unknown> = {}) {
	return {
		running: ref(false),
		runProgress: ref(null),
		runStatus: ref<Record<string, unknown> | null>(completed),
		runId: ref<string | null>("run_abc"),
		runAlertId: ref<number | null>(null),
		summaryButton: ref("hidden"),
		summaryButtonLabel: ref("Post summary"),
		summaryPostedHint: ref(""),
		postingSummary: ref(false),
		postSummary: vi.fn(),
		chips: ref<{ key: string; tone: string; text: string; icon: string }[]>([]),
		...over
	}
}

function renderOutcome(c: ReturnType<typeof outcomeCtx>) {
	return mount(RunOutcome, { global: { provide: { [BuilderKey]: c } } })
}

function renderPart(c: ReturnType<typeof outcomeCtx>, part: "outcome" | "summary") {
	return mount(RunOutcome, { props: { part }, global: { provide: { [BuilderKey]: c } } })
}

function summaryButtons(w: ReturnType<typeof renderOutcome>) {
	return w.findAll("[data-test=\"post-summary\"]")
}

describe("runPane: Post summary (CF-5)", () => {
	it("offers Post summary when ready and reads who posted it, as text with the UTC time in its title, once posted", async () => {
		const c = outcomeCtx({ summaryButton: ref("ready"), summaryButtonLabel: ref("Post summary"), runAlertId: ref(17) })
		const ready = renderOutcome(c)
		const offer = summaryButtons(ready)
		expect(offer).toHaveLength(1)
		expect(offer[0].element.tagName).toBe("BUTTON")
		expect(offer[0].attributes("type")).toBe("button")
		expect(offer[0].text()).toBe("Post summary")
		expect(offer[0].attributes("disabled")).toBeUndefined()
		expect(offer[0].attributes("title")).toBe("Posts a customer-visible comment on alert #17")
		expect(ready.find("[data-testid=rb-summary-posted]").exists()).toBe(false)
		// postSummary is the only summary handler offered; it asks before a customer-visible comment is posted
		await offer[0].trigger("click")
		expect(c.postSummary).toHaveBeenCalledTimes(1)

		const posted = renderOutcome(
			outcomeCtx({
				summaryButton: ref("posted"),
				summaryButtonLabel: ref("Summary posted by alice at 2026-11-24 10:00:00.000"),
				summaryPostedHint: ref("Posted to alert #17 by alice at 2026-11-24T10:00:00.000Z"),
				runAlertId: ref(17)
			})
		)
		// No button at all once posted: nothing to click, and no tooltip claiming it would post a comment.
		expect(summaryButtons(posted)).toHaveLength(0)
		const done = posted.find("[data-testid=rb-summary-posted]")
		expect(done.exists()).toBe(true)
		expect(done.text()).toContain("Summary posted by alice at 2026-11-24 10:00:00.000")
		expect(done.attributes("title")).toBe("Posted to alert #17 by alice at 2026-11-24T10:00:00.000Z")
	})

	it("lets the posted text wrap: it is no nowrap button and carries no ellipsis", () => {
		const long = `Summary posted by ${"a.very.long.sso.username".repeat(4)}@example.com at 2026-11-24 10:00:00.000`
		const w = renderOutcome(outcomeCtx({ summaryButton: ref("posted"), summaryButtonLabel: ref(long), runAlertId: ref(17) }))
		const done = w.find("[data-testid=rb-summary-posted]")
		expect(done.element.tagName).not.toBe("BUTTON")
		expect(done.find("button").exists()).toBe(false)
		expect(done.classes()).toContain("rb-end-posted")
		expect(done.text()).toBe(long)
		const src = readFileSync(join(__dirname, "..", "RunOutcome.vue"), "utf-8")
		const at = src.indexOf("\n.rb-end-posted {")
		expect(at).toBeGreaterThan(-1)
		const block = src.slice(at, src.indexOf("\n}", at))
		expect(block).toContain("overflow-wrap: anywhere")
		expect(block).not.toMatch(/text-overflow|white-space:\s*nowrap/)
	})

	it("shows no summary button for a final run that gets none, or before a run", () => {
		const hidden = renderOutcome(outcomeCtx({ summaryButton: ref("hidden") }))
		expect(summaryButtons(hidden)).toHaveLength(0)
		expect(hidden.find("[data-testid=rb-summary-posted]").exists()).toBe(false)
		const none = renderOutcome(outcomeCtx({ runStatus: ref(null), runId: ref(null), summaryButton: ref("ready") }))
		expect(summaryButtons(none)).toHaveLength(0)
	})

	it("a run that will get a summary shows the button off until it ends, with what it waits for; a dry run and a run of no alert show none", async () => {
		const waiting = { ...completed, status: "awaiting_approval" }
		const c = outcomeCtx({ runStatus: ref(waiting), summaryButton: ref("hidden"), runAlertId: ref(17) })
		const w = renderOutcome(c)
		const off = summaryButtons(w)
		expect(off).toHaveLength(1)
		expect(off[0].attributes("disabled")).toBeDefined()
		// no tooltip claiming a click would post
		expect(off[0].attributes("title")).toBeUndefined()
		const note = w.find(".rb-end-sum-note")
		expect(note.text()).toBe("to alert #17, when the run ends")
		expect(off[0].attributes("aria-describedby")).toBe(note.attributes("id"))
		await off[0].trigger("click")
		expect(c.postSummary).not.toHaveBeenCalled()
		expect(summaryButtons(renderOutcome(outcomeCtx({ runStatus: ref({ ...waiting, dry_run: true }), summaryButton: ref("hidden"), runAlertId: ref(17) })))).toHaveLength(0)
		expect(summaryButtons(renderOutcome(outcomeCtx({ runStatus: ref(waiting), summaryButton: ref("hidden"), runAlertId: ref(null) })))).toHaveLength(0)
	})

	it("while it posts, the button waits and says so", () => {
		const w = renderOutcome(outcomeCtx({ summaryButton: ref("ready"), postingSummary: ref(true), runAlertId: ref(17) }))
		const b = summaryButtons(w)[0]
		expect(b.attributes("disabled")).toBeDefined()
		expect(b.attributes("aria-busy")).toBe("true")
		expect(w.find(".rb-end-sum-note").text()).toBe("Posting to alert #17")
	})

	it("the pane shows it in two parts: the outcome without the summary, and the summary alone as the pane's footer", () => {
		const ready = () => outcomeCtx({ summaryButton: ref("ready"), runAlertId: ref(17) })
		const outcome = renderPart(ready(), "outcome")
		expect(outcome.attributes("data-test")).toBe("run-outcome")
		expect(outcome.text()).toContain("2 of 2 succeeded")
		expect(summaryButtons(outcome)).toHaveLength(0)
		const foot = renderPart(ready(), "summary")
		expect(foot.attributes("data-test")).toBe("run-summary")
		expect(foot.classes()).toContain("rbc-pf")
		expect(summaryButtons(foot)).toHaveLength(1)
		expect(foot.text()).not.toContain("succeeded")
		// nothing to post, no footer at all (never an empty bar)
		const none = renderPart(outcomeCtx({ summaryButton: ref("hidden") }), "summary")
		expect(none.find("[data-test=\"run-summary\"]").exists()).toBe(false)
		expect(none.text()).toBe("")
		// before a run the summary part is nothing either
		expect(renderPart(outcomeCtx({ runStatus: ref(null), runId: ref(null) }), "summary").text()).toBe("")
	})
})

// D23 + D31: before a run, what the playbook will do, each chip in its tone (a close red, egress amber), in full.
describe("runPane: what this run does (D23, D31)", () => {
	it("renders a close in red and egress in amber", () => {
		const chips = ref([
			{ key: "closes-alert", tone: "error", text: "Closes the alert", icon: "carbon:close-outline" },
			{ key: "egress-indicators", tone: "warning", text: "Sends indicators to: VirusTotal, OpenCTI", icon: "carbon:data-share" }
		])
		const w = renderOutcome(outcomeCtx({ runStatus: ref(null), runId: ref(null), chips }))
		const all = w.findAll(".rb-end-chip")
		expect(all.map(c => c.text())).toEqual(["Closes the alert", "Sends indicators to: VirusTotal, OpenCTI"])
		expect(all[0].classes()).toContain("tone-error")
		expect(all[0].classes()).toContain("rbc-tag--err")
		expect(all[1].classes()).toContain("tone-warning")
		expect(all[1].classes()).toContain("rbc-tag--warn")
	})

	it("a change that needs approval reads as a caution (the warning tag), and with no block it says to add some", () => {
		const chips = ref([
			{ key: "blocks", tone: "muted", text: "4 blocks", icon: "carbon:flow" },
			{ key: "change", tone: "error", text: "1 needs approval", icon: "carbon:locked" }
		])
		const w = renderOutcome(outcomeCtx({ runStatus: ref(null), runId: ref(null), chips }))
		const all = w.findAll(".rb-end-chip")
		expect(all[1].classes()).toContain("rbc-tag--warn")
		expect(all[1].classes()).not.toContain("rbc-tag--err")
		// the muted figure carries no icon; a toned one does (never a colour alone)
		expect(all[0].find(".icon-stub").exists()).toBe(false)
		expect(all[1].find(".icon-stub").exists()).toBe(true)
		const none = renderOutcome(outcomeCtx({ runStatus: ref(null), runId: ref(null) }))
		expect(none.text()).toBe("Add some blocks to see what this playbook will do.")
	})
})
