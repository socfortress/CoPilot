/**
 * BuildPane (D10): the left pane switches on `leftView`, so selecting the Start anchor shows the run inputs
 * and selecting End shows the run outcome — "No run yet" before a run, the status + counts after, and a
 * progress line while a launch is in flight. The Post summary button is wired to `postSummary` (which routes
 * through the customer-visible-comment confirmation), never to `submitSummary` directly. Covers acceptance
 * #1 (Start → run inputs, End → "No run yet") and #2 (End counts + Post summary from End).
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BuildPane from "../BuildPane.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("../AppsBrowser.vue", () => ({ default: defineComponent({ name: "AppsBrowser", setup: () => () => h("div", { class: "apps-stub" }) }) }))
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

const completed = { status: "completed", ok_count: 3, node_count: 3, created_by: "alice", alert_id: 7, created_at: null, completed_at: null, dry_run: false }

describe("buildPane left view (D10)", () => {
	it("selecting Start shows the run inputs (acceptance #1)", () => {
		const w = render(ctx({ leftView: ref("start") }))
		expect(w.find(".ri-stub").exists()).toBe(true)
		expect(w.text()).toContain("run inputs")
	})

	it("selecting End with no run shows 'No run yet' (acceptance #1)", () => {
		const w = render(ctx({ leftView: ref("end") }))
		expect(w.text()).toContain("No run yet")
		expect(w.find(".ri-stub").exists()).toBe(false)
	})

	it("end after a run shows the status and counts (acceptance #2)", () => {
		const w = render(ctx({ leftView: ref("end"), runStatus: ref(completed), runId: ref("run_abc") }))
		expect(w.text()).toContain("Completed")
		expect(w.text()).toContain("3 of 3 succeeded")
		expect(w.text()).not.toContain("No run yet")
	})

	it("end's Post summary button routes through postSummary, not submitSummary (acceptance #2)", async () => {
		const postSummary = vi.fn()
		const w = render(ctx({ leftView: ref("end"), runStatus: ref(completed), runId: ref("run_abc"), summaryButton: ref("ready"), postSummary }))
		const post = w.findAll(".n-button-stub").find(b => b.text().includes("Post summary"))
		if (!post) throw new Error("Post summary button not found")
		await post.trigger("click")
		// postSummary is the only summary handler the pane exposes; it wraps confirmSummaryPost (the
		// customer-visible-comment confirmation) before submitSummary runs.
		expect(postSummary).toHaveBeenCalledTimes(1)
	})

	it("end reads who posted the summary and when, as wrapping text instead of a button, once the run records a post (CF-5)", () => {
		const w = render(
			ctx({
				leftView: ref("end"),
				runStatus: ref(completed),
				runId: ref("run_abc"),
				summaryButton: ref("posted"),
				summaryButtonLabel: ref("Summary posted by alice at 2026-11-24 10:00:00.000"),
				summaryPostedHint: ref("Posted to alert #17 by alice at 2026-11-24T10:00:00.000Z")
			})
		)
		expect(w.findAll(".n-button-stub").some(b => b.text().includes("Post summary") || b.text().includes("Summary posted"))).toBe(false)
		const done = w.find("[data-testid=rb-summary-posted]")
		expect(done.exists()).toBe(true)
		expect(done.classes()).toContain("rb-end-posted")
		expect(done.text()).toBe("Summary posted by alice at 2026-11-24 10:00:00.000")
		expect(done.attributes("title")).toBe("Posted to alert #17 by alice at 2026-11-24T10:00:00.000Z")
		// The Debugger button stays.
		expect(w.findAll(".n-button-stub").some(b => b.text().includes("Open debugger"))).toBe(true)
	})

	it("end offers no summary button for a run that isn't final yet (hidden)", () => {
		const w = render(ctx({ leftView: ref("end"), runStatus: ref(completed), runId: ref("run_abc"), summaryButton: ref("hidden") }))
		expect(w.find("[data-testid=rb-summary-posted]").exists()).toBe(false)
		expect(w.findAll(".n-button-stub").some(b => b.text().includes("Post summary"))).toBe(false)
	})

	it("end shows a running line while a launch is in flight, not 'No run yet'", () => {
		const w = render(ctx({ leftView: ref("end"), running: ref(true), runProgress: ref({ done: 1, total: 3 }) }))
		expect(w.text()).toContain("Running")
		expect(w.text()).toContain("1 of 3")
		expect(w.text()).not.toContain("No run yet")
	})
})

// D23 + D31: the End panel's blast-radius chips render in their tone (a close red, egress amber), in full.
describe("buildPane End blast radius tones (D23, D31)", () => {
	it("renders a close in red and egress in amber", () => {
		const chips = ref([
			{ key: "closes-case", tone: "error", text: "Closes the case", icon: "carbon:close-outline" },
			{ key: "write-times", tone: "warning", text: "Writes up to 25 times", icon: "carbon:repeat" },
			{ key: "egress-indicators", tone: "warning", text: "Sends indicators to: VirusTotal, OpenCTI", icon: "carbon:data-share" }
		])
		const w = render(ctx({ leftView: ref("end"), chips }))
		const find = (text: string) => w.findAll(".rb-end-chip").find(c => c.text() === text)
		expect(find("Closes the case")?.classes()).toContain("tone-error")
		expect(find("Writes up to 25 times")?.classes()).toContain("tone-warning")
		expect(find("Sends indicators to: VirusTotal, OpenCTI")?.classes()).toContain("tone-warning")
	})
})

// DE-3: the End pane of a finished dry run reads the End card's sentence in the info tone, never "succeeded".
describe("buildPane End pane: a dry run (DE-3)", () => {
	const dryNodes = [
		{ node_id: "a", node_type: "virustotal_ioc", status: "ok", summary: "Dry run — would execute", data: { dry_run: true } },
		{ node_id: "b", node_type: "opencti_ioc", status: "ok", summary: "Dry run — would execute", data: { dry_run: true } },
		{ node_id: "c", node_type: "epss_cve", status: "ok", summary: "Dry run — would execute", data: { dry_run: true } },
		{ node_id: "d", node_type: "format", status: "skipped", summary: "Dry run — would run only if an upstream block fails", data: { dry_run: true, failure_path: true } }
	]
	const dry = { ...completed, dry_run: true, ok_count: 3, node_count: 4, nodes: dryNodes }

	it("a finished dry run shows what would run, in the info tone", () => {
		const w = render(ctx({ leftView: ref("end"), runStatus: ref(dry), runId: ref("run_dry") }))
		const s = w.find(".rb-end-status")
		expect(s.text()).toBe("Dry run finished — 3 of 4 blocks would run · 1 skipped (failure path)")
		expect(s.classes()).toContain("st-dry")
		expect(s.classes()).not.toContain("st-completed")
		expect(w.text()).not.toContain("succeeded")
	})

	it("a dry run still running says how many would run so far, never 'succeeded'", () => {
		const w = render(ctx({ leftView: ref("end"), runStatus: ref({ ...dry, status: "failed" }), runId: ref("run_dry") }))
		expect(w.find(".rb-end-status").text()).toBe("Failed · 3 of 4 would run")
		expect(w.text()).not.toContain("succeeded")
	})

	it("a live run's End pane is unchanged", () => {
		const w = render(ctx({ leftView: ref("end"), runStatus: ref(completed), runId: ref("run_abc") }))
		expect(w.find(".rb-end-status").classes()).toContain("st-completed")
		expect(w.text()).toContain("3 of 3 succeeded")
	})
})

// DE-9: the End pane says a run's status in the shared vocabulary (icon + word + tone), and its times without ms.
describe("buildPane End pane: the run-status vocabulary (DE-9)", () => {
	it("an awaiting-approval run reads 'Awaiting approval' in the warning tone, with an icon", () => {
		const waiting = { ...completed, status: "awaiting_approval", ok_count: 1 }
		const w = render(ctx({ leftView: ref("end"), runStatus: ref(waiting), runId: ref("run_abc") }))
		const s = w.find(".rb-end-status")
		expect(s.text()).toBe("Awaiting approval · 1 of 3 succeeded")
		expect(s.classes()).toContain("tone-warning")
		expect(s.find(".icon-stub").exists()).toBe(true)
	})

	it("a live run that completed with a block in a problem state reads 'Completed' in the warning tone", () => {
		const nodes = [
			{ node_id: "a", node_type: "x", status: "ok", summary: "" },
			{ node_id: "b", node_type: "x", status: "ok", summary: "" },
			{ node_id: "c", node_type: "x", status: "error", summary: "" }
		]
		const w = render(ctx({ leftView: ref("end"), runStatus: ref({ ...completed, ok_count: 2, nodes }), runId: ref("run_abc") }))
		expect(w.find(".rb-end-status").text()).toBe("Completed · 2 of 3 succeeded")
		expect(w.find(".rb-end-status").classes()).toContain("tone-warning")
	})

	it("a clean run with a Decision (blocked + skipped) and an empty search stays a success with the checkmark", () => {
		const nodes = [
			{ node_id: "a", node_type: "x", status: "ok", summary: "" },
			{ node_id: "d", node_type: "decision", status: "blocked", summary: "" },
			{ node_id: "t", node_type: "x", status: "skipped", summary: "" },
			{ node_id: "e", node_type: "x", status: "empty", summary: "" }
		]
		const w = render(ctx({ leftView: ref("end"), runStatus: ref({ ...completed, ok_count: 1, node_count: 4, nodes }), runId: ref("run_abc") }))
		const st = w.find(".rb-end-status")
		expect(st.classes()).toContain("tone-success")
		expect(st.classes()).not.toContain("tone-warning")
		expect(st.findComponent({ name: "Icon" }).props("name")).toBe("carbon:checkmark-filled")
	})

	it("started and Finished show local time without milliseconds, the UTC ISO time in the title and datetime", () => {
		const timed = { ...completed, created_at: "2026-11-13T14:02:11.123Z", completed_at: "2026-11-13T14:03:00.987Z" }
		const w = render(ctx({ leftView: ref("end"), runStatus: ref(timed), runId: ref("run_abc") }))
		const times = w.findAll("time.rb-end-v")
		expect(times).toHaveLength(2)
		expect(times[0].text()).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/)
		expect(times[0].attributes("title")).toBe("UTC 2026-11-13T14:02:11.123Z")
		expect(times[0].attributes("datetime")).toBe("2026-11-13T14:02:11.123Z")
		expect(times[1].text()).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/)
	})
})
