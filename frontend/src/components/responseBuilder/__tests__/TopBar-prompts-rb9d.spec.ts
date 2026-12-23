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

function render(c: Record<string, unknown>) {
	return mount(TopBar, { global: { provide: { [BuilderKey]: c } } })
}

function approvals(w: ReturnType<typeof render>) {
	return w.find("[data-testid=\"rb-approvals\"]")
}

describe("topBar prompts badge (RB-9D)", () => {
	it("shows the prompts apart from the approvals, in words, and names them in the button's label", () => {
		const w = render(ctx({ approvalsQueue: { badge: ref(1), badgeMore: ref(false), promptBadge: ref(3), promptBadgeMore: ref(false) } }))
		const badges = approvals(w).findAll(".rb-seg-badge")
		expect(badges.map(b => b.text())).toEqual(["1", "3 prompts"])
		// decoration: the button's name says them in words
		for (const b of badges) expect(b.attributes("aria-hidden")).toBe("true")
		expect(w.find(".rb-seg-badge--prompt").text()).toBe("3 prompts")
		expect(approvals(w).attributes("aria-label")).toBe("Approvals, 1 waiting for your decision, 3 prompts waiting for your answer")
	})

	it("says 'more than' when only the newest prompts were listed", () => {
		const w = render(ctx({ approvalsQueue: { badge: ref(0), badgeMore: ref(false), promptBadge: ref(200), promptBadgeMore: ref(true) } }))
		expect(w.find(".rb-seg-badge--prompt").text()).toBe("200+ prompts")
		expect(approvals(w).attributes("aria-label")).toBe("Approvals, 0 waiting for your decision, more than 200 prompts waiting for your answer")
	})

	it("reads exactly as before with no prompts, or without the prompt count in the context", () => {
		const zero = render(ctx({ approvalsQueue: { badge: ref(2), badgeMore: ref(false), promptBadge: ref(0), promptBadgeMore: ref(false) } }))
		expect(zero.find(".rb-seg-badge--prompt").exists()).toBe(false)
		expect(approvals(zero).attributes("aria-label")).toBe("Approvals, 2 waiting for your decision")
		const old = render(ctx({ approvalsQueue: { badge: ref(2), badgeMore: ref(false) } }))
		expect(old.find(".rb-seg-badge--prompt").exists()).toBe(false)
		expect(approvals(old).attributes("aria-label")).toBe("Approvals, 2 waiting for your decision")
	})
})
