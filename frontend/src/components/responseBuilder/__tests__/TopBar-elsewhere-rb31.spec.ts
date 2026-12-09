/**
 * RB-31: the toolbar's Issues chip when the last Validate was for another customer or alert than a launch sends (its
 * Shuffle issues held back): an amber "Checked elsewhere", never "Issues: nothing listed"; its accessible name starts
 * with the visible text and carries the sentence; the popover says it in place of "Nothing left".
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import TopBar from "../TopBar.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { "class": "icon-stub", "data-icon": p.name }) })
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

const SENTENCE =
	"Checked for customer acme (no alert), but a launch sends no alert or customer. Shuffle blocks are checked for the customer and alert they run for: set them in Run inputs, or validate again for this launch. 1 Shuffle issue found then shows again once Run inputs match."

function chip(w: ReturnType<typeof render>) {
	return w.find(".rb-issues-chip")
}

describe("topBar Issues chip when checked for another customer or alert (RB-31)", () => {
	it("shows the chip with no issue listed, amber, saying it was checked elsewhere", () => {
		const w = render(ctx({ issueCheckedElsewhere: ref(SENTENCE) }))
		const c = chip(w)
		expect(c.exists()).toBe(true)
		expect(c.text()).toBe("Checked elsewhere")
		expect(c.classes()).toContain("sev-warning")
		expect(c.find(".icon-stub").attributes("data-icon")).toBe("carbon:warning-alt")
		expect(c.attributes("aria-label")).toBe(`Checked elsewhere: ${SENTENCE}`)
		expect(c.attributes("aria-label")).not.toContain("nothing listed")
	})

	it("says it in the popover, in place of 'Nothing left'", () => {
		const w = render(ctx({ issueCheckedElsewhere: ref(SENTENCE), issuesOpen: ref(true) }))
		expect(w.find("[data-test=\"issues-elsewhere\"]").text()).toContain("Checked for customer acme (no alert)")
	})

	it("issues listed still win over it", () => {
		const issue = { nodeId: "a", name: "a", kind: "error", detail: "Required", severity: "error", code: "missing_input" }
		const w = render(ctx({ issueCheckedElsewhere: ref(SENTENCE), issues: ref([issue]), issueCount: ref(1) }))
		expect(chip(w).text()).toBe("1 issue")
	})

	it("without it (or with an older context) the chip reads as before", () => {
		expect(render(ctx({ issueCheckedElsewhere: ref(null) })).find(".rb-issues-chip").exists()).toBe(false)
		expect(render(ctx()).find(".rb-issues-chip").exists()).toBe(false)
		const w = render(ctx({ issuesOpen: ref(true) }))
		expect(chip(w).text()).toBe("Issues")
		expect(chip(w).attributes("aria-label")).toBe("Issues: nothing listed; validate again to confirm")
	})
})
