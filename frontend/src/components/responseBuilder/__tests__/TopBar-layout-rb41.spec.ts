/**
 * RB-41: the top bar keeps the canvas tall on a short window. The bar is one row (back, the name, the two modes, the
 * mode's command, Approvals): the Issues chip sits with Save, never in the title, and the alert and blast-radius chips
 * are not in the bar at all (the Run pane and the Playbook tab show them), so there is no chip row. The notices show
 * the most severe one expanded under a 900px window (two from there) and fold the rest behind one "N more notices"
 * toggle that names each of them and lists them in full when opened; RunUnavailableNotice's live region stays mounted
 * first. The CSS caps are pinned on the source.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { afterEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { RUN_UNAVAILABLE_TEXT } from "../runState"
import TopBar from "../TopBar.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("naive-ui", () => ({
	NButton: defineComponent({
		name: "NButton",
		props: { disabled: Boolean, loading: Boolean, type: String, size: String },
		emits: ["click"],
		setup: (p, { slots, emit }) => () => h("button", { class: "n-button-stub", disabled: p.disabled, onClick: () => emit("click") }, slots.default?.())
	}),
	NInput: defineComponent({
		name: "NInput",
		props: { value: String, maxlength: Number, type: String, size: String, placeholder: String, bordered: Boolean, autosize: [Boolean, Object] },
		emits: ["update:value"],
		setup: (p, { emit }) => () =>
			h("input", { class: "n-input-stub", maxlength: p.maxlength, value: p.value, onInput: (e: Event) => emit("update:value", (e.target as HTMLInputElement).value) })
	}),
	NModal: defineComponent({
		name: "NModal",
		props: { show: Boolean },
		setup: (p, { slots }) => () => (p.show ? h("div", { class: "n-modal-stub" }, [slots.default?.(), slots.footer?.()]) : null)
	}),
	NSelect: defineComponent({
		name: "NSelect",
		props: { value: { type: String, default: null }, options: { type: Array, default: () => [] }, placeholder: String },
		emits: ["update:value"],
		setup: (p, { emit }) => () =>
			h("div", { class: "n-select-stub", "data-value": p.value ?? "<null>", "data-placeholder": p.placeholder ?? "" }, [
				...(p.options as { label: string; value: string }[]).map(o =>
					h("button", { class: "sel-opt", "data-value": o.value, onClick: () => emit("update:value", o.value) }, o.label)
				)
			])
	})
}))

function ctx(over: Record<string, unknown> = {}) {
	return {
		appsView: ref(false),
		approvalsView: ref(false),
		pageCovered: ref(false),
		libraryOpen: ref(false),
		closeLibrary: vi.fn(),
		mode: ref<"build" | "run">("build"),
		setMode: vi.fn(),
		showPlaybookTab: vi.fn(),
		approvalsQueue: { badge: ref(0), badgeMore: ref(false) },
		apps: { showEditor: vi.fn(), enterApps: vi.fn(), enterApprovals: vi.fn() },
		openLibrary: vi.fn(),
		nodes: ref([{ id: "a" }]),
		clearAll: vi.fn(),
		banners: ref([]),
		loadedKind: ref("saved"),
		sourceLabelText: ref("Saved"),
		pbName: ref("My playbook"),
		isDirty: ref(false),
		issues: ref<{ nodeId: string; name: string; kind: string; detail: string }[]>([]),
		issueCount: ref(0),
		saving: ref(false),
		saveOrSaveAs: vi.fn(),
		saveAsCopy: vi.fn(),
		saveAsOpen: ref(false),
		saveName: ref(""),
		// D36
		isSavedPlaybook: ref(true),
		isAdmin: ref(true),
		canUpdateInPlace: ref(true),
		scopeOptions: ref([{ label: "Shared (all customers)", value: "" }]),
		saveAsScope: ref<string | null>(null),
		pbStoredScope: ref<string | null>("acme"),
		pbCreatedBy: ref<string | null>("alice"),
		// D22
		issueCheckedClean: ref(false),
		issueCheckPartial: ref(false),
		...over
	}
}

const BAR_SRC = readFileSync(join(__dirname, "..", "TopBar.vue"), "utf-8")

function render(c: Record<string, unknown>) {
	return mount(TopBar, { global: { provide: { [BuilderKey]: c } } })
}

const awaiting = { run_id: "r1", status: "awaiting_approval", nodes: [{ node_id: "q1", node_type: "velociraptor_quarantine", status: "awaiting_approval" }] }
const SIM_RUN = "Simulated run: no endpoint was changed by this run, every change action said it was simulated"
const SIM_MODE = "Simulation mode: Velociraptor actions are simulated"
const ACTIONS = "CoPilot Actions couldn't be loaded"
const ARTIFACTS = "Velociraptor can't be reached"
/** Two notices of consequence and one that only informs. */
function severe() {
  return ref([
		{ kind: "simulate", text: SIM_MODE },
		{ kind: "actions", text: ACTIONS },
		{ kind: "artifacts", text: ARTIFACTS }
	])
}

function waitingSimulated(over: Record<string, unknown> = {}) {
	return ctx({
		runId: ref("r1"),
		runStatus: ref(awaiting),
		deciding: ref(null),
		lastPollAt: ref(Date.now()),
		banners: ref([
			{ kind: "simulate", text: SIM_MODE },
			{ kind: "simulated-run", text: SIM_RUN }
		]),
		...over
	})
}

const innerHeight = window.innerHeight
function setHeight(px: number) {
	Object.defineProperty(window, "innerHeight", { configurable: true, value: px })
	window.dispatchEvent(new Event("resize"))
}
afterEach(() => setHeight(innerHeight))

describe("topBar is one row (RB-41)", () => {
	it("puts the Issues chip with Save, never in the title; the alert and the blast chips are not in the bar", () => {
		const w = render(
			ctx({
				isDirty: ref(true),
				issueCount: ref(2),
				issues: ref([{ nodeId: "a", name: "A", kind: "error", detail: "missing input" }]),
				alertSummary: ref({ alert_id: 42, alert_name: "Suspicious logon", customer_code: "acme" }),
				chips: ref([
					{ key: "blocks", icon: "carbon:flow", text: "3 blocks", tone: "muted" },
					{ key: "egress-x", icon: "carbon:data-share", text: "Sends indicators to: VirusTotal, OpenCTI", tone: "warning" }
				])
			})
		)
		const actions = w.find(".rb-head-actions")
		expect(actions.find(".rb-issues-chip").exists()).toBe(true)
		// right before Save
		expect(actions.find(".rb-issues-chip").element.nextElementSibling?.getAttribute("data-testid")).toBe("rb-save")
		const title = w.find(".rb-head-left")
		expect(title.find(".rb-issues-chip").exists()).toBe(false)
		// the title keeps the name, the source chip and the dirty marker
		expect(title.find(".rb-name-input").exists()).toBe(true)
		expect(title.find(".rb-source-chip").exists()).toBe(true)
		expect(title.find(".rb-dirty").exists()).toBe(true)
		// what a run acts on and touches is said in the Run pane and the Playbook tab, not here
		expect(w.text()).not.toContain("Suspicious logon")
		expect(w.text()).not.toContain("#42")
		expect(w.text()).not.toContain("3 blocks")
		expect(w.text()).not.toContain("Sends indicators to")
	})

	it("has no chip row under the bar, with or without a chip: the notices follow the bar", () => {
		for (const c of [ctx(), ctx({ issueCount: ref(1), issues: ref([{ nodeId: "a", name: "A", kind: "error", detail: "missing input" }]) })]) {
			const w = render(c)
			expect(w.find("[data-testid=rb-subhead]").exists()).toBe(false)
			expect(Array.from(w.find(".rb-topbar").element.children).map(e => e.className.split(" ")[0])).toEqual(["rb-head", "rb-notices"])
		}
	})
})

describe("topBar notice stack (RB-41)", () => {
	it("a waiting simulated run takes one line, naming its three notices; Show opens them", async () => {
		setHeight(768)
		const w = render(waitingSimulated())
		await nextTick()
		const notices = w.find("[data-testid=rb-notices]")
		expect(notices.classes()).toContain("rb-notices--any")
		const toggle = w.find("[data-testid=rb-notices-toggle]")
		expect(toggle.find(".rb-notices-summary").text()).toBe("3 notices: Waiting for approval · Simulated run · Simulation mode")
		expect(toggle.find(".rb-notices-action").text()).toBe("Show")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		// the folded notices, in severity order after the toggle, each hidden and each named by aria-controls
		const folded = w.findAll("[data-rb-folded]")
		expect(folded.map(f => f.attributes("data-notice-key"))).toEqual(["waiting", "b-simulated-run", "b-simulate"])
		expect(toggle.attributes("aria-controls")).toBe(folded.map(f => f.attributes("id")).join(" "))
		for (const f of folded) expect((f.element as HTMLElement).style.display).toBe("none")
		const order = Array.from(notices.element.children).map(c => c.getAttribute("data-notice-key") ?? c.className)
		expect(order.indexOf("rb-notices-more")).toBeLessThan(order.indexOf("b-simulated-run"))
		expect(order.indexOf("rb-notices-more")).toBeLessThan(order.indexOf("waiting"))
		await toggle.trigger("click")
		expect(toggle.attributes("aria-expanded")).toBe("true")
		expect(toggle.find(".rb-notices-action").text()).toBe("Hide")
		for (const f of folded) expect((f.element as HTMLElement).style.display).toBe("")
		expect(w.find("[data-testid=rb-run-waiting-refresh]").exists()).toBe(true)
		expect(w.find(".rb-banner.k-simulated-run").text()).toBe(SIM_RUN)
		expect(w.find(".rb-banner.k-simulate").text()).toBe(SIM_MODE)
		await toggle.trigger("click")
		expect(toggle.attributes("aria-expanded")).toBe("false")
	})

	it("at 1000px: two notices expanded, one folded", async () => {
		setHeight(768)
		const w = render(ctx({ banners: severe() }))
		setHeight(1000)
		await nextTick()
		await nextTick()
		const notices = w.find("[data-testid=rb-notices]")
		const shown = notices.findAll(".rb-banner").filter(b => !b.element.closest("[data-rb-folded]"))
		expect(shown.map(b => b.text())).toEqual([ACTIONS, ARTIFACTS])
		expect(w.find("[data-testid=rb-notices-toggle] .rb-notices-summary").text()).toBe("1 more notice: Simulation mode")
	})

	it("a tall window with two notices or fewer folds nothing", async () => {
		setHeight(1000)
		const w = render(ctx({ banners: ref([{ kind: "simulate", text: SIM_MODE }]) }))
		await nextTick()
		expect(w.find("[data-testid=rb-notices-toggle]").exists()).toBe(false)
		expect(w.find(".rb-banner.k-simulate").text()).toBe(SIM_MODE)
	})

	it("no notice: the stack is empty and takes no room", () => {
		const w = render(ctx())
		const notices = w.find("[data-testid=rb-notices]")
		expect(notices.classes()).not.toContain("rb-notices--any")
		expect(notices.find(".rb-banner").exists()).toBe(false)
		expect(notices.find("[data-testid=rb-notices-toggle]").exists()).toBe(false)
	})

	it("keeps RunUnavailableNotice's live region mounted first; it takes the expanded place", async () => {
		setHeight(768)
		const w = render(waitingSimulated({ runUnavailableNotice: ref({ runId: "r1", lines: [RUN_UNAVAILABLE_TEXT] }), canCancelRun: ref(false) }))
		await nextTick()
		const notices = w.find("[data-testid=rb-notices]")
		expect(notices.element.firstElementChild?.getAttribute("data-testid")).toBe("rb-run-unavailable-live")
		expect(notices.find("[data-testid=rb-run-unavailable]").text()).toContain(RUN_UNAVAILABLE_TEXT)
		// no waiting banner for a run that can't be read; both simulation notices are folded
		expect(w.find("[data-testid=rb-run-waiting]").exists()).toBe(false)
		expect(w.find("[data-testid=rb-notices-toggle] .rb-notices-summary").text()).toBe("2 more notices: Simulated run · Simulation mode")
		// and with nothing else, the live region is still the first child (never remounted)
		const quiet = render(ctx())
		expect(quiet.find("[data-testid=rb-notices]").element.firstElementChild?.getAttribute("data-testid")).toBe("rb-run-unavailable-live")
	})

	it("closes the disclosure once nothing is folded any more", async () => {
		setHeight(768)
		const banners = ref<{ kind: string; text: string }[]>([
			{ kind: "simulate", text: SIM_MODE },
			{ kind: "simulated-run", text: SIM_RUN }
		])
		const runStatus = ref<Record<string, unknown>>(awaiting)
		const w = render(waitingSimulated({ banners, runStatus }))
		await nextTick()
		await w.find("[data-testid=rb-notices-toggle]").trigger("click")
		banners.value = []
		runStatus.value = { run_id: "r1", status: "completed", nodes: [] }
		await nextTick()
		await nextTick()
		expect(w.find("[data-testid=rb-notices-toggle]").exists()).toBe(false)
		banners.value = [
			{ kind: "simulate", text: SIM_MODE },
			{ kind: "simulated-run", text: SIM_RUN }
		]
		await nextTick()
		expect(w.find("[data-testid=rb-notices-toggle]").attributes("aria-expanded")).toBe("false")
	})

	it("a notice that folds keeps its element (never remounted), only hidden", async () => {
		setHeight(1000)
		const w = render(ctx({ banners: severe() }))
		await nextTick()
		const before = w.find("[data-notice-key=b-artifacts]").element
		expect(before.hasAttribute("data-rb-folded")).toBe(false)
		setHeight(768)
		await nextTick()
		await nextTick()
		const after = w.find("[data-notice-key=b-artifacts]").element
		expect(after).toBe(before)
		expect(after.getAttribute("data-rb-folded")).toBe("true")
		expect((after as HTMLElement).style.display).toBe("none")
	})

	it("opens the disclosure when the notice holding focus folds, so the focused control is never hidden", async () => {
		setHeight(1000)
		const w = mount(TopBar, { attachTo: document.body, global: { provide: { [BuilderKey]: ctx({ banners: severe() }) } } })
		await nextTick()
		const held = w.find("[data-notice-key=b-artifacts]").element as HTMLElement
		held.setAttribute("tabindex", "-1")
		held.focus()
		expect(document.activeElement).toBe(held)
		setHeight(768)
		await nextTick()
		await nextTick()
		expect(w.find("[data-testid=rb-notices-toggle]").attributes("aria-expanded")).toBe("true")
		expect(held.style.display).toBe("")
		expect(document.activeElement).toBe(held)
		w.unmount()
	})

	it("never folds a waiting run whose read failed: its alert stays seen and heard", async () => {
		setHeight(768)
		const w = render(
			waitingSimulated({
				waitReadFailed: ref(true),
				banners: ref([
					{ kind: "simulate", text: SIM_MODE },
					{ kind: "simulated-run-live", text: "Simulated run: a change action ran without saying so" }
				])
			})
		)
		await nextTick()
		const failed = w.find("[data-testid=rb-run-waiting-failed]")
		expect(failed.exists()).toBe(true)
		expect(failed.attributes("role")).toBe("alert")
		expect(failed.element.closest("[data-rb-folded]")).toBeNull()
		// the most severe banner is still expanded beside it; only simulation mode folds
		expect(w.find(".rb-banner.k-simulated-run-live").element.closest("[data-rb-folded]")).toBeNull()
		expect(w.find("[data-testid=rb-notices-toggle] .rb-notices-summary").text()).toBe("1 more notice: Simulation mode")
	})

	it("says the folded line in a polite live region, and tints it with the most severe folded notice", async () => {
		setHeight(768)
		const w = render(
			waitingSimulated({
				banners: ref([
					{ kind: "simulated-run-live", text: "Simulated run: a change action ran without saying so" },
					{ kind: "actions", text: ACTIONS }
				])
			})
		)
		await nextTick()
		const live = w.find("[data-testid=rb-notices-live]")
		expect(live.attributes("role")).toBe("status")
		expect(live.text()).toBe("2 more notices: Waiting for approval · CoPilot Actions unavailable")
		const toggle = w.find("[data-testid=rb-notices-toggle]")
		// the change that may have run is shown; the error-toned CoPilot Actions notice folds, so the line is drawn as an error
		expect(toggle.classes()).toContain("tone-error")
		expect(toggle.classes()).not.toContain("tone-warning")
		// always mounted, empty when nothing folds
		const quiet = render(ctx())
		expect(quiet.find("[data-testid=rb-notices-live]").text()).toBe("")
	})
})

describe("topBar title row (RB-41 review)", () => {
	it("the name takes at most two rows under a 900px window, four from there", async () => {
		setHeight(768)
		const w = render(ctx())
		await nextTick()
		const autosize = () => w.findComponent({ name: "NInput" }).props("autosize") as { minRows: number; maxRows: number }
		expect(autosize()).toEqual({ minRows: 1, maxRows: 2 })
		setHeight(1000)
		await nextTick()
		expect(autosize()).toEqual({ minRows: 1, maxRows: 4 })
	})

	it("the page's name, 'Playbooks', is the back button's label, shown in full", () => {
		const w = render(ctx())
		const back = w.find("[data-testid=rb-back-library]")
		expect(back.find(".rb-back-label").text()).toBe("Playbooks")
	})

	// The old bar kept "Playbooks" for screen readers when a narrow header hid it (rb-app-name--sr). It is the back
	// button's only label now: where a narrow bar hides it, the button must keep a name of its own.
	it("the name is kept for screen readers where a narrow bar hides it: the back button never loses its name", () => {
		const style = BAR_SRC.slice(BAR_SRC.indexOf("<style"))
		const hiddenOutright = /\.rb-back-label[^{}]*\{[^}]*display:\s*none/.test(style)
		const back = render(ctx()).find("[data-testid=rb-back-library]")
		const named = !!(back.attributes("aria-label") || back.attributes("aria-labelledby") || back.attributes("title"))
		expect(
			!hiddenOutright || named,
			"under 820px .rb-back-label is display: none and the button has no aria-label: an icon-only button with no accessible name"
		).toBe(true)
	})
})

describe("topBar caps (RB-41)", () => {
	const SRC = BAR_SRC

	it("the bar never takes more than the window less half its height, scrolling inside past that", () => {
		const at = SRC.indexOf("\n.rb-topbar {")
		const block = SRC.slice(at, SRC.indexOf("\n}", at))
		expect(block).toContain("max-height: max(112px, calc(100% - 50svh)); /* rb-cap:")
		expect(block).toContain("overflow-y: auto")
		expect(block).toContain("flex-direction: column")
	})

	it("the notices shrink first and scroll inside themselves", () => {
		const at = SRC.indexOf("\n.rb-notices {")
		const block = SRC.slice(at, SRC.indexOf("\n}", at))
		expect(block).toContain("flex: 0 1 auto")
		expect(block).toContain("min-height: 0")
		expect(block).toMatch(/max-height: 40svh; \/\* rb-cap:/)
		expect(block).toContain("overflow-y: auto")
	})

	it("the bar itself is one row: nothing in it stacks a second row over the canvas above 640px", () => {
		const style = SRC.slice(SRC.indexOf("<style"))
		const at = style.indexOf("\n.rb-head {")
		const block = style.slice(at, style.indexOf("\n}", at))
		expect(block).toContain("display: grid")
		expect(block).not.toContain("flex-wrap")
		// only a bar under 640px gives its commands a second row
		const narrow = style.indexOf("@container (max-width: 640px)")
		expect(narrow).toBeGreaterThan(-1)
		expect(style.slice(narrow, style.indexOf("\n}", narrow))).toMatch(/\.rb-head-actions \{[^}]*flex-wrap: wrap;/)
		expect(style.indexOf("grid-column: 1 / -1")).toBeGreaterThan(narrow)
	})
})
