/**
 * TopBar (D18): the identity top bar. The dirty dot shows only when dirty; the primary Save (and Ctrl/Cmd+S)
 * calls saveOrSaveAs (the context decides PUT-in-place vs Save as); the Save dropdown's "Save as copy" opens
 * Save as and "Export JSON" exports; the Save-as modal's button calls saveAsCopy; the Issues chip lists the
 * issues and selecting one calls selectIssueBlock; the name field caps at 120 with maxlength (never a slice).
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
			h("input", { class: "n-input-stub", maxlength: p.maxlength, value: p.value, onInput: (e: any) => emit("update:value", e.target.value) })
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

	it("the Save dropdown opens Save as and exports JSON", async () => {
		const openSaveAs = vi.fn()
		const exportJson = vi.fn()
		const w = render(ctx({ openSaveAs, exportJson }))
		await w.find('.dd-opt[data-key="saveas"]').trigger("click")
		expect(openSaveAs).toHaveBeenCalledTimes(1)
		await w.find('.dd-opt[data-key="export"]').trigger("click")
		expect(exportJson).toHaveBeenCalledTimes(1)
	})

	it("the Save-as modal's button calls saveAsCopy with the typed name", async () => {
		const saveAsCopy = vi.fn()
		const w = render(ctx({ saveAsOpen: ref(true), saveName: ref("A copy"), saveAsCopy }))
		const save = w.findAll(".n-button-stub").find(b => b.text().trim() === "Save copy")
		if (!save) throw new Error("Save copy button not found")
		await save.trigger("click")
		expect(saveAsCopy).toHaveBeenCalledWith("A copy")
	})

	it("the Issues chip lists the issues and selecting one calls selectIssueBlock", async () => {
		const selectIssueBlock = vi.fn()
		const issues = ref([
			{ nodeId: "n1", name: "block-one", kind: "missing-input", detail: "Action" },
			{ nodeId: "n2", name: "dec", kind: "no-branch", detail: "No True / False branch" }
		])
		const w = render(ctx({ issues, issueCount: ref(2), selectIssueBlock }))
		const rows = w.findAll(".rb-issue-row")
		expect(rows.length).toBe(2)
		expect(w.text()).toContain("block-one")
		await rows[1].trigger("click")
		expect(selectIssueBlock).toHaveBeenCalledWith("n2")
	})

	it("the gear opens settings and Launch is guarded", async () => {
		const settingsOpen = ref(false)
		const launchGuarded = vi.fn()
		const w = render(ctx({ settingsOpen, launchGuarded }))
		const gear = w.findAll(".n-button-stub").find(b => b.text().includes("Settings"))
		await gear?.trigger("click")
		expect(settingsOpen.value).toBe(true)
		const launchBtn = w.findAll(".n-button-stub").find(b => b.text().trim() === "Launch")
		await launchBtn?.trigger("click")
		expect(launchGuarded).toHaveBeenCalledTimes(1)
	})
})

describe("topBar issues (D22)", () => {
	it("the ⋯ menu's Validate playbook calls validateNow", async () => {
		const validateNow = vi.fn()
		const w = render(ctx({ validateNow }))
		await w.find('.dd-opt[data-key="validate"]').trigger("click")
		expect(validateNow).toHaveBeenCalledTimes(1)
	})

	it("with no issues the chip reads 'No issues' only after a clean Validate", () => {
		const clean = render(ctx({ issueCheckedClean: ref(true) }))
		const chip = clean.find(".rb-issues-chip")
		expect(chip.exists()).toBe(true)
		expect(chip.classes()).toContain("sev-clean")
		expect(chip.text()).toContain("No issues")
		expect(clean.text()).toContain("No issues found")
		expect(render(ctx()).find(".rb-issues-chip").exists()).toBe(false)
	})

	it("an empty list with nothing vouching for it is a neutral 'Issues' chip, never the green clean state", () => {
		// the panel open with every issue fixed since the check (or a refusal whose issues all went stale)
		const w = render(ctx({ issuesOpen: ref(true) }))
		const chip = w.find(".rb-issues-chip")
		expect(chip.exists()).toBe(true)
		expect(chip.classes()).toContain("sev-neutral")
		expect(chip.classes()).not.toContain("sev-clean")
		expect(chip.text()).toContain("Issues")
		expect(chip.text()).not.toContain("No issues")
		expect(chip.attributes("aria-label")).toContain("validate again")
	})

	it("a clean Validate with a sub-playbook reads 'Checked' (neutral) and says sub-playbooks are checked at launch", () => {
		const w = render(ctx({ issueCheckPartial: ref(true) }))
		const chip = w.find(".rb-issues-chip")
		expect(chip.classes()).toContain("sev-neutral")
		expect(chip.text()).toContain("Checked")
		expect(chip.attributes("aria-label")).toBe("No issues in this graph; sub-playbooks are checked at launch")
	})

	it("a warnings-only list paints the chip amber; an error keeps it red", () => {
		const warn = ref([{ key: "w", nodeId: "n1", name: "loop", kind: "server", detail: "A write block inside a for-each may act once per item.", severity: "warning", code: "write_in_foreach" }])
		const w = render(ctx({ issues: warn, issueCount: ref(1) }))
		expect(w.find(".rb-issues-chip").classes()).toContain("sev-warning")
		const err = ref([{ key: "e", nodeId: "n1", name: "act", kind: "server", detail: "x", severity: "error", code: "data_cycle" }])
		expect(render(ctx({ issues: err, issueCount: ref(1) })).find(".rb-issues-chip").classes()).not.toContain("sev-warning")
	})

	it("lists a server issue with its code, and selecting it calls selectIssueBlock", async () => {
		const selectIssueBlock = vi.fn()
		const issues = ref([
			{
				key: "s",
				nodeId: "act",
				name: "copilot_action_1",
				kind: "server",
				detail: "This choice input must be a fixed value, not another block's output.",
				severity: "error",
				code: "select_must_be_literal",
				input: "action_name",
				inputLabel: "CoPilot Action"
			}
		])
		const w = render(ctx({ issues, issueCount: ref(1), selectIssueBlock }))
		expect(w.text()).toContain("select_must_be_literal")
		expect(w.text()).toContain("Input: CoPilot Action (action_name)")
		await w.find(".rb-issue-row").trigger("click")
		expect(selectIssueBlock).toHaveBeenCalledWith("act")
	})
})

// D23 + D31: the top bar's blast-radius chips render in their tone (a close red, egress amber), in full.
describe("topBar blast radius tones (D23, D31)", () => {
	it("renders a close in red and egress in amber", () => {
		const chips = ref([
			{ key: "closes-alert", tone: "error", text: "Closes the alert", icon: "carbon:close-outline" },
			{ key: "egress-indicators", tone: "warning", text: "Sends indicators to: VirusTotal, OpenCTI", icon: "carbon:data-share" }
		])
		const w = render(ctx({ chips }))
		const close = w.findAll(".rb-blast-chip").find(c => c.text() === "Closes the alert")
		expect(close?.classes()).toContain("tone-error")
		const egress = w.findAll(".rb-blast-chip").find(c => c.text() === "Sends indicators to: VirusTotal, OpenCTI")
		expect(egress?.classes()).toContain("tone-warning")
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

// D33: Cancel run shows only when the server says this analyst may cancel (can_cancel), and calls cancelRun.
describe("topBar Cancel run (D33)", () => {
	it("renders only with canCancelRun true", () => {
		const has = (w: ReturnType<typeof render>) => w.findAll(".n-button-stub").some(b => b.text().trim() === "Cancel run")
		expect(has(render(ctx()))).toBe(false)
		expect(has(render(ctx({ canCancelRun: ref(false), deciding: ref(null) })))).toBe(false)
		expect(has(render(ctx({ canCancelRun: ref(true), deciding: ref(null), cancelRun: vi.fn() })))).toBe(true)
	})

	it("calls cancelRun, and is disabled while another decision is being sent", async () => {
		const cancelRun = vi.fn()
		const w = render(ctx({ canCancelRun: ref(true), deciding: ref(null), cancelRun }))
		const btn = w.findAll(".n-button-stub").find(b => b.text().trim() === "Cancel run")
		await btn?.trigger("click")
		expect(cancelRun).toHaveBeenCalledTimes(1)
		const busy = render(ctx({ canCancelRun: ref(true), deciding: ref({ nodeId: "", kind: "resume" }), cancelRun }))
		expect(busy.findAll(".n-button-stub").find(b => b.text().trim() === "Cancel run")?.attributes("disabled")).toBeDefined()
	})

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
	function seg(w: ReturnType<typeof render>, text: string) {
		const b = w.findAll(".rb-seg button").find(x => x.text().includes(text))
		if (!b) throw new Error(`no ${text} button`)
		return b
	}

	it("the Approvals segment enters the queue and is pressed while it is shown; Editor is not pressed while covered", async () => {
		const c = ctx()
		const w = render(c)
		expect(seg(w, "Approvals").attributes("aria-pressed")).toBe("false")
		expect(seg(w, "Editor").attributes("aria-pressed")).toBe("true")
		await seg(w, "Approvals").trigger("click")
		expect((c.apps as { enterApprovals: ReturnType<typeof vi.fn> }).enterApprovals).toHaveBeenCalledTimes(1)
		const shown = render(ctx({ approvalsView: ref(true), editorCovered: ref(true) }))
		expect(seg(shown, "Approvals").attributes("aria-pressed")).toBe("true")
		expect(seg(shown, "Editor").attributes("aria-pressed")).toBe("false")
		expect(seg(shown, "Apps").attributes("aria-pressed")).toBe("false")
	})

	it("the badge shows how many approvals wait for this caller, the full number, and is absent at 0", () => {
		const none = render(ctx())
		expect(none.find(".rb-seg-badge").exists()).toBe(false)
		expect(seg(none, "Approvals").attributes("aria-label")).toBe("Approvals, 0 waiting for your decision")
		const some = render(ctx({ approvalsQueue: { badge: ref(127), badgeMore: ref(false) } }))
		expect(some.find(".rb-seg-badge").text()).toBe("127")
		expect(seg(some, "Approvals").attributes("aria-label")).toBe("Approvals, 127 waiting for your decision")
		const one = render(ctx({ approvalsQueue: { badge: ref(1), badgeMore: ref(false) } }))
		expect(seg(one, "Approvals").attributes("aria-label")).toBe("Approvals, 1 waiting for your decision")
	})

	it("sBD-10: reads N+ and 'more than N' when the server listed only the newest approvals", () => {
		const more = render(ctx({ approvalsQueue: { badge: ref(200), badgeMore: ref(true) } }))
		expect(more.find(".rb-seg-badge").text()).toBe("200+")
		expect(seg(more, "Approvals").attributes("aria-label")).toBe("Approvals, more than 200 waiting for your decision")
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

describe("topBar Post summary (CF-5)", () => {
	it("offers Post summary when ready and reads who posted it, as text with the UTC time in its title, once posted", () => {
		const ready = render(ctx({ summaryButton: ref("ready"), summaryButtonLabel: ref("Post summary"), runAlertId: ref(17) }))
		const offer = ready.findAll(".n-button-stub").find(b => b.text().includes("Post summary"))
		if (!offer) throw new Error("Post summary button not found")
		expect(offer.attributes("disabled")).toBeUndefined()
		expect(offer.attributes("title")).toBe("Posts a customer-visible comment on alert #17")
		expect(ready.find("[data-testid=rb-summary-posted]").exists()).toBe(false)

		const posted = render(
			ctx({
				summaryButton: ref("posted"),
				summaryButtonLabel: ref("Summary posted by alice at 2026-11-24 10:00:00.000"),
				summaryPostedHint: ref("Posted to alert #17 by alice at 2026-11-24T10:00:00.000Z"),
				runAlertId: ref(17)
			})
		)
		// No button at all once posted: nothing to click, and no tooltip claiming it would post a comment.
		expect(posted.findAll(".n-button-stub").some(b => b.text().includes("summary") || b.text().includes("Summary"))).toBe(false)
		const done = posted.find("[data-testid=rb-summary-posted]")
		expect(done.exists()).toBe(true)
		expect(done.text()).toContain("Summary posted by alice at 2026-11-24 10:00:00.000")
		expect(done.attributes("title")).toBe("Posted to alert #17 by alice at 2026-11-24T10:00:00.000Z")
	})

	it("lets the posted text wrap: it is no nowrap button and carries no ellipsis", () => {
		const long = `Summary posted by ${"a.very.long.sso.username".repeat(4)}@example.com at 2026-11-24 10:00:00.000`
		const w = render(ctx({ summaryButton: ref("posted"), summaryButtonLabel: ref(long), runAlertId: ref(17) }))
		const done = w.find("[data-testid=rb-summary-posted]")
		expect(done.element.tagName).toBe("SPAN")
		expect(done.classes()).toContain("rb-summary-posted")
		expect(done.text()).toBe(long)
	})

	it("shows no summary button while it is hidden", () => {
		const w = render(ctx({ summaryButton: ref("hidden") }))
		expect(w.findAll(".n-button-stub").some(b => b.text().includes("Summary posted") || b.text().includes("Post summary"))).toBe(false)
	})
})

// DE-P1: the alert chip carries the alert id and opens the run inputs through a real button (never a form submit).
// RB-14: the chip holds two controls, the id (a link to the alert's page, AlertLink) and that button.
describe("topBar alert chip (DE-P1)", () => {
	it("carries the alert id and a type=button that shows the run inputs", async () => {
		const c = ctx({ alertSummary: ref({ alert_id: 42, alert_name: "Suspicious logon", customer_code: "acme" }) })
		const w = render(c)
		const chip = w.find(".rb-alert-chip")
		expect(chip.exists()).toBe(true)
		expect(chip.text()).toContain("#42")
		const open = chip.find(".rb-alert-chip-open")
		expect(open.element.tagName).toBe("BUTTON")
		expect(open.attributes("type")).toBe("button")
		expect(open.text()).toContain("Suspicious logon")
		await open.trigger("click")
		expect(c.showRunInputs).toHaveBeenCalledTimes(1)
	})

	// RB-14 (review): the button's accessible name starts with its visible label (no aria-label replacing it), and an
	// alert without a name still gets a visible, clickable label.
	it("names the button by its visible label, and shows 'Run inputs' for an alert without a name", async () => {
		const c = ctx({ alertSummary: ref({ alert_id: 42, alert_name: "Suspicious logon", customer_code: "acme" }) })
		const w = render(c)
		const open = w.find(".rb-alert-chip-open")
		expect(open.attributes("aria-label")).toBeUndefined()
		expect(open.text()).toBe("Suspicious logon: show the run inputs")
		for (const name of ["", "   "]) {
			const c2 = ctx({ alertSummary: ref({ alert_id: 7, alert_name: name, customer_code: "acme" }) })
			const w2 = render(c2)
			const b = w2.find(".rb-alert-chip-open")
			expect(b.find(".rb-alert-chip-name").text()).toBe("Run inputs")
			await b.trigger("click")
			expect(c2.showRunInputs).toHaveBeenCalledTimes(1)
		}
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
