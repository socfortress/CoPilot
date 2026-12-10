/**
 * SH11: the Add pane hands the editor's run-inputs opener to the Apps & Actions browser (so a Shuffle status naming no
 * customer can offer "Open Start · run inputs"); a context without it still mounts, offering nothing.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BuildPane from "../BuildPane.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("../AppsBrowser.vue", () => ({
	default: defineComponent({
		name: "AppsBrowser",
		props: { catalog: Object, addAfterLabel: String, openRunInputs: Function },
		setup: p => () =>
			h("button", { class: "apps-stub", "data-has-opener": p.openRunInputs ? "yes" : "no", onClick: () => (p.openRunInputs as (() => void) | undefined)?.() })
	})
}))
vi.mock("../BlockConfig.vue", () => ({ default: defineComponent({ name: "BlockConfig", setup: () => () => h("div", { class: "cfg-stub" }) }) }))
vi.mock("../RunInputsPanel.vue", () => ({
	default: defineComponent({ name: "RunInputsPanel", setup: () => () => h("div", { class: "ri-stub" }, "run inputs") })
}))
vi.mock("../Breakable.vue", () => ({
	default: defineComponent({ name: "Breakable", props: { text: String, mono: Boolean }, setup: p => () => h("span", {}, p.text) })
}))
vi.mock("naive-ui", () => ({
	NButton: defineComponent({
		name: "NButton",
		emits: ["click"],
		setup: (_p, { slots, emit }) => () => h("button", { class: "n-button-stub", onClick: () => emit("click") }, slots.default?.())
	}),
	useMessage: () => ({ success() {}, error() {}, info() {}, warning() {} })
}))

function ctx(over: Record<string, unknown> = {}) {
	return {
		leftView: ref("add"),
		selectedNode: ref(null),
		selectedId: ref<string | null>(null),
		cat: {},
		addAfterLabel: ref(null),
		addEntry: vi.fn(),
		running: ref(false),
		runProgress: ref<{ done: number; total: number } | null>(null),
		runStatus: ref<Record<string, unknown> | null>(null),
		runId: ref<string | null>(null),
		runAlertId: ref<number | null>(null),
		summaryButton: ref("idle"),
		summaryButtonLabel: ref("Post summary"),
		summaryPostedHint: ref(""),
		postingSummary: ref(false),
		postSummary: vi.fn(),
		chips: ref<{ key: string; icon: string; text: string }[]>([]),
		openDebugger: vi.fn(),
		...over
	}
}

function render(c: Record<string, unknown>) {
	return mount(BuildPane, { global: { provide: { [BuilderKey]: c } } })
}

describe("buildPane: Start · run inputs from the browser (SH11)", () => {
	it("passes openRunInputs from the context to the browser", async () => {
		const openRunInputs = vi.fn()
		const w = render(ctx({ openRunInputs }))
		const stub = w.find(".apps-stub")
		expect(stub.attributes("data-has-opener")).toBe("yes")
		await stub.trigger("click")
		expect(openRunInputs).toHaveBeenCalledTimes(1)
	})

	it("a context without it still mounts, and the browser gets none", () => {
		const w = render(ctx())
		expect(w.find(".apps-stub").attributes("data-has-opener")).toBe("no")
	})
})
