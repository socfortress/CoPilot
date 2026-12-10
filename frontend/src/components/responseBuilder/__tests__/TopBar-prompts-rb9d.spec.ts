/**
 * RB-9D: the top bar's Approvals button counts the prompts waiting for this caller's answer in a badge of its own
 * ("3 prompts", in another tint), never added to the approvals' count, and its name says so; with no prompts, or a
 * context without them, the button reads exactly as before.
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

function seg(w: ReturnType<typeof render>, text: string) {
	const b = w.findAll(".rb-seg button").find(x => x.text().includes(text))
	if (!b) throw new Error(`no ${text} button`)
	return b
}

describe("topBar prompts badge (RB-9D)", () => {
	it("shows the prompts apart from the approvals, in words, and names them in the button's label", () => {
		const w = render(ctx({ approvalsQueue: { badge: ref(1), badgeMore: ref(false), promptBadge: ref(3), promptBadgeMore: ref(false) } }))
		const badges = w.findAll(".rb-seg-badge")
		expect(badges.map(b => b.text())).toEqual(["1", "3 prompts"])
		expect(w.find(".rb-seg-badge--prompt").text()).toBe("3 prompts")
		expect(seg(w, "Approvals").attributes("aria-label")).toBe("Approvals, 1 waiting for your decision, 3 prompts waiting for your answer")
	})

	it("says 'more than' when only the newest prompts were listed", () => {
		const w = render(ctx({ approvalsQueue: { badge: ref(0), badgeMore: ref(false), promptBadge: ref(200), promptBadgeMore: ref(true) } }))
		expect(w.find(".rb-seg-badge--prompt").text()).toBe("200+ prompts")
		expect(seg(w, "Approvals").attributes("aria-label")).toBe("Approvals, 0 waiting for your decision, more than 200 prompts waiting for your answer")
	})

	it("reads exactly as before with no prompts, or without the prompt count in the context", () => {
		const zero = render(ctx({ approvalsQueue: { badge: ref(2), badgeMore: ref(false), promptBadge: ref(0), promptBadgeMore: ref(false) } }))
		expect(zero.find(".rb-seg-badge--prompt").exists()).toBe(false)
		expect(seg(zero, "Approvals").attributes("aria-label")).toBe("Approvals, 2 waiting for your decision")
		const old = render(ctx({ approvalsQueue: { badge: ref(2), badgeMore: ref(false) } }))
		expect(old.find(".rb-seg-badge--prompt").exists()).toBe(false)
		expect(seg(old, "Approvals").attributes("aria-label")).toBe("Approvals, 2 waiting for your decision")
	})
})
