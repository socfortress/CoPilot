/**
 * RB-5D / RB-6D: the Build pane's End view says why a run ended when its status word can't: a failed run reads
 * "Failed · …" with the engine's fixed reason under it; a live run whose waiting blocks a resume skipped for a changed
 * endpoint mode reads "Stopped: endpoint mode changed · …" in the warning tone with its reason; a clean run has no
 * reason line.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { ENGINE_FAILED_REASON, ENGINE_FAILED_SUMMARY, MODE_CHANGED_SKIP_SUMMARY, MODE_CHANGED_STOP_REASON } from "../blockView"
import BuildPane from "../BuildPane.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("../AppsBrowser.vue", () => ({ default: defineComponent({ name: "AppsBrowser", setup: () => () => h("div", { class: "apps-stub" }) }) }))
vi.mock("../BlockConfig.vue", () => ({ default: defineComponent({ name: "BlockConfig", setup: () => () => h("div", { class: "cfg-stub" }) }) }))
vi.mock("../RunInputsPanel.vue", () => ({ default: defineComponent({ name: "RunInputsPanel", setup: () => () => h("div", { class: "ri-stub" }) }) }))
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

function ctx(runStatus: Record<string, unknown>) {
	return {
		leftView: ref("end"),
		selectedNode: ref(null),
		selectedId: ref<string | null>(null),
		cat: {},
		addAfterLabel: ref(null),
		addEntry: vi.fn(),
		running: ref(false),
		runProgress: ref(null),
		runStatus: ref(runStatus),
		runId: ref("run_abc"),
		runAlertId: ref<number | null>(null),
		summaryButton: ref("idle"),
		summaryButtonLabel: ref("Post summary"),
		summaryPostedHint: ref(""),
		postingSummary: ref(false),
		postSummary: vi.fn(),
		chips: ref([]),
		openDebugger: vi.fn()
	}
}

function render(runStatus: Record<string, unknown>) {
	return mount(BuildPane, { global: { provide: { [BuilderKey]: ctx(runStatus) } } })
}

const base = { created_by: "alice", alert_id: null, created_at: null, completed_at: null, dry_run: false }

describe("buildPane End view: how a run ended (RB-5D / RB-6D)", () => {
	it("a failed run shows its status line and the engine's fixed reason", () => {
		const w = render({
			...base,
			status: "failed",
			ok_count: 0,
			node_count: 3,
			nodes: [{ node_id: "a", node_type: "format", status: "cancelled", summary: ENGINE_FAILED_SUMMARY }]
		})
		expect(w.find(".rb-end-status").text()).toContain("Failed · 0 of 3 succeeded")
		const reason = w.find("[data-testid=rb-end-reason]")
		expect(reason.exists()).toBe(true)
		expect(reason.text()).toBe(ENGINE_FAILED_REASON)
		expect(reason.classes()).toContain("tone-error")
	})

	it("a run stopped by a changed endpoint mode reads the stop line in the warning tone, with its reason", () => {
		const w = render({
			...base,
			status: "completed",
			ok_count: 1,
			node_count: 2,
			nodes: [
				{ node_id: "a", node_type: "format", status: "ok", summary: "" },
				{ node_id: "q", node_type: "velociraptor_quarantine", status: "skipped", summary: MODE_CHANGED_SKIP_SUMMARY }
			]
		})
		const line = w.find(".rb-end-status")
		expect(line.text()).toContain("Stopped: endpoint mode changed · 1 of 2 succeeded")
		expect(line.classes()).toContain("tone-warning")
		expect(w.text()).not.toContain("Completed")
		const reason = w.find("[data-testid=rb-end-reason]")
		expect(reason.text()).toBe(MODE_CHANGED_STOP_REASON)
		expect(reason.classes()).toContain("tone-warning")
	})

	it("a clean completed run has no reason line", () => {
		const w = render({ ...base, status: "completed", ok_count: 1, node_count: 1, nodes: [{ node_id: "a", node_type: "format", status: "ok", summary: "" }] })
		expect(w.find(".rb-end-status").text()).toContain("Completed")
		expect(w.find("[data-testid=rb-end-reason]").exists()).toBe(false)
	})
})
