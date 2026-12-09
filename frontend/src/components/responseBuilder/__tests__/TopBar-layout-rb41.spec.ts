/**
 * RB-41: the top bar keeps the canvas tall on a short window. The Issues, alert and blast-radius chips sit on a row of
 * their own under the name (.rb-subhead), not in the title; the notices show the most severe one expanded under a 900px
 * window (two from there) and fold the rest behind one "N more notices" toggle that names each of them and lists them
 * in full when opened; RunUnavailableNotice's live region stays mounted first. The CSS caps are pinned on the source.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { afterEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { RUN_UNAVAILABLE_TEXT } from "../runState"
import { showAppName, TITLE_APP_NAME_MIN_HEAD } from "../toolbarOverflow"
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
	NButtonGroup: defineComponent({ name: "NButtonGroup", setup: (_p, { slots }) => () => h("div", { class: "n-bgroup" }, slots.default?.()) }),
	NDropdown: defineComponent({
		name: "NDropdown",
		props: { options: { type: Array, default: () => [] } },
		emits: ["select"],
		setup: (p, { slots, emit }) => () =>
			h("div", { class: "n-dropdown-stub" }, [
				slots.default?.(),
				...(p.options as { label: string; key: string }[]).map(o =>
					h("button", { class: "dd-opt", "data-key": o.key, onClick: () => emit("select", o.key) }, o.label)
				)
			])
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
	NPopover: defineComponent({
		name: "NPopover",
		setup: (_p, { slots }) => () => h("div", { class: "n-popover-stub" }, [slots.trigger?.(), slots.default?.()])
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
		alertSummary: ref(null),
		chips: ref([]),
		appsView: ref(false),
		approvalsView: ref(false),
		editorCovered: ref(false),
		approvalsQueue: { badge: ref(0), badgeMore: ref(false) },
		apps: { showEditor: vi.fn(), enterApps: vi.fn(), enterApprovals: vi.fn() },
		showRunInputs: vi.fn(),
		openLibrary: vi.fn(),
		nodes: ref([{ id: "a" }]),
		running: ref(false),
		launch: vi.fn(),
		summaryButton: ref("hidden"),
		summaryButtonLabel: ref("Post summary"),
		summaryPostedHint: ref(""),
		postingSummary: ref(false),
		runAlertId: ref<number | null>(null),
		postSummary: vi.fn(),
		clearAll: vi.fn(),
		banners: ref([]),
		loadedKind: ref("saved"),
		sourceLabelText: ref("Saved"),
		pbName: ref("My playbook"),
		pbScope: ref<string | null>(null),
		isDirty: ref(false),
		issues: ref<{ nodeId: string; name: string; kind: string; detail: string }[]>([]),
		issueCount: ref(0),
		selectIssueBlock: vi.fn(),
		settingsOpen: ref(false),
		saving: ref(false),
		saveOrSaveAs: vi.fn(),
		openSaveAs: vi.fn(),
		saveAsCopy: vi.fn(),
		exportJson: vi.fn(),
		saveAsOpen: ref(false),
		saveName: ref(""),
		launchGuarded: vi.fn(),
		customerCode: ref(""),
		// D36
		isSavedPlaybook: ref(true),
		isAdmin: ref(true),
		canUpdateInPlace: ref(true),
		scopeOptions: ref([{ label: "Shared (all customers)", value: "" }]),
		saveAsScope: ref<string | null>(null),
		pbStoredScope: ref<string | null>("acme"),
		pbCreatedBy: ref<string | null>("alice"),
		// D22
		issuesOpen: ref(false),
		validating: ref(false),
		validateNow: vi.fn(),
		issueCheckedClean: ref(false),
		issueCheckPartial: ref(false),
		runOrderIds: ref<string[]>([]),
		...over
	}
}

function render(c: Record<string, unknown>) {
	return mount(TopBar, { global: { provide: { [BuilderKey]: c } } })
}

const awaiting = { run_id: "r1", status: "awaiting_approval", nodes: [{ node_id: "q1", node_type: "velociraptor_quarantine", status: "awaiting_approval" }] }
const SIM_RUN = "Simulated run: no endpoint was changed by this run, every change action said it was simulated"
const SIM_MODE = "Simulation mode: Velociraptor actions are simulated"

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

describe("topBar chip row (RB-41)", () => {
	it("puts the Issues, alert and blast chips in .rb-subhead, never in the title", () => {
		const w = render(
			ctx({
				issueCount: ref(2),
				issues: ref([{ nodeId: "a", name: "A", kind: "error", detail: "missing input" }]),
				alertSummary: ref({ alert_id: 42, alert_name: "Suspicious logon", customer_code: "acme" }),
				chips: ref([
					{ key: "blocks", icon: "carbon:flow", text: "3 blocks", tone: "muted" },
					{ key: "egress-x", icon: "carbon:data-share", text: "Sends indicators to: VirusTotal, OpenCTI", tone: "warning" }
				])
			})
		)
		const sub = w.find("[data-testid=rb-subhead]")
		expect(sub.exists()).toBe(true)
		expect(sub.find(".rb-issues-chip").exists()).toBe(true)
		expect(sub.find(".rb-alert-chip").exists()).toBe(true)
		expect(sub.findAll(".rb-blast-chip").map(c => c.text())).toEqual(["3 blocks", "Sends indicators to: VirusTotal, OpenCTI"])
		const title = w.find(".rb-title")
		for (const sel of [".rb-issues-chip", ".rb-alert-chip", ".rb-blast", ".rb-blast-chip"]) expect(title.find(sel).exists()).toBe(false)
		// the title keeps the name, the source chip and the dirty marker
		expect(title.find(".rb-name-input").exists()).toBe(true)
		expect(title.find(".rb-source-chip").exists()).toBe(true)
		expect(w.find(".rb-head").classes()).toContain("rb-head--sub")
	})

	it("has no chip row without a chip", () => {
		const w = render(ctx())
		expect(w.find("[data-testid=rb-subhead]").exists()).toBe(false)
		expect(w.find(".rb-head").classes()).not.toContain("rb-head--sub")
	})

	it("shows the row for the blast chips alone", () => {
		const w = render(ctx({ chips: ref([{ key: "blocks", icon: "carbon:flow", text: "1 block", tone: "muted" }]) }))
		expect(w.find("[data-testid=rb-subhead] .rb-blast-chip").text()).toBe("1 block")
	})
})

describe("topBar notice stack (RB-41)", () => {
	it("at 768px: the waiting run expanded, the two simulation notices behind one toggle naming both", async () => {
		setHeight(768)
		const w = render(waitingSimulated())
		await nextTick()
		const notices = w.find("[data-testid=rb-notices]")
		expect(notices.classes()).toContain("rb-notices--any")
		// shown, not folded
		const waiting = notices.find("[data-testid=rb-run-waiting]")
		expect(waiting.exists()).toBe(true)
		expect(waiting.element.closest("[data-rb-folded]")).toBeNull()
		const toggle = w.find("[data-testid=rb-notices-toggle]")
		expect(toggle.find(".rb-notices-summary").text()).toBe("2 more notices: Simulated run · Simulation mode")
		expect(toggle.find(".rb-notices-action").text()).toBe("Show")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		// the folded notices, in severity order after the toggle, each hidden and each named by aria-controls
		const folded = w.findAll("[data-rb-folded]")
		expect(folded.map(f => f.find(".rb-banner").classes().find(c => c.startsWith("k-")))).toEqual(["k-simulated-run", "k-simulate"])
		expect(toggle.attributes("aria-controls")).toBe(folded.map(f => f.attributes("id")).join(" "))
		for (const f of folded) expect((f.element as HTMLElement).style.display).toBe("none")
		const order = Array.from(notices.element.children).map(c => c.getAttribute("data-notice-key") ?? c.className)
		expect(order.indexOf("rb-notices-more")).toBeLessThan(order.indexOf("b-simulated-run"))
		expect(order.indexOf("waiting")).toBeLessThan(order.indexOf("rb-notices-more"))
		await toggle.trigger("click")
		expect(toggle.attributes("aria-expanded")).toBe("true")
		expect(toggle.find(".rb-notices-action").text()).toBe("Hide")
		for (const f of folded) expect((f.element as HTMLElement).style.display).toBe("")
		expect(w.find(".rb-banner.k-simulated-run").text()).toBe(SIM_RUN)
		expect(w.find(".rb-banner.k-simulate").text()).toBe(SIM_MODE)
		await toggle.trigger("click")
		expect(toggle.attributes("aria-expanded")).toBe("false")
	})

	it("at 1000px: two notices expanded, one folded", async () => {
		setHeight(768)
		const w = render(waitingSimulated())
		setHeight(1000)
		await nextTick()
		await nextTick()
		const notices = w.find("[data-testid=rb-notices]")
		expect(notices.find("[data-testid=rb-run-waiting]").exists()).toBe(true)
		const shown = notices.findAll(".rb-banner").filter(b => !b.element.closest("[data-rb-folded]"))
		expect(shown.map(b => b.text())).toEqual([SIM_RUN])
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
		const w = render(waitingSimulated())
		await nextTick()
		const before = w.find("[data-notice-key=b-simulated-run]").element
		expect(before.hasAttribute("data-rb-folded")).toBe(false)
		setHeight(768)
		await nextTick()
		await nextTick()
		const after = w.find("[data-notice-key=b-simulated-run]").element
		expect(after).toBe(before)
		expect(after.getAttribute("data-rb-folded")).toBe("true")
		expect((after as HTMLElement).style.display).toBe("none")
	})

	it("opens the disclosure when the notice holding focus folds, so the focused control is never hidden", async () => {
		setHeight(1000)
		const w = mount(TopBar, { attachTo: document.body, global: { provide: { [BuilderKey]: waitingSimulated() } } })
		await nextTick()
		const sim = w.find("[data-notice-key=b-simulated-run]").element as HTMLElement
		sim.setAttribute("tabindex", "-1")
		sim.focus()
		expect(document.activeElement).toBe(sim)
		setHeight(768)
		await nextTick()
		await nextTick()
		expect(w.find("[data-testid=rb-notices-toggle]").attributes("aria-expanded")).toBe("true")
		expect(sim.style.display).toBe("")
		expect(document.activeElement).toBe(sim)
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
					{ kind: "simulate", text: SIM_MODE },
					{ kind: "actions", text: "CoPilot Actions couldn't be loaded" }
				])
			})
		)
		await nextTick()
		const live = w.find("[data-testid=rb-notices-live]")
		expect(live.attributes("role")).toBe("status")
		expect(live.text()).toBe("2 more notices: CoPilot Actions unavailable · Simulation mode")
		const toggle = w.find("[data-testid=rb-notices-toggle]")
		// the waiting run is shown; the error-toned CoPilot Actions notice folds, so the line is drawn as an error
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

	it("the app's name is kept for screen readers only on a header under 1100px, shown from there or unmeasured", () => {
		expect(TITLE_APP_NAME_MIN_HEAD).toBe(1100)
		expect(showAppName(700)).toBe(false)
		expect(showAppName(1099)).toBe(false)
		expect(showAppName(1100)).toBe(true)
		expect(showAppName(0)).toBe(true)
		// unmeasured (jsdom), the name is shown, in full
		const w = render(ctx())
		expect(w.find(".rb-app-name").text()).toBe("Playbooks")
		expect(w.find(".rb-app-name").classes()).not.toContain("rb-app-name--sr")
	})
})

describe("topBar caps (RB-41)", () => {
	const SRC = readFileSync(join(__dirname, "..", "TopBar.vue"), "utf-8")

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

	it("the chip row wraps", () => {
		const at = SRC.indexOf("\n.rb-subhead {")
		const line = SRC.slice(at, SRC.indexOf("\n", at + 2))
		expect(SRC.slice(at, at + 200)).toContain("flex-wrap: wrap")
		expect(line).toContain(".rb-subhead {")
	})
})
