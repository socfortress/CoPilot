/**
 * RB-32 (b) and (f): the top bar folds its lowest-priority actions into ⋯ as it narrows. With the plan folding
 * everything, Library, Settings, Post summary and the Editor/Apps/Approvals segment leave the bar while Dry run, Save
 * and Launch stay; ⋯ lists each one with its own label (Approvals in words, with its counts) before Validate and
 * Clear, and each still does what its button did. Unmeasured (jsdom), nothing folds. The playbook name shows the
 * builder's focus outline, and the actions row never wraps on its own.
 * Review fixes: the real measurement (the header's own width, stubbed here, never the window's) plans the actions
 * against what the title leaves; the Approvals counts stay visible beside ⋯ once folded; a posted summary is an entry the
 * arrow keys reach; both menus wrap their labels (rb-wrap-menu).
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import TopBar from "../TopBar.vue"

const foldAll = vi.hoisted(() => ({ on: false }))

vi.mock("../toolbarOverflow", async importOriginal => {
	const real = await importOriginal<typeof import("../toolbarOverflow")>()
	return {
		...real,
		planToolbarLayout: (i: Parameters<typeof real.planToolbarLayout>[0]) =>
			foldAll.on ? { folded: ["settings", "library", "summary", "view"], wrap: false, stacked: false, available: 1 } : real.planToolbarLayout(i)
	}
})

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
				...(p.options as { label?: string; key: string; type?: string; disabled?: boolean }[]).map(o =>
					h(
						"button",
						{ class: "dd-opt", "data-key": o.key, "data-type": o.type ?? "", disabled: o.disabled, onClick: () => emit("select", o.key) },
						o.label ?? ""
					)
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
	NSelect: defineComponent({ name: "NSelect", setup: () => () => h("div", { class: "n-select-stub" }) })
}))

function ctx(over: Record<string, unknown> = {}) {
	return {
		alertSummary: ref(null),
		chips: ref([]),
		appsView: ref(false),
		approvalsView: ref(false),
		editorCovered: ref(false),
		approvalsQueue: { badge: ref(3), badgeMore: ref(false), promptBadge: ref(2), promptBadgeMore: ref(false) },
		apps: { showEditor: vi.fn(), enterApps: vi.fn(), enterApprovals: vi.fn() },
		showRunInputs: vi.fn(),
		openLibrary: vi.fn(),
		nodes: ref([{ id: "a" }]),
		running: ref(false),
		launch: vi.fn(),
		summaryButton: ref("ready"),
		summaryButtonLabel: ref("Post summary"),
		summaryPostedHint: ref(""),
		postingSummary: ref(false),
		runAlertId: ref<number | null>(42),
		postSummary: vi.fn(),
		clearAll: vi.fn(),
		banners: ref([]),
		loadedKind: ref("saved"),
		sourceLabelText: ref("Saved"),
		pbName: ref("My playbook"),
		isDirty: ref(false),
		issues: ref([]),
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
		isSavedPlaybook: ref(true),
		isAdmin: ref(true),
		canUpdateInPlace: ref(true),
		scopeOptions: ref([]),
		saveAsScope: ref<string | null>(null),
		pbStoredScope: ref<string | null>("acme"),
		pbCreatedBy: ref<string | null>("alice"),
		issuesOpen: ref(false),
		validating: ref(false),
		validateNow: vi.fn(),
		issueCheckedClean: ref(false),
		issueCheckPartial: ref(false),
		runOrderIds: ref<string[]>([]),
		canCancelRun: ref(false),
		cancelRun: vi.fn(),
		deciding: ref(null),
		...over
	}
}

async function render(c: Record<string, unknown>) {
	const w = mount(TopBar, { global: { provide: { [BuilderKey]: c } } })
	await nextTick()
	await flushPromises()
	return w
}

function barButtons(w: Awaited<ReturnType<typeof render>>): string[] {
	return w.find(".rb-head-actions").findAll(".n-button-stub").map(b => b.text().trim())
}
function menuKeys(w: Awaited<ReturnType<typeof render>>): string[] {
	return w.findAll(".dd-opt").map(o => o.attributes("data-key") ?? "")
}

afterEach(() => {
	foldAll.on = false
})

describe("topBar priority overflow (RB-32)", () => {
	it("unmeasured (jsdom), nothing folds: every action is in the bar", async () => {
		const w = await render(ctx())
		const bar = barButtons(w)
		for (const label of ["Library", "Settings", "Dry run", "Save", "Launch", "Post summary"]) expect(bar, label).toContain(label)
		expect(w.find(".rb-seg").exists()).toBe(true)
		expect(menuKeys(w).filter(k => k.startsWith("fold-"))).toEqual([])
	})

	it("folded, the low-priority actions leave the bar while Dry run, Save and Launch stay", async () => {
		foldAll.on = true
		const w = await render(ctx())
		const bar = barButtons(w)
		for (const gone of ["Library", "Settings", "Post summary"]) expect(bar, gone).not.toContain(gone)
		expect(w.find(".rb-seg").exists()).toBe(false)
		for (const kept of ["Dry run", "Save", "Launch"]) expect(bar, kept).toContain(kept)
	})

	it("⋯ lists every folded action with its label before Validate and Clear", async () => {
		foldAll.on = true
		const w = await render(ctx())
		const keys = menuKeys(w)
		const order = ["fold-editor", "fold-apps", "fold-approvals", "fold-library", "fold-settings", "fold-summary", "fold-divider", "validate", "clear"]
		const idx = order.map(k => keys.indexOf(k))
		expect(idx.every(i => i >= 0), keys.join()).toBe(true)
		expect([...idx].sort((a, b) => a - b)).toEqual(idx)
		const label = (k: string) => w.find(`.dd-opt[data-key="${k}"]`).text()
		expect(label("fold-library")).toBe("Library")
		expect(label("fold-settings")).toBe("Settings")
		expect(label("fold-summary")).toBe("Post summary")
		expect(label("fold-editor")).toBe("Editor (showing)")
		expect(label("fold-apps")).toBe("Apps")
		// the approvals' counts in words, prompts included
		expect(label("fold-approvals")).toContain("3 waiting for your decision")
		expect(label("fold-approvals")).toContain("2 prompts waiting for your answer")
	})

	it("⋯ names what waits when Approvals is folded into it", async () => {
		foldAll.on = true
		const w = await render(ctx())
		const more = w.findAll("[aria-label]").find(e => (e.attributes("aria-label") ?? "").startsWith("More actions"))
		expect(more?.attributes("aria-label")).toContain("3 waiting for your decision")
		foldAll.on = false
		const plain = await render(ctx())
		expect(plain.findAll("[aria-label]").some(e => e.attributes("aria-label") === "More actions")).toBe(true)
	})

	it("each folded entry does what its button did", async () => {
		foldAll.on = true
		const c = ctx()
		const w = await render(c)
		const click = (k: string) => w.find(`.dd-opt[data-key="${k}"]`).trigger("click")
		await click("fold-library")
		expect(c.openLibrary).toHaveBeenCalledTimes(1)
		await click("fold-settings")
		expect((c.settingsOpen as { value: boolean }).value).toBe(true)
		await click("fold-summary")
		expect(c.postSummary).toHaveBeenCalledTimes(1)
		await click("fold-editor")
		expect(c.apps.showEditor).toHaveBeenCalledTimes(1)
		await click("fold-apps")
		expect(c.apps.enterApps).toHaveBeenCalledTimes(1)
		await click("fold-approvals")
		expect(c.apps.enterApprovals).toHaveBeenCalledTimes(1)
	})

	it("a posted summary folds as an entry the arrow keys reach (not a render or disabled one) that does nothing", async () => {
		foldAll.on = true
		const c = ctx({ summaryButton: ref("posted"), summaryButtonLabel: ref("Summary posted by alice") })
		const w = await render(c)
		expect(w.find("[data-testid=\"rb-summary-posted\"]").exists()).toBe(false)
		const opt = w.find(".dd-opt[data-key=\"fold-summary-posted\"]")
		expect(opt.exists()).toBe(true)
		expect(opt.text()).toBe("Summary posted by alice")
		expect(opt.attributes("data-type")).toBe("")
		expect(opt.attributes("disabled")).toBeUndefined()
		expect(menuKeys(w)).not.toContain("fold-summary")
		await opt.trigger("click")
		expect(c.postSummary).not.toHaveBeenCalled()
	})

	it("with the Approvals button folded, its counts stay in sight beside ⋯", async () => {
		foldAll.on = true
		const w = await render(ctx())
		const badges = w.find("[data-testid=\"rb-more-badges\"]")
		expect(badges.exists()).toBe(true)
		expect(badges.attributes("aria-hidden")).toBe("true")
		expect(badges.findAll(".rb-more-badge").map(b => b.text())).toEqual(["3", "2 prompts"])
		// next to ⋯, inside the same group
		expect(badges.element.parentElement?.querySelector(".n-dropdown-stub")).not.toBeNull()
	})

	it("no counts beside ⋯ while the Approvals button is in the bar, or when nothing waits", async () => {
		const shown = await render(ctx())
		expect(shown.find("[data-testid=\"rb-more-badges\"]").exists()).toBe(false)
		foldAll.on = true
		const none = await render(ctx({ approvalsQueue: { badge: ref(0), badgeMore: ref(false), promptBadge: ref(0), promptBadgeMore: ref(false) } }))
		expect(none.find("[data-testid=\"rb-more-badges\"]").exists()).toBe(false)
	})

	it("both menus wrap their labels (rb-wrap-menu) inside the builder's scope", async () => {
		const w = await render(ctx())
		const menus = w.findAll(".n-dropdown-stub")
		expect(menus).toHaveLength(2)
		for (const m of menus) expect(m.classes()).toEqual(expect.arrayContaining(["rb-scope", "rb-wrap-menu"]))
	})

	it("without a summary to post, nothing about it is offered", async () => {
		foldAll.on = true
		const w = await render(ctx({ summaryButton: ref("hidden") }))
		expect(menuKeys(w).filter(k => k.startsWith("fold-summary"))).toEqual([])
	})
})

// The real measurement path, unmocked: the header's width and each action's width are stubbed (jsdom lays nothing out).
// Dry run, the Save group, Launch and ⋯ are 80px each; Library 86, Settings 92, Post summary 160, the view segment 250.
describe("topBar measures its own header (RB-32)", () => {
	const FOLD_W: Record<string, number> = { view: 250, library: 86, settings: 92, summary: 160 }
	const head = { width: 1000 }
	const saved: [object, string, PropertyDescriptor | undefined][] = []
	let rafSaved: typeof window.requestAnimationFrame
	function stub(proto: object, prop: string, get: (this: HTMLElement) => number) {
		saved.push([proto, prop, Object.getOwnPropertyDescriptor(proto, prop)])
		Object.defineProperty(proto, prop, { configurable: true, get })
	}

	beforeEach(() => {
		head.width = 1000
		stub(HTMLElement.prototype, "clientWidth", function () {
			return this.classList.contains("rb-head") ? head.width : 0
		})
		stub(HTMLElement.prototype, "offsetWidth", function () {
			const fold = this.dataset.rbFold
			if (fold) return FOLD_W[fold] ?? 0
			return this.parentElement?.classList.contains("rb-head-actions") ? 80 : 0
		})
		rafSaved = window.requestAnimationFrame
		window.requestAnimationFrame = (cb: FrameRequestCallback) => {
			cb(0)
			return 1
		}
	})
	afterEach(() => {
		for (const [proto, prop, desc] of saved.reverse()) {
			if (desc) Object.defineProperty(proto, prop, desc)
			else Reflect.deleteProperty(proto, prop)
		}
		saved.length = 0
		window.requestAnimationFrame = rafSaved
	})

	it("a 1000px header folds Settings, Library and Post summary: the actions get what the title leaves, not the header", async () => {
		const w = await render(ctx())
		const bar = barButtons(w)
		for (const gone of ["Library", "Settings", "Post summary"]) expect(bar, gone).not.toContain(gone)
		for (const kept of ["Dry run", "Save", "Launch"]) expect(bar, kept).toContain(kept)
		expect(w.find(".rb-seg").exists()).toBe(true)
		expect(w.find(".rb-head").classes()).not.toContain("rb-head--stacked")
		expect(menuKeys(w)).toEqual(expect.arrayContaining(["fold-library", "fold-settings", "fold-summary"]))
	})

	it("follows the header's width, never the window's", async () => {
		const innerWidth = window.innerWidth
		try {
			Object.defineProperty(window, "innerWidth", { configurable: true, value: 3000 })
			head.width = 1000
			const narrow = await render(ctx())
			expect(barButtons(narrow)).not.toContain("Settings")
			Object.defineProperty(window, "innerWidth", { configurable: true, value: 400 })
			head.width = 1400
			const wide = await render(ctx())
			for (const label of ["Library", "Settings", "Post summary"]) expect(barButtons(wide), label).toContain(label)
		} finally {
			Object.defineProperty(window, "innerWidth", { configurable: true, value: innerWidth })
		}
	})

	it("a 620px header puts the title on its own row and gives the actions the next, folding against its full width", async () => {
		head.width = 620
		const w = await render(ctx())
		expect(w.find(".rb-head").classes()).toContain("rb-head--stacked")
		expect(w.find(".rb-seg").exists()).toBe(true)
		expect(w.find(".rb-head-actions").classes()).not.toContain("rb-head-actions--wrap")
	})

	it("only a header narrower than the never-folding actions lets the actions row wrap", async () => {
		head.width = 330
		const w = await render(ctx())
		expect(w.find(".rb-head").classes()).toContain("rb-head--stacked")
		expect(w.find(".rb-head-actions").classes()).toContain("rb-head-actions--wrap")
		expect(w.find(".rb-seg").exists()).toBe(false)
	})
})

describe("topBar styles (RB-32)", () => {
	const SRC = readFileSync(join(__dirname, "..", "TopBar.vue"), "utf-8")

	it("the playbook name shows the builder's focus outline when focused from the keyboard (f)", () => {
		const at = SRC.indexOf(".rb-name-input {")
		expect(at).toBeGreaterThan(-1)
		const block = SRC.slice(at, SRC.indexOf("\n\t\t}", at))
		expect(block).toMatch(/&:has\(textarea:focus-visible\) \{ outline: 2px solid var\(--primary-color\); outline-offset: 2px; \}/)
	})

	it("the title and the actions share one row, the title never under its minimum; stacked only by class (b)", () => {
		const at = SRC.indexOf(".rb-head {")
		const block = SRC.slice(at, SRC.indexOf("\n\t.rb-title {", at))
		expect(block).toContain("flex-wrap: nowrap")
		expect(block).toMatch(/&\.rb-head--stacked \{\s*flex-wrap: wrap;/)
		expect(SRC).toContain("<div class=\"rb-title\" :style=\"titleStyle\">")
		expect(SRC).toContain(["const titleStyle = { minWidth: `min($", "{TOOLBAR_TITLE_MIN}px, 100%)` }"].join(""))
		// the title's own (multi-line) block, not the stacked override written on one line
		const title = /\n\t\.rb-title \{\r?\n([^\n]*)/.exec(SRC)?.[1] ?? ""
		expect(title).toContain("flex: 1 1 auto")
	})

	it("the actions row never wraps on its own and may shrink (b)", () => {
		// the row's own (multi-line) block, not the stacked override written on one line
		const at = SRC.search(/\.rb-head-actions \{\r?\n/)
		const block = SRC.slice(at, SRC.indexOf("\n\t}", at))
		expect(block).toContain("flex-wrap: nowrap")
		expect(block).toContain("flex: 0 0 auto")
		expect(block).toContain("min-width: 0")
		expect(block).toContain("margin-left: auto")
		expect(block).toMatch(/&\.rb-head-actions--wrap \{ flex-wrap: wrap; \}/)
	})
})
