/**
 * RB-32 (b) and (f): the top bar on a narrow builder. The bar holds few commands now (back, the two modes, the
 * mode's one command, Approvals), so nothing folds into a menu any more: every command stays in the bar at any width,
 * the Approvals counts with it, and a narrow bar drops only the words that decorate. It follows the bar's own width
 * (container queries), never the window's, and under 640px the commands take a row of their own and wrap. The playbook
 * name shows the builder's focus outline.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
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
	NSelect: defineComponent({ name: "NSelect", setup: () => () => h("div", { class: "n-select-stub" }) })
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
		approvalsQueue: { badge: ref(3), badgeMore: ref(false), promptBadge: ref(2), promptBadgeMore: ref(false) },
		apps: { showEditor: vi.fn(), enterApps: vi.fn(), enterApprovals: vi.fn() },
		openLibrary: vi.fn(),
		nodes: ref([{ id: "a" }]),
		clearAll: vi.fn(),
		banners: ref([]),
		loadedKind: ref("saved"),
		sourceLabelText: ref("Saved"),
		pbName: ref("My playbook"),
		isDirty: ref(true),
		issues: ref([{ nodeId: "a", name: "a", kind: "missing-input", detail: "Action" }]),
		issueCount: ref(1),
		saving: ref(false),
		saveOrSaveAs: vi.fn(),
		saveAsCopy: vi.fn(),
		saveAsOpen: ref(false),
		saveName: ref(""),
		isSavedPlaybook: ref(true),
		isAdmin: ref(true),
		canUpdateInPlace: ref(true),
		scopeOptions: ref([]),
		saveAsScope: ref<string | null>(null),
		pbStoredScope: ref<string | null>("acme"),
		pbCreatedBy: ref<string | null>("alice"),
		issueCheckedClean: ref(false),
		issueCheckPartial: ref(false),
		...over
	}
}

async function render(c: Record<string, unknown>) {
	const w = mount(TopBar, { global: { provide: { [BuilderKey]: c } } })
	await nextTick()
	await flushPromises()
	return w
}

const BUILD_COMMANDS = ["rb-back-library", "rb-mode-build", "rb-mode-run", "rb-issues-chip", "rb-save", "rb-approvals"]
const RUN_COMMANDS = ["rb-back-library", "rb-mode-build", "rb-mode-run", "rb-run-status", "rb-approvals"]

describe("topBar keeps every command in the bar (RB-32)", () => {
	it("nothing folds: every command of the mode is in the bar, and no menu holds one", async () => {
		const build = await render(ctx())
		for (const id of BUILD_COMMANDS) expect(build.find(`[data-testid="${id}"]`).exists(), id).toBe(true)
		const run = await render(ctx({ mode: ref("run") }))
		for (const id of RUN_COMMANDS) expect(run.find(`[data-testid="${id}"]`).exists(), id).toBe(true)
		for (const w of [build, run]) {
			expect(w.findAll("[aria-label]").some(e => (e.attributes("aria-label") ?? "").startsWith("More actions"))).toBe(false)
			expect(w.find("[data-rb-fold]").exists()).toBe(false)
		}
	})

	it("the bar's width changes nothing in what it renders: it measures nothing", async () => {
		const saved = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth")
		try {
			// the bar's own row (the notices under it carry per-mount ids)
			const unmeasured = (await render(ctx())).find(".rb-head").html()
			for (const width of [1400, 620, 330]) {
				Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => width })
				const w = await render(ctx())
				window.dispatchEvent(new Event("resize"))
				await nextTick()
				expect(w.find(".rb-head").html(), `${width}px`).toBe(unmeasured)
			}
		} finally {
			if (saved) Object.defineProperty(HTMLElement.prototype, "clientWidth", saved)
			else Reflect.deleteProperty(HTMLElement.prototype, "clientWidth")
		}
	})

	it("the Approvals counts stay in sight in the bar, in both modes", async () => {
		for (const mode of ["build", "run"] as const) {
			const w = await render(ctx({ mode: ref(mode) }))
			const approvals = w.find("[data-testid=\"rb-approvals\"]")
			expect(approvals.findAll(".rb-seg-badge").map(b => b.text()), mode).toEqual(["3", "2 prompts"])
			// decoration: the button's name says them in words
			expect(approvals.attributes("aria-label")).toBe("Approvals, 3 waiting for your decision, 2 prompts waiting for your answer")
		}
	})

	it("no counts when nothing waits", async () => {
		const none = await render(ctx({ approvalsQueue: { badge: ref(0), badgeMore: ref(false), promptBadge: ref(0), promptBadgeMore: ref(false) } }))
		expect(none.find(".rb-seg-badge").exists()).toBe(false)
	})
})

describe("topBar styles (RB-32)", () => {
	const SRC = readFileSync(join(__dirname, "..", "TopBar.vue"), "utf-8")
	const STYLE = SRC.slice(SRC.indexOf("<style"))

	it("the playbook name shows the builder's focus outline when focused from the keyboard (f)", () => {
		const at = SRC.indexOf(".rb-name-input {")
		expect(at).toBeGreaterThan(-1)
		const block = SRC.slice(at, SRC.indexOf("\n\t}", at))
		expect(block).toMatch(/&:has\(textarea:focus-visible\) \{ outline: 2px solid var\(--primary-color\); outline-offset: 2px; \}/)
	})

	it("the name, the modes and the commands share one row; the sides shrink, the modes stay centred (b)", () => {
		const at = STYLE.indexOf("\n.rb-head {")
		expect(at).toBeGreaterThan(-1)
		const block = STYLE.slice(at, STYLE.indexOf("\n}", at))
		expect(block).toContain("display: grid")
		expect(block).toContain("grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr)")
		// the name gives way first: it wraps inside its own column
		const left = STYLE.slice(STYLE.indexOf("\n.rb-head-left {"))
		expect(left.slice(0, left.indexOf("\n}"))).toContain("min-width: 0")
		expect(STYLE).toMatch(/\.rb-name-box \{[^}]*min-width: 120px; max-width: 560px/)
	})

	it("the commands never shrink (b)", () => {
		const at = STYLE.indexOf("\n.rb-head-actions {")
		expect(at).toBeGreaterThan(-1)
		const block = STYLE.slice(at, STYLE.indexOf("\n}", at))
		expect(block).toContain("> * { flex-shrink: 0; }")
		expect(block).toContain("justify-content: flex-end")
	})

	it("follows the bar's own width (container queries), never the window's", () => {
		expect(STYLE).toContain(".rb-topbar { container-type: inline-size; }")
		expect(STYLE).toMatch(/@container \(max-width: \d+px\)/)
		expect(STYLE).not.toContain("@media")
		// and no script measures the bar: the fold planner is gone
		expect(SRC).not.toContain("toolbarOverflow")
		expect(SRC).not.toContain("ResizeObserver")
	})

	it("a narrow bar hides only words beside a command, never a command", () => {
		const hidden = [...STYLE.matchAll(/([^{}\n]+)\{\s*display:\s*none;?\s*\}/g)].flatMap(m => m[1].split(",").map(s => s.trim()))
		expect(hidden.length).toBeGreaterThan(0)
		const WORDS = [".rb-source-chip", ".rb-dirty-text", ".rb-back-label"]
		for (const sel of hidden) expect(WORDS.some(w => sel.endsWith(w)), sel).toBe(true)
	})

	it("under 640px the commands take a row of their own, and only there may they wrap (b)", () => {
		const at = STYLE.indexOf("@container (max-width: 640px)")
		expect(at).toBeGreaterThan(-1)
		const block = STYLE.slice(at, STYLE.indexOf("\n}", at))
		expect(block).toMatch(/\.rb-head-actions \{[^}]*grid-column: 1 \/ -1;[^}]*flex-wrap: wrap;/)
		expect(STYLE.split("flex-wrap: wrap").length - 1, "the .rb-seg control wraps its own buttons; the commands only under 640px").toBe(2)
	})
})
