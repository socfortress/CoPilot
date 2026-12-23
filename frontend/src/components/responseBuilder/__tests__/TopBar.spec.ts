/**
 * TopBar (D18): the identity top bar. Left: back to the library, the playbook's source and editable name (capped at
 * 120 with maxlength, never a slice), the dirty mark only when dirty. Centre: the two modes, Build | Run. Right: in
 * Build the issues chip (it counts the issues and opens the Playbook tab, where they are listed) and the primary Save
 * (and Ctrl/Cmd+S), which calls saveOrSaveAs (the context decides PUT-in-place vs Save as); in Run the run's status;
 * always Approvals with its waiting counts. The Save-as modal's button calls saveAsCopy. Below the bar, the notices.
 *
 * What left the bar is tested where it lives now: Validate, the issues list and the blast-radius chips in
 * PlaybookTab-issues.spec.ts, Save as copy, Export and Clear in PlaybookTab.spec.ts; Dry run, Launch, Cancel run, Post
 * summary and the alert the run acts on in RunPane-commands.spec.ts.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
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
			h("input", { class: "n-input-stub", maxlength: p.maxlength, value: p.value, onInput: (e: any) => emit("update:value", e.target.value) })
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
		openSaveAs: vi.fn(),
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

function render(c: Record<string, unknown>) {
	return mount(TopBar, { global: { provide: { [BuilderKey]: c } } })
}

describe("topBar identity (D18)", () => {
	it("shows the dirty marker only when dirty", () => {
		expect(render(ctx({ isDirty: ref(false) })).find(".rb-dirty").exists()).toBe(false)
		expect(render(ctx({ isDirty: ref(true) })).find(".rb-dirty").exists()).toBe(true)
	})

	it("the name field caps at 120 with maxlength (never a slice)", () => {
		const w = render(ctx())
		const name = w.find(".rb-name-input")
		expect(name.exists()).toBe(true)
		expect(name.attributes("maxlength")).toBe("120")
	})

	it("the primary Save calls saveOrSaveAs", async () => {
		const saveOrSaveAs = vi.fn()
		const w = render(ctx({ saveOrSaveAs }))
		const save = w.findAll(".n-button-stub").find(b => b.text().trim() === "Save")
		if (!save) throw new Error("Save button not found")
		await save.trigger("click")
		expect(saveOrSaveAs).toHaveBeenCalledTimes(1)
	})

	it("ctrl/Cmd+S triggers the primary Save and prevents the browser default", () => {
		const saveOrSaveAs = vi.fn()
		render(ctx({ saveOrSaveAs }))
		const e = new KeyboardEvent("keydown", { key: "s", ctrlKey: true, cancelable: true })
		window.dispatchEvent(e)
		expect(saveOrSaveAs).toHaveBeenCalledTimes(1)
		expect(e.defaultPrevented).toBe(true)
	})

	it("the Save-as modal's button calls saveAsCopy with the typed name", async () => {
		const saveAsCopy = vi.fn()
		const w = render(ctx({ saveAsOpen: ref(true), saveName: ref("A copy"), saveAsCopy }))
		const save = w.findAll(".n-button-stub").find(b => b.text().trim() === "Save copy")
		if (!save) throw new Error("Save copy button not found")
		await save.trigger("click")
		expect(saveAsCopy).toHaveBeenCalledWith("A copy")
	})

	it("the back button opens the library", async () => {
		const c = ctx()
		const w = render(c)
		const back = w.find('[data-testid="rb-back-library"]')
		expect(back.text()).toBe("Playbooks")
		await back.trigger("click")
		expect(c.openLibrary).toHaveBeenCalledTimes(1)
		expect(w.find('[data-testid="rb-back-editor"]').exists()).toBe(false)
	})

	it("holds no command that lives in a pane: no Settings, Library, Validate, Clear, Export or run command", () => {
		for (const mode of ["build", "run"] as const) {
			const w = render(ctx({ mode: ref(mode), canCancelRun: ref(true), summaryButton: ref("ready"), summaryButtonLabel: ref("Post summary") }))
			const labels = w.findAll("button").map(b => b.text().trim())
			for (const gone of ["Settings", "Library", "Validate playbook", "Clear", "Export JSON", "Dry run", "Launch", "Cancel run", "Post summary"])
				expect(labels, `${mode}: ${gone}`).not.toContain(gone)
		}
	})
})

describe("topBar modes (Build | Run)", () => {
	it("shows which mode is on and asks the builder for the other", async () => {
		const c = ctx()
		const w = render(c)
		const group = w.find('[data-testid="rb-mode"]')
		expect(group.attributes("role")).toBe("group")
		expect(group.attributes("aria-label")).toBe("Mode")
		const build = w.find('[data-testid="rb-mode-build"]')
		const run = w.find('[data-testid="rb-mode-run"]')
		expect(build.text()).toBe("Build")
		expect(run.text()).toBe("Run")
		expect(build.attributes("type")).toBe("button")
		expect(build.attributes("aria-pressed")).toBe("true")
		expect(run.attributes("aria-pressed")).toBe("false")
		await run.trigger("click")
		expect(c.setMode).toHaveBeenLastCalledWith("run")
		await build.trigger("click")
		expect(c.setMode).toHaveBeenLastCalledWith("build")
		c.mode.value = "run"
		await w.vm.$nextTick()
		expect(build.attributes("aria-pressed")).toBe("false")
		expect(run.attributes("aria-pressed")).toBe("true")
	})

	it("build offers Save; Run shows the run's status in its place, never Save or the issues chip", () => {
		const build = render(ctx({ issueCount: ref(1), issues: ref([{ nodeId: "a", name: "a", kind: "missing-input", detail: "Action" }]) }))
		expect(build.find('[data-testid="rb-save"]').exists()).toBe(true)
		expect(build.find('[data-testid="rb-issues-chip"]').exists()).toBe(true)
		expect(build.find('[data-testid="rb-run-status"]').exists()).toBe(false)

		const none = render(ctx({ mode: ref("run"), issueCount: ref(1) }))
		expect(none.find('[data-testid="rb-save"]').exists()).toBe(false)
		expect(none.find('[data-testid="rb-issues-chip"]').exists()).toBe(false)
		expect(none.find('[data-testid="rb-run-status"]').text()).toBe("Not launched")

		const done = render(ctx({ mode: ref("run"), runStatus: ref({ run_id: "r1", status: "completed", ok_count: 2, node_count: 2, nodes: [] }) }))
		const status = done.find('[data-testid="rb-run-status"]')
		expect(status.classes()).toContain("rb-status-chip")
		expect(status.text()).not.toBe("Not launched")
		expect(status.text().length).toBeGreaterThan(0)
	})
})

describe("topBar over a page (the library, Apps)", () => {
	it("over the library: its name, Apps and New playbook; no mode switch, no Save", async () => {
		const c = ctx({ pageCovered: ref(true), libraryOpen: ref(true) })
		const w = render(c)
		expect(w.find(".rb-page-name").text()).toBe("Playbooks")
		expect(w.find('[data-testid="rb-mode"]').exists()).toBe(false)
		expect(w.find('[data-testid="rb-save"]').exists()).toBe(false)
		expect(w.find(".rb-name-input").exists()).toBe(false)
		await w.find('[data-testid="rb-open-apps"]').trigger("click")
		expect(c.apps.enterApps).toHaveBeenCalledTimes(1)
		// back to the playbook on the canvas, by its name
		const back = w.find('[data-testid="rb-back-editor"]')
		expect(back.text()).toBe("My playbook")
		await back.trigger("click")
		expect(c.closeLibrary).toHaveBeenCalledTimes(1)
	})

	it("new playbook clears the canvas (Clear asks first when dirty) and closes the library; an empty editor is only closed", async () => {
		const c = ctx({ pageCovered: ref(true), libraryOpen: ref(true) })
		await render(c).find('[data-testid="rb-new-playbook"]').trigger("click")
		expect(c.clearAll).toHaveBeenCalledTimes(1)
		expect(c.closeLibrary).toHaveBeenCalledTimes(1)

		const empty = ctx({ pageCovered: ref(true), libraryOpen: ref(true), nodes: ref([]) })
		const w = render(empty)
		// nothing to go back to: no back button over the library with an empty editor
		expect(w.find('[data-testid="rb-back-editor"]').exists()).toBe(false)
		await w.find('[data-testid="rb-new-playbook"]').trigger("click")
		expect(empty.clearAll).not.toHaveBeenCalled()
		expect(empty.closeLibrary).toHaveBeenCalledTimes(1)
	})

	it("over Apps: back shows the editor, and lands on the library when the editor is empty", async () => {
		const c = ctx({ pageCovered: ref(true), appsView: ref(true) })
		const w = render(c)
		expect(w.find(".rb-page-name").text()).toBe("Apps")
		expect(w.find('[data-testid="rb-open-apps"]').exists()).toBe(false)
		await w.find('[data-testid="rb-back-editor"]').trigger("click")
		expect(c.apps.showEditor).toHaveBeenCalledTimes(1)
		expect(c.openLibrary).not.toHaveBeenCalled()

		const empty = ctx({ pageCovered: ref(true), appsView: ref(true), nodes: ref([]) })
		const back = render(empty).find('[data-testid="rb-back-editor"]')
		expect(back.text()).toBe("Playbooks")
		await back.trigger("click")
		expect(empty.apps.showEditor).toHaveBeenCalledTimes(1)
		expect(empty.openLibrary).toHaveBeenCalledTimes(1)
	})
})

describe("topBar issues (D22)", () => {
	it("the chip counts the issues and opens the Playbook tab, where they are listed; it lists none itself", async () => {
		const issues = ref([
			{ nodeId: "n1", name: "block-one", kind: "missing-input", detail: "Action" },
			{ nodeId: "n2", name: "dec", kind: "no-branch", detail: "No True / False branch" }
		])
		const c = ctx({ issues, issueCount: ref(2) })
		const w = render(c)
		const chip = w.find('[data-testid="rb-issues-chip"]')
		expect(chip.element.tagName).toBe("BUTTON")
		expect(chip.attributes("type")).toBe("button")
		expect(chip.text()).toBe("2 issues")
		expect(chip.attributes("aria-label")).toBe("2 issues to fix: 2 errors, 0 warnings: open the Playbook tab")
		expect(w.find(".rb-issue-row").exists()).toBe(false)
		expect(w.text()).not.toContain("block-one")
		await chip.trigger("click")
		expect(c.showPlaybookTab).toHaveBeenCalledTimes(1)
	})

	it("with no issues the chip reads 'No issues' only after a clean Validate", () => {
		const clean = render(ctx({ issueCheckedClean: ref(true) }))
		const chip = clean.find(".rb-issues-chip")
		expect(chip.exists()).toBe(true)
		expect(chip.classes()).toContain("sev-clean")
		expect(chip.text()).toContain("No issues")
		expect(chip.attributes("aria-label")).toBe("No issues found: open the Playbook tab")
		expect(render(ctx()).find(".rb-issues-chip").exists()).toBe(false)
	})

	it("an empty list with nothing vouching for it shows no chip, never the green clean state", () => {
		// every issue fixed since the check (or a refusal whose issues all went stale): the Playbook tab's list says so
		const w = render(ctx({ issues: ref([]), issueCount: ref(0) }))
		expect(w.find(".rb-issues-chip").exists()).toBe(false)
		expect(w.find(".sev-clean").exists()).toBe(false)
		expect(w.text()).not.toContain("No issues")
	})

	it("a clean Validate with a sub-playbook reads 'Checked' (neutral) and says sub-playbooks are checked at launch", () => {
		const w = render(ctx({ issueCheckPartial: ref(true) }))
		const chip = w.find(".rb-issues-chip")
		expect(chip.classes()).toContain("sev-neutral")
		expect(chip.text()).toContain("Checked")
		expect(chip.attributes("aria-label")).toBe("No issues in this graph; sub-playbooks are checked at launch: open the Playbook tab")
	})

	it("a warnings-only list paints the chip amber; an error keeps it red", () => {
		const warn = ref([{ key: "w", nodeId: "n1", name: "loop", kind: "server", detail: "A write block inside a for-each may act once per item.", severity: "warning", code: "write_in_foreach" }])
		const w = render(ctx({ issues: warn, issueCount: ref(1) }))
		expect(w.find(".rb-issues-chip").classes()).toContain("sev-warning")
		const err = ref([{ key: "e", nodeId: "n1", name: "act", kind: "server", detail: "x", severity: "error", code: "data_cycle" }])
		expect(render(ctx({ issues: err, issueCount: ref(1) })).find(".rb-issues-chip").classes()).not.toContain("sev-warning")
	})
})

// D26: the open run's "Simulated run" banner is one of the top bar's banners (above the stage and the canvas).
describe("topBar simulated run banner (D26)", () => {
	it("renders the simulated-run banner's text in full", () => {
		const w = render(ctx({ banners: ref([{ kind: "simulated-run", text: "Simulated run — no endpoint was changed" }]) }))
		const banner = w.find(".rb-banner.k-simulated-run")
		expect(banner.exists()).toBe(true)
		expect(banner.text()).toBe("Simulated run — no endpoint was changed")
	})

	it("a live run has no such banner", () => {
		expect(render(ctx({ banners: ref([]) })).find(".k-simulated-run").exists()).toBe(false)
	})
})

// D34: an interrupted run's banner, with Resume when the server offers it, is one of the bar's notices.
describe("topBar interrupted run (D34)", () => {
	it("shows the interrupted-run banner for the run on screen", () => {
		const w = render(
			ctx({
				runId: ref("r1"),
				runStatus: ref({ run_id: "r1", status: "interrupted", interrupted_by: "restart", can_resume: true, nodes: [] }),
				deciding: ref(null),
				resumeRun: vi.fn(),
				refreshRun: vi.fn(),
				runBlockLabel: (id: string) => id,
				selectLogBlock: vi.fn()
			})
		)
		expect(w.text()).toContain("This run was interrupted by a backend restart")
		expect(w.findAll(".n-button-stub").some(b => b.text().trim() === "Resume")).toBe(true)
	})
})

describe("topBar save scope (D36)", () => {
	const analystOptions = [
		{ label: "Acme (acme)", value: "acme" },
		{ label: "Beta (beta)", value: "beta" }
	]

	it("a non-admin on a shared playbook gets Save as copy, and it calls saveOrSaveAs", async () => {
		const saveOrSaveAs = vi.fn()
		const w = render(ctx({ saveOrSaveAs, isAdmin: ref(false), canUpdateInPlace: ref(false), pbStoredScope: ref(null) }))
		const save = w.find('[data-testid="rb-save"]')
		expect(save.text().trim()).toBe("Save as copy")
		await save.trigger("click")
		expect(saveOrSaveAs).toHaveBeenCalledTimes(1)
	})

	it("an update the caller may make reads Save", () => {
		const w = render(ctx({ isAdmin: ref(false), canUpdateInPlace: ref(true) }))
		expect(w.find('[data-testid="rb-save"]').text().trim()).toBe("Save")
	})

	it("a new playbook reads Save", () => {
		const w = render(ctx({ isSavedPlaybook: ref(false), canUpdateInPlace: ref(false), loadedKind: ref("new") }))
		expect(w.find('[data-testid="rb-save"]').text().trim()).toBe("Save")
	})

	it("the modal offers a non-admin no Shared option and keeps Save disabled until a customer is picked", async () => {
		const saveAsScope = ref<string | null>(null)
		const w = render(
			ctx({
				isAdmin: ref(false),
				isSavedPlaybook: ref(false),
				canUpdateInPlace: ref(false),
				loadedKind: ref("new"),
				saveAsOpen: ref(true),
				saveName: ref("Mine"),
				scopeOptions: ref(analystOptions),
				saveAsScope
			})
		)
		const opts = w.findAll("#rb-saveas-scope .sel-opt, .n-modal-stub .sel-opt")
		expect(opts.map(o => o.text())).toEqual(["Acme (acme)", "Beta (beta)"])
		expect(w.text()).not.toContain("Shared (all customers)")
		const select = w.find(".n-modal-stub .n-select-stub")
		expect(select.attributes("data-value")).toBe("<null>")
		expect(select.attributes("data-placeholder")).toBe("Pick a customer")
		const submit = w.find('[data-testid="rb-saveas-submit"]')
		expect(submit.attributes("disabled")).toBeDefined()
		expect(submit.text()).toBe("Save")
		await opts[1].trigger("click")
		expect(saveAsScope.value).toBe("beta")
		expect(w.find('[data-testid="rb-saveas-submit"]').attributes("disabled")).toBeUndefined()
	})

	it("the modal shows the scope it will send: a pre-filled customer reads as picked", () => {
		const w = render(
			ctx({
				isAdmin: ref(false),
				saveAsOpen: ref(true),
				saveName: ref("Mine"),
				scopeOptions: ref(analystOptions),
				saveAsScope: ref("acme")
			})
		)
		expect(w.find(".n-modal-stub .n-select-stub").attributes("data-value")).toBe("acme")
		expect(w.find('[data-testid="rb-saveas-submit"]').attributes("disabled")).toBeUndefined()
	})

	it("an admin sees Shared first, and an admin's null scope reads as Shared", () => {
		const w = render(
			ctx({
				saveAsOpen: ref(true),
				saveName: ref("Mine"),
				scopeOptions: ref([{ label: "Shared (all customers)", value: "" }, ...analystOptions]),
				saveAsScope: ref(null)
			})
		)
		const opts = w.findAll(".n-modal-stub .sel-opt")
		expect(opts[0].text()).toBe("Shared (all customers)")
		expect(w.find(".n-modal-stub .n-select-stub").attributes("data-value")).toBe("")
		expect(w.find('[data-testid="rb-saveas-submit"]').attributes("disabled")).toBeUndefined()
	})

	it("a non-admin copying a shared playbook is told why it is a copy", () => {
		const w = render(
			ctx({
				isAdmin: ref(false),
				canUpdateInPlace: ref(false),
				pbStoredScope: ref(null),
				saveAsOpen: ref(true),
				saveName: ref("Shared copy"),
				scopeOptions: ref(analystOptions)
			})
		)
		expect(w.find('[data-testid="rb-saveas-shared-note"]').text()).toContain("Only an admin can change a shared playbook")
		expect(w.find('[data-testid="rb-saveas-submit"]').text()).toBe("Save copy")
	})

	it("a non-admin copying another analyst's playbook is told whose it is, in the modal and the button's title", () => {
		const w = render(
			ctx({
				isAdmin: ref(false),
				canUpdateInPlace: ref(false),
				pbStoredScope: ref("acme"),
				pbCreatedBy: ref("bob"),
				saveAsOpen: ref(true),
				saveName: ref("Bob copy"),
				saveAsScope: ref("acme"),
				scopeOptions: ref(analystOptions)
			})
		)
		const note = "Only bob or an admin can change this playbook; this saves your own copy."
		expect(w.find('[data-testid="rb-saveas-owner-note"]').text()).toBe(note)
		expect(w.find('[data-testid="rb-saveas-shared-note"]').exists()).toBe(false)
		expect(w.find('[data-testid="rb-save"]').attributes("title")).toBe(`Save as copy (Ctrl+S): ${note}`)
	})

	it("an analyst's own playbook shows no copy note and a plain title", () => {
		const w = render(ctx({ isAdmin: ref(false), canUpdateInPlace: ref(true), saveAsOpen: ref(true), saveAsScope: ref("acme"), scopeOptions: ref(analystOptions) }))
		expect(w.find('[data-testid="rb-saveas-owner-note"]').exists()).toBe(false)
		expect(w.find('[data-testid="rb-save"]').attributes("title")).toBe("Save (Ctrl+S)")
	})
})

describe("topBar approvals view (D38)", () => {
	function approvals(w: ReturnType<typeof render>) {
		return w.find('[data-testid="rb-approvals"]')
	}

	it("the Approvals button enters the queue and is pressed while it is shown; pressed again, it shows the editor", async () => {
		const c = ctx()
		const w = render(c)
		expect(approvals(w).text()).toContain("Approvals")
		expect(approvals(w).attributes("aria-pressed")).toBe("false")
		await approvals(w).trigger("click")
		expect(c.apps.enterApprovals).toHaveBeenCalledTimes(1)
		expect(c.apps.showEditor).not.toHaveBeenCalled()
		const shownCtx = ctx({ approvalsView: ref(true) })
		const shown = render(shownCtx)
		expect(approvals(shown).attributes("aria-pressed")).toBe("true")
		expect(approvals(shown).classes()).toContain("on")
		// the queue is a panel beside the editor: the playbook and its mode stay in the bar
		expect(shown.find('[data-testid="rb-mode"]').exists()).toBe(true)
		expect(shown.find(".rb-name-input").exists()).toBe(true)
		await approvals(shown).trigger("click")
		expect(shownCtx.apps.showEditor).toHaveBeenCalledTimes(1)
		expect(shownCtx.apps.enterApprovals).not.toHaveBeenCalled()
	})

	it("is offered in both modes and over a page", () => {
		expect(approvals(render(ctx({ mode: ref("run") }))).exists()).toBe(true)
		expect(approvals(render(ctx({ pageCovered: ref(true), libraryOpen: ref(true) }))).exists()).toBe(true)
		expect(approvals(render(ctx({ pageCovered: ref(true), appsView: ref(true) }))).exists()).toBe(true)
	})

	it("the badge shows how many approvals wait for this caller, the full number, and is absent at 0", () => {
		const none = render(ctx())
		expect(none.find(".rb-seg-badge").exists()).toBe(false)
		expect(approvals(none).attributes("aria-label")).toBe("Approvals, 0 waiting for your decision")
		const some = render(ctx({ approvalsQueue: { badge: ref(127), badgeMore: ref(false) } }))
		expect(some.find(".rb-seg-badge").text()).toBe("127")
		expect(approvals(some).find(".rb-seg-badge").attributes("aria-hidden")).toBe("true")
		expect(approvals(some).attributes("aria-label")).toBe("Approvals, 127 waiting for your decision")
		const one = render(ctx({ approvalsQueue: { badge: ref(1), badgeMore: ref(false) } }))
		expect(approvals(one).attributes("aria-label")).toBe("Approvals, 1 waiting for your decision")
	})

	it("sBD-10: reads N+ and 'more than N' when the server listed only the newest approvals", () => {
		const more = render(ctx({ approvalsQueue: { badge: ref(200), badgeMore: ref(true) } }))
		expect(more.find(".rb-seg-badge").text()).toBe("200+")
		expect(approvals(more).attributes("aria-label")).toBe("Approvals, more than 200 waiting for your decision")
		const none = render(ctx({ approvalsQueue: { badge: ref(0), badgeMore: ref(true) } }))
		expect(none.find(".rb-seg-badge").exists()).toBe(false)
	})
})

describe("topBar waiting run (CF-D1)", () => {
	const awaiting = { run_id: "r1", status: "awaiting_approval", nodes: [{ node_id: "q1", node_type: "velociraptor_quarantine", status: "awaiting_approval" }] }

	it("shows the waiting banner and its Refresh while the run on screen waits on a person", async () => {
		const refreshRun = vi.fn()
		const w = render(ctx({ runId: ref("r1"), runStatus: ref(awaiting), deciding: ref(null), lastPollAt: ref(Date.now()), refreshRun }))
		const refresh = w.find("[data-testid=rb-run-waiting-refresh]")
		expect(refresh.exists()).toBe(true)
		await refresh.trigger("click")
		expect(refreshRun).toHaveBeenCalledTimes(1)
	})

	it("has no waiting banner once the run has finished", () => {
		const w = render(ctx({ runId: ref("r1"), runStatus: ref({ run_id: "r1", status: "completed", nodes: [] }) }))
		expect(w.find("[data-testid=rb-run-waiting]").exists()).toBe(false)
	})
})

describe("topBar Save shortcuts reach the builder's guarded saves (RB-38)", () => {
	it("enter in the Save as name calls saveAsCopy with the typed name, once per Enter", async () => {
		const saveAsCopy = vi.fn()
		const w = render(ctx({ saveAsOpen: ref(true), saveName: ref("Typed"), saveAsCopy }))
		const input = w.findAll(".n-input-stub").find(i => i.attributes("id") === "rb-saveas-name")
		if (!input) throw new Error("Save as name field not found")
		await input.trigger("keyup", { key: "Enter" })
		await input.trigger("keyup", { key: "Enter" })
		expect(saveAsCopy).toHaveBeenCalledTimes(2)
		expect(saveAsCopy).toHaveBeenCalledWith("Typed")
	})

	it("ctrl/Cmd+S with Save as open still calls saveOrSaveAs (which submits it), never openSaveAs", () => {
		const saveOrSaveAs = vi.fn()
		const openSaveAs = vi.fn()
		render(ctx({ saveAsOpen: ref(true), saveName: ref("Typed"), saveOrSaveAs, openSaveAs }))
		window.dispatchEvent(new KeyboardEvent("keydown", { key: "s", metaKey: true, cancelable: true }))
		expect(saveOrSaveAs).toHaveBeenCalledTimes(1)
		expect(openSaveAs).not.toHaveBeenCalled()
	})
})
