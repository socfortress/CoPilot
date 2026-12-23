/**
 * RunExpanded: the run as a page of three columns. Left: the run, what it runs on, its progress, Cancel and History.
 * Middle: the steps in run order (a row opens its result in line and selects its block; a step waiting for a person
 * shows its decision without being opened) and the End with Post summary. Right: the flow map (a box jumps to its
 * step) and the selected step's details, inputs, JSON and log. Collapse closes the view.
 */
import type { VueWrapper } from "@vue/test-utils"
import { mount } from "@vue/test-utils"
import { afterEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { END_ID, START_ID } from "../graphView"
import RunExpanded from "../RunExpanded.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { "class": "icon-stub", "data-icon": p.name }) })
}))
vi.mock("../BlockDecisions.vue", () => ({
	default: defineComponent({ name: "BlockDecisions", props: { node: Object }, setup: p => () => h("div", { "class": "decisions-stub", "data-node": (p.node as { id: string }).id }) })
}))
vi.mock("../ResultViewer.vue", () => ({
	default: defineComponent({ name: "ResultViewer", props: { result: Object, nodeId: String, label: String, initialTab: String }, setup: p => () => h("div", { "class": "result-stub", "data-node": p.nodeId, "data-tab": p.initialTab }) })
}))
vi.mock("../DebuggerPanel.vue", () => ({
	default: defineComponent({ name: "DebuggerPanel", props: { variant: String }, setup: p => () => h("div", { "class": "log-stub", "data-variant": p.variant }) })
}))
vi.mock("../JsonTree.vue", () => ({
	default: defineComponent({ name: "JsonTree", props: { data: null, label: String, variant: String }, setup: p => () => h("div", { class: "json-stub" }, JSON.stringify(p.data)) })
}))
// the Run pane's own History (its button and its popover of past runs), mounted as it is
vi.mock("../RunHistory.vue", () => ({
	default: defineComponent({ name: "RunHistory", props: { count: { type: Boolean, default: true } }, setup: p => () => h("button", { "class": "history-stub", "data-count": String(p.count) }, "History") })
}))

function node(id: string, type: string, result: Record<string, unknown> | null, extra: Record<string, unknown> = {}) {
	return { id, type: "block", position: { x: 0, y: 0 }, data: { def: { type, label: type, risk: "read" }, bindings: {}, params: {}, result }, ...extra }
}

function ctx(over: Record<string, unknown> = {}) {
	const nodes = ref([
		node(
			"a",
			"velociraptor_collect",
			{
				node_id: "a",
				node_type: "velociraptor_collect",
				status: "ok",
				summary: "3 rows",
				started_at: "2026-12-21T10:42:02Z",
				finished_at: "2026-12-21T10:42:14Z",
				data: { artifact: "Windows.System.Pslist", rows: [1, 2, 3] }
			},
			{ position: { x: 0, y: 200 } }
		),
		node("b", "velociraptor_quarantine", { node_id: "b", node_type: "velociraptor_quarantine", status: "awaiting_approval", summary: "", started_at: "2026-12-21T10:42:01Z", approval_expires_in_seconds: 54 * 60 }),
		node("c", "create_case", null, { position: { x: 0, y: 400 } })
	])
	return {
		ENTITY_TYPES: [
			{ key: "host", label: "Host" },
			{ key: "user", label: "User" }
		],
		nodes,
		// the server's rows come in no order of their own: the steps go by when each block started
		runOrderIds: ref(["c", "a", "b"]),
		editorCovered: ref(false),
		nodeLabels: ref({ a: "Collect process list", b: "Quarantine host" }),
		selectedId: ref<string | null>(null),
		runExpanded: ref(true),
		runId: ref<string | null>("f0658f954180426f85531f84c8631fc0"),
		runStatus: ref<Record<string, unknown> | null>({
			run_id: "f0658f954180426f85531f84c8631fc0",
			status: "awaiting_approval",
			dry_run: false,
			ok_count: 1,
			node_count: 3,
			nodes: [],
			created_by: "demo_admin",
			created_at: "2026-12-21T10:42:00Z",
			customer_code: "acme",
			alert_id: 5,
			entities: { host: "WIN-ACME-01", user: "" }
		}),
		runAlertId: ref<number | null>(5),
		running: ref(false),
		runProgress: ref(null),
		alertSummary: ref({ alert_id: 5, alert_name: "Suspicious PowerShell", source: "wazuh", customer_code: "acme", status: "PENDING_CUSTOMER", dropped_iocs: 0 }),
		customerCode: ref("acme"),
		entities: reactive<Record<string, string>>({ host: "edited-since", user: "" }),
		lastPollAt: ref(Date.now()),
		canCancelRun: ref(false),
		cancelRun: vi.fn(),
		deciding: ref(null),
		summaryState: ref({ runId: "f0658f954180426f85531f84c8631fc0", runAlertId: 5, runCustomer: "acme", builderAlertId: 5, running: false, dryRun: false, runStatus: "awaiting_approval", inFlight: 0, posted: null }),
		summaryButton: ref("hidden"),
		summaryButtonLabel: ref("Post summary"),
		summaryPostedHint: ref(""),
		postingSummary: ref(false),
		postSummary: vi.fn(),
		runUnavailableNotice: ref(null),
		// the flow map's graph
		flowNodes: ref([{ id: START_ID, position: { x: 80, y: 0 } }, ...nodes.value, { id: END_ID, position: { x: 80, y: 600 } }]),
		flowEdges: ref([
			{ id: "e1", source: "b", target: "a" },
			{ id: "e2", source: "a", target: "c" }
		]),
		edgeRunStates: ref<Record<string, string | null>>({ e1: "taken", e2: null }),
		layoutDirection: ref("TB"),
		// the selected step's details
		runNodes: ref([]),
		replayRunId: ref(null),
		...over
	}
}

// the whole page mounts (three columns, the map, the details): slow on a busy machine
vi.setConfig({ testTimeout: 30_000 })

const mounted: VueWrapper[] = []
function render(c: Record<string, unknown>) {
	const w = mount(RunExpanded, { global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
	mounted.push(w)
	return w
}
afterEach(() => {
	for (const w of mounted.splice(0)) w.unmount()
})

describe("runExpanded: the steps", () => {
	it("lists the run's blocks as steps in run order, named as the canvas names them", () => {
		const w = render(ctx())
		const names = w.findAll(".rb-runx-name").map(n => n.text())
		expect(names).toEqual(["Quarantine host", "Collect process list", "create_case"])
		expect(w.findAll(".rb-runx-num").map(n => n.text())).toEqual(["1", "2", "3"])
	})

	it("says each step's state in the shared words with its icon, its time, and a block that has not run", () => {
		const w = render(ctx())
		const a = w.find('[data-test="runx-row-a"]')
		expect(a.find(".rb-runx-state").text()).toBe("OK")
		expect(a.find(".rb-runx-state .icon-stub").attributes("data-icon")).toBe("carbon:checkmark-filled")
		expect(a.find(".rb-runx-state").classes()).toContain("rbc-tag--ok")
		expect(a.find(".rb-runx-dur").text()).toContain("12")
		expect(w.find('[data-test="runx-row-b"] .rb-runx-state').text()).toBe("Awaiting approval")
		expect(w.find('[data-test="runx-row-c"]').text()).toContain("Not started")
	})

	it("says what a step did under its name: its summary, its error in the error tone, when its approval expires", () => {
		const c = ctx()
		c.nodes.value[2].data.result = { node_id: "c", node_type: "create_case", status: "error", summary: "", error: "Wazuh Indexer is not configured" } as never
		const w = render(c)
		expect(w.find('[data-test="runx-row-a"] .rb-runx-sub').text()).toBe("3 rows")
		const err = w.find('[data-test="runx-row-c"] .rb-runx-sub')
		expect(err.text()).toBe("Wazuh Indexer is not configured")
		expect(err.classes()).toContain("tone-error")
		const wait = w.find('[data-test="runx-row-b"] .rb-runx-sub')
		expect(wait.text()).toBe("Expires in 54 min")
		// the exact time is its tooltip (the decision strip under it leaves its own expiry out)
		expect(wait.attributes("title")).toMatch(/^Expires at \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} · UTC /)
		expect(err.attributes("title")).toBeUndefined()
		expect(wait.classes()).toContain("tone-warning")
	})

	it("shows a waiting step's decision without the step being opened", () => {
		const w = render(ctx())
		const decisions = w.findAll(".decisions-stub")
		expect(decisions).toHaveLength(1)
		expect(decisions[0].attributes("data-node")).toBe("b")
		expect(w.find(".result-stub").exists()).toBe(false)
	})

	it("a row opens the step's result in line and selects its block; a second click closes it", async () => {
		const c = ctx()
		const w = render(c)
		const row = w.find('[data-test="runx-row-a"]')
		expect(row.attributes("aria-expanded")).toBe("false")
		await row.trigger("click")
		expect(row.attributes("aria-expanded")).toBe("true")
		expect(w.find(".result-stub").attributes("data-node")).toBe("a")
		expect(c.selectedId.value).toBe("a")
		await row.trigger("click")
		expect(w.find(".result-stub").exists()).toBe(false)
	})

	it("a step that ran opens on its rows, a failed one on its summary, where its error is", async () => {
		const c = ctx({ selectedId: ref<string | null>("a") })
		expect(render(c).find(".result-stub").attributes("data-tab")).toBe("table")
		c.nodes.value[0].data.result = { node_id: "a", node_type: "velociraptor_collect", status: "error", error: "no answer" } as never
		expect(render(c).find(".result-stub").attributes("data-tab")).toBe("summary")
	})

	it("a block that has not run says so when opened", async () => {
		const w = render(ctx())
		await w.find('[data-test="runx-row-c"]').trigger("click")
		expect(w.find(".rb-runx-detail").text()).toContain("No result yet: this block has not run.")
	})

	it("starts with the selected block's step open, and opens the step of a block selected elsewhere", async () => {
		const c = ctx({ selectedId: ref<string | null>("a") })
		const w = render(c)
		expect(w.find('[data-test="runx-row-a"]').attributes("aria-expanded")).toBe("true")
		;(c.selectedId as { value: string | null }).value = "c"
		await nextTick()
		expect(w.find('[data-test="runx-row-c"]').attributes("aria-expanded")).toBe("true")
	})

	it("a waiting step opens by its row alone: its strip already says what there is to know", async () => {
		const c = ctx({ selectedId: ref<string | null>("b") })
		const w = render(c)
		const row = w.find('[data-test="runx-row-b"]')
		expect(row.attributes("aria-expanded")).toBe("false")
		expect(w.findAll(".rb-runx-step")[0].classes()).toContain("is-sel")
		await w.find('[data-test="fmap-b"]').trigger("click")
		expect(row.attributes("aria-expanded")).toBe("false")
		// nobody has run it yet
		expect(w.findAll(".rb-sdet-kv dt").map(d => d.text())).not.toContain("Ran as")
		expect(w.findAll(".rb-sdet-kv dt").map(d => d.text())).not.toContain("Output")
		await row.trigger("click")
		expect(row.attributes("aria-expanded")).toBe("true")
	})

	it("steps back a block the run has not reached, listed as pending or without a result", () => {
		const c = ctx()
		c.nodes.value[0].data.result = { node_id: "a", node_type: "velociraptor_collect", status: "pending" } as never
		const w = render(c)
		expect(w.find('[data-test="runx-row-a"]').element.parentElement?.classList.contains("is-pending")).toBe(true)
		expect(w.find('[data-test="runx-row-c"]').element.parentElement?.classList.contains("is-pending")).toBe(true)
		expect(w.find('[data-test="runx-row-b"]').element.parentElement?.classList.contains("is-pending")).toBe(false)
	})

	it("says nothing has run when the run lists no block", () => {
		const w = render(ctx({ nodes: ref([]), runOrderIds: ref([]) }))
		expect(w.text()).toContain("Nothing has run yet.")
		expect(w.find('[data-test="runx-count"]').exists()).toBe(false)
		expect(w.find('[data-test="runx-end"]').exists()).toBe(false)
	})
})

describe("runExpanded: the run's column", () => {
	it("names the run by a short id and its launch time, with the whole id as a row", () => {
		const w = render(ctx())
		const title = w.find(".rb-runx-title")
		expect(title.text()).toContain("Run #f0658f")
		expect(title.attributes("title")).toBe("Run f0658f954180426f85531f84c8631fc0")
		// the time of day for a run of today, else its date too
		expect(title.find(".rb-runx-title-time").text()).toMatch(/^· (\d{4}-\d{2}-\d{2} )?\d{2}:\d{2}$/)
		expect(w.find(".rb-runx-facts").text()).toContain("f0658f954180426f85531f84c8631fc0")
	})

	it("says New run before a run exists", () => {
		const w = render(ctx({ runId: ref(null), runStatus: ref(null), runAlertId: ref(null) }))
		expect(w.find(".rb-runx-title").text()).toBe("New run")
	})

	it("shows what the run acts on: the alert, and the run's own inputs (never an input edited since)", () => {
		const w = render(ctx())
		const on = w.find('[data-test="runx-on"]')
		expect(on.text()).toContain("Alert #5")
		expect(on.text()).toContain("Suspicious PowerShell")
		expect(on.text()).toContain("wazuh · Waiting on customer")
		const facts = w.findAll(".rb-runx-fact").map(f => `${f.find("dt").text()} ${f.find("dd").text()}`)
		expect(facts).toContain("Host WIN-ACME-01")
		expect(facts).toContain("Customer acme")
		expect(facts).toContain("Launched by demo_admin")
		// an input without a value is left out
		expect(facts.some(f => f.startsWith("User"))).toBe(false)
		expect(w.text()).not.toContain("edited-since")
	})

	it("says No alert for a run on none", () => {
		const w = render(ctx({ runAlertId: ref(null), alertSummary: ref(null), runStatus: ref({ status: "completed", dry_run: true, ok_count: 0, node_count: 3, nodes: [] }) }))
		expect(w.find('[data-test="runx-on"]').text()).toBe("No alert")
	})

	it("counts the settled steps and names each group of states in words beside the bar", () => {
		const w = render(ctx())
		// a (ok) is settled; b is waiting; c has not run
		expect(w.find('[data-test="runx-count"]').text()).toBe("1 of 3 steps")
		const legend = w.findAll('[data-test="runx-legend"] li').map(l => l.text())
		expect(legend).toEqual(["1 succeeded", "1 waiting"])
		const segments = w.findAll(".rb-runx-bar i").map(i => i.classes()[0])
		expect(segments).toEqual(["is-ok", "is-waiting", "is-idle"])
		expect(w.find(".rb-runx-bar").attributes("aria-hidden")).toBe("true")
	})

	it("offers Cancel run only when the server lets this analyst cancel the run", async () => {
		const c = ctx()
		const w = render(c)
		expect(w.find('[data-test="runx-cancel"]').exists()).toBe(false)
		c.canCancelRun.value = true
		await nextTick()
		await w.find('[data-test="runx-cancel"]').trigger("click")
		expect(c.cancelRun).toHaveBeenCalledTimes(1)
	})

	it("offers the run history from its footer: the Run pane's own History", () => {
		const w = render(ctx())
		const history = w.find(".rb-runx-side--l .rbc-pf .history-stub")
		expect(history.exists()).toBe(true)
		// no count on the button: the footer is tight beside Cancel run
		expect(history.attributes("data-count")).toBe("false")
	})

	it("collapse closes the view", async () => {
		const c = ctx()
		const w = render(c)
		await w.find('[data-test="runx-collapse"]').trigger("click")
		expect(c.runExpanded.value).toBe(false)
	})
})

describe("runExpanded: opening and closing by keyboard", () => {
	/** The editor around the page: the Run pane's expand button behind it, inert while the page is open. */
	function renderInEditor(c: ReturnType<typeof ctx>) {
		const Editor = defineComponent({
			setup: () => () =>
				h("div", { class: "rb" }, [
					h("div", { inert: c.runExpanded.value || undefined }, [h("button", { "data-test": "run-expand" }, "Expand")]),
					h("button", { class: "outside" }, "Outside"),
					h("input", { class: "field" }),
					c.runExpanded.value ? h(RunExpanded) : null
				])
		})
		const w = mount(Editor, { global: { provide: { [BuilderKey as symbol]: c } }, attachTo: document.body })
		mounted.push(w)
		return w
	}
	const esc = (el: Element = document.activeElement ?? document.body) => {
		const e = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })
		el.dispatchEvent(e)
		return e
	}

	it("moves focus to Collapse as it opens and back to the expand button as it closes", async () => {
		const c = ctx({ runExpanded: ref(false) })
		const w = renderInEditor(c)
		;(w.find("[data-test=run-expand]").element as HTMLElement).focus()
		c.runExpanded.value = true
		await nextTick()
		expect(document.activeElement).toBe(w.find('[data-test="runx-collapse"]').element)
		await w.find('[data-test="runx-collapse"]').trigger("click")
		await nextTick()
		expect(document.activeElement).toBe(w.find("[data-test=run-expand]").element)
	})

	it("leaves focus where the analyst put it: outside the page it is never moved", async () => {
		const c = ctx()
		const w = renderInEditor(c)
		;(w.find(".outside").element as HTMLElement).focus()
		c.runExpanded.value = false
		await nextTick()
		await nextTick()
		expect(document.activeElement).toBe(w.find(".outside").element)
	})

	it("esc closes it, and the editor's own Esc never acts on the same key", async () => {
		const c = ctx()
		renderInEditor(c)
		const e = esc()
		expect(c.runExpanded.value).toBe(false)
		expect(e.defaultPrevented).toBe(true)
	})

	it("esc is left to what is open over it, to a control elsewhere and to the approvals panel", async () => {
		const c = ctx()
		const w = renderInEditor(c)
		const modal = document.createElement("div")
		modal.className = "n-modal"
		document.body.append(modal)
		esc()
		expect(c.runExpanded.value).toBe(true)
		modal.remove()
		esc(w.find(".field").element)
		;(w.find(".outside").element as HTMLElement).focus()
		esc()
		expect(c.runExpanded.value).toBe(true)
		;(w.find('[data-test="runx-collapse"]').element as HTMLElement).focus()
		c.editorCovered.value = true
		esc()
		expect(c.runExpanded.value).toBe(true)
		c.editorCovered.value = false
		esc()
		expect(c.runExpanded.value).toBe(false)
	})
})

describe("runExpanded: the End", () => {
	it("closes the list with the run's outcome, numbered after the last step", () => {
		const w = render(ctx())
		const end = w.find('[data-test="runx-end"]')
		expect(end.find(".rbc-stepn").text()).toBe("4")
		expect(end.find(".rb-runx-endname").text()).toBe("End")
		expect(end.find('[data-test="runx-outcome"]').text()).toBe("Awaiting approval")
		expect(end.classes()).toContain("is-pending")
	})

	it("says a run in flight by its progress", () => {
		const w = render(ctx({ running: ref(true), runProgress: ref({ done: 1, total: 3 }) }))
		expect(w.find('[data-test="runx-outcome"]').text()).toBe("Running · 1 of 3 done")
	})

	it("a real run on an alert that has not ended shows Post summary, disabled, saying when it opens", () => {
		const w = render(ctx())
		const btn = w.find('[data-test="runx-post-summary"]')
		expect(btn.text()).toBe("Post summary to the alert")
		expect(btn.attributes("disabled")).toBeDefined()
		expect(btn.attributes("title")).toBe("Available when the run has ended")
	})

	it("posts the summary once the run has ended", async () => {
		const c = ctx({ summaryButton: ref("ready") })
		;(c.runStatus.value as Record<string, unknown>).status = "completed"
		const w = render(c)
		const btn = w.find('[data-test="runx-post-summary"]')
		expect(btn.attributes("disabled")).toBeUndefined()
		expect(btn.attributes("title")).toBe("Posts a customer-visible comment on alert #5")
		expect(w.find('[data-test="runx-end"]').classes()).not.toContain("is-pending")
		await btn.trigger("click")
		expect(c.postSummary).toHaveBeenCalledTimes(1)
	})

	it("says who posted the summary once it is posted, and offers no second post", () => {
		const w = render(ctx({ summaryButton: ref("posted"), summaryButtonLabel: ref("Summary posted by alice at 2026-12-21 11:00:00"), summaryPostedHint: ref("Posted to alert #5 by alice") }))
		const posted = w.find('[data-test="runx-summary-posted"]')
		expect(posted.text()).toBe("Summary posted by alice at 2026-12-21 11:00:00")
		expect(posted.attributes("title")).toBe("Posted to alert #5 by alice")
		expect(w.find('[data-test="runx-post-summary"]').exists()).toBe(false)
	})

	it("offers no summary for a dry run, a run without an alert, or a run the analyst can no longer read", () => {
		const dry = ctx()
		dry.summaryState.value = { ...dry.summaryState.value, dryRun: true }
		expect(render(dry).find('[data-test="runx-post-summary"]').exists()).toBe(false)
		const noAlert = ctx()
		noAlert.summaryState.value = { ...noAlert.summaryState.value, runAlertId: null as never }
		expect(render(noAlert).find('[data-test="runx-post-summary"]').exists()).toBe(false)
		const gone = ctx({ runUnavailableNotice: ref({ lines: ["gone"] }) })
		expect(render(gone).find('[data-test="runx-post-summary"]').exists()).toBe(false)
	})
})

describe("runExpanded: the flow map", () => {
	it("draws every step as a button named by its block, its step and its state", () => {
		const w = render(ctx())
		const map = w.find('[data-test="flow-map"]')
		const boxes = map.findAll(".rb-fmap-box")
		// in run order, as the list
		expect(boxes.map(b => b.attributes("aria-label"))).toEqual([
			"Quarantine host, step 1, Awaiting approval",
			"Collect process list, step 2, OK",
			"create_case, step 3, Not started"
		])
		expect(boxes.map(b => b.element.tagName)).toEqual(["BUTTON", "BUTTON", "BUTTON"])
		// the state is the box's class and its icon, never a colour alone
		expect(boxes[0].classes()).toContain("is-waiting")
		expect(boxes[0].find(".icon-stub").attributes("data-icon")).toBe("carbon:locked")
		expect(boxes[1].classes()).toContain("is-ok")
		expect(boxes[2].classes()).toContain("is-idle")
		expect(boxes.map(b => b.find(".rb-fmap-n").text())).toEqual(["1", "2", "3"])
	})

	it("draws the flow's edges, a taken one marked", () => {
		const w = render(ctx())
		const paths = w.findAll(".rb-fmap-edges path")
		expect(paths).toHaveLength(2)
		expect(paths[0].classes()).toContain("is-taken")
		expect(paths[1].classes()).not.toContain("is-taken")
	})

	it("draws the lines from Start and to End as the others: by the block they join, stepped back until reached", () => {
		const c = ctx()
		c.flowEdges.value = [{ id: "s1", source: START_ID, target: "b" }, ...c.flowEdges.value, { id: "s2", source: "c", target: END_ID }]
		const w = render(c)
		const classes = () => w.findAll(".rb-fmap-edges path").map(p => p.classes())
		// Start's block began: taken; e2 and the last block are not reached yet
		expect(classes()).toEqual([["is-taken"], ["is-taken"], ["is-idle"], ["is-idle"]])
	})

	it("a dry run takes no path: its lines stay as drawn", () => {
		const c = ctx({ edgeRunStates: ref({}) })
		c.runStatus.value = { ...c.runStatus.value, dry_run: true }
		c.flowEdges.value = [{ id: "s1", source: START_ID, target: "b" }, ...c.flowEdges.value]
		expect(render(c).findAll(".rb-fmap-edges path").map(p => p.classes())).toEqual([[], [], []])
	})

	it("leaves a data link out: it is no path of the run", () => {
		const c = ctx()
		c.flowEdges.value = [...c.flowEdges.value, { id: "derived:b->c", source: "b", target: "c" }]
		expect(render(c).findAll(".rb-fmap-edges path")).toHaveLength(2)
	})

	it("hovering a box opens a card with what its number stands for; leaving it, or a click, closes it", async () => {
		vi.useFakeTimers()
		try {
			const w = render(ctx())
			const card = () => document.body.querySelector('[data-test="fmap-pop"]')
			const box = w.find('[data-test="fmap-a"]')
			// the card says it all: no browser tooltip on top of it, and the button keeps its accessible name
			expect(box.attributes("title")).toBeUndefined()
			expect(box.attributes("aria-label")).toContain("Collect process list, step 2")
			await box.trigger("mouseenter")
			expect(card()).toBeNull()
			await vi.advanceTimersByTimeAsync(150)
			expect(card()?.textContent).toContain("Collect process list")
			expect(card()?.textContent).toContain("Step 2")
			expect(card()?.textContent).toContain("3 rows")
			await box.trigger("mouseleave")
			await vi.advanceTimersByTimeAsync(600)
			expect(card()).toBeNull()
			await box.trigger("mouseenter")
			await vi.advanceTimersByTimeAsync(150)
			expect(card()).not.toBeNull()
			await box.trigger("click")
			await vi.advanceTimersByTimeAsync(600)
			expect(card()).toBeNull()
		} finally {
			vi.useRealTimers()
		}
	})

	it("a box selects its step, opens it, and is marked as the current one", async () => {
		const c = ctx()
		const w = render(c)
		const box = w.find('[data-test="fmap-a"]')
		expect(box.attributes("aria-current")).toBeUndefined()
		await box.trigger("click")
		await nextTick()
		expect(c.selectedId.value).toBe("a")
		expect(w.find('[data-test="runx-row-a"]').attributes("aria-expanded")).toBe("true")
		expect(w.find('[data-test="fmap-a"]').attributes("aria-current")).toBe("step")
		expect(w.find('[data-test="fmap-a"]').classes()).toContain("is-sel")
	})

	it("the End jumps to the End card without selecting a block", async () => {
		const c = ctx()
		const w = render(c)
		await w.find('[data-test="fmap-end"]').trigger("click")
		expect(c.selectedId.value).toBe(null)
		expect(w.find('[data-test="fmap-start"]').element.tagName).toBe("SPAN")
	})
})

describe("runExpanded: the selected step's details", () => {
	it("asks for a step while none is selected", () => {
		const w = render(ctx())
		expect(w.find('[data-test="runx-tab-details"]').text()).toBe("Details")
		expect(w.find('[data-test="runx-panel"]').text()).toContain("Select a step")
	})

	it("details says what the block ran, who it ran as, how far its output is trusted and how long it took", () => {
		const w = render(ctx({ selectedId: ref<string | null>("a") }))
		expect(w.find('[data-test="runx-tab-details"]').text()).toBe("Step 2 · details")
		expect(w.find('[data-test="runx-tab-details"]').attributes("aria-selected")).toBe("true")
		const rows = Object.fromEntries(w.findAll(".rb-sdet-kv").map(r => [r.find("dt").text(), r.find("dd").text()]))
		expect(rows.State).toBe("OK")
		expect(rows["Ran as"]).toBe("demo_admin")
		expect(rows.Block).toBe("velociraptor_collect")
		expect(rows.Artifact).toBe("Windows.System.Pslist")
		expect(rows.Output).toBe("fetched, untrusted")
		expect(rows.Duration).toContain("12")
		expect(rows.Started).toBeTruthy()
		expect(rows.Finished).toBeTruthy()
	})

	it("an approved change ran as its approver", () => {
		const c = ctx({ selectedId: ref<string | null>("b") })
		c.nodes.value[1].data.result = { node_id: "b", node_type: "velociraptor_quarantine", status: "ok", summary: "", decided_by: "approver_bob", started_at: "2026-12-21T10:43:00Z", finished_at: "2026-12-21T10:43:05Z" } as never
		const w = render(c)
		const rows = Object.fromEntries(w.findAll(".rb-sdet-kv").map(r => [r.find("dt").text(), r.find("dd").text()]))
		expect(rows["Ran as"]).toBe("approver_bob")
	})

	it("inputs lists what the run recorded the block ran with, and where each value came from", async () => {
		const c = ctx({ selectedId: ref<string | null>("a") })
		Object.assign(c.nodes.value[0].data.result as Record<string, unknown>, {
			resolved_inputs: { hostname: "WIN-ACME-01" },
			input_sources: { hostname: { kind: "entity", entity_type: "host" } }
		})
		const w = render(c)
		await w.find('[data-test="runx-tab-inputs"]').trigger("click")
		const panel = w.find('[data-test="runx-panel"]')
		expect(panel.text()).toContain("hostname")
		expect(panel.text()).toContain("WIN-ACME-01")
		expect(panel.text()).toContain("Alert entity: host")
		expect(panel.find(".rb-sdet-note").exists()).toBe(false)
	})

	it("inputs of a block the run recorded none for are its bindings as they resolve now, said as such", async () => {
		const c = ctx({ selectedId: ref<string | null>("c") })
		c.nodes.value[2].data.bindings = { title: "Suspicious PowerShell" } as never
		const w = render(c)
		await w.find('[data-test="runx-tab-inputs"]').trigger("click")
		const panel = w.find('[data-test="runx-panel"]')
		expect(panel.text()).toContain("title")
		expect(panel.text()).toContain("Suspicious PowerShell")
		expect(panel.find(".rb-sdet-note").text()).toContain("Not run yet")
	})

	it("jSON shows the block's output, or says there is none yet", async () => {
		const c = ctx({ selectedId: ref<string | null>("a") })
		const w = render(c)
		await w.find('[data-test="runx-tab-json"]').trigger("click")
		expect(w.find(".json-stub").text()).toContain("Windows.System.Pslist")
		c.selectedId.value = "c"
		await nextTick()
		expect(w.find(".json-stub").exists()).toBe(false)
		expect(w.find('[data-test="runx-panel"]').text()).toContain("No result yet: this block has not run.")
	})

	it("log is the run log held to the selected block", async () => {
		const w = render(ctx({ selectedId: ref<string | null>("a") }))
		await w.find('[data-test="runx-tab-log"]').trigger("click")
		expect(w.find(".log-stub").attributes("data-variant")).toBe("logs")
		expect(w.find('[data-test="runx-tab-log"]').attributes("aria-selected")).toBe("true")
	})
})
