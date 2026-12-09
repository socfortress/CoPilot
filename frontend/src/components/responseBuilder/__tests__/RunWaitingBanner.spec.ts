/**
 * CF-D1: the waiting-run banner over a stub builder context. It shows only while the run on screen waits on a person,
 * offers a Refresh (a read, never a decision) disabled while a decision is being sent, and renders nothing from a
 * partial context.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import RunWaitingBanner from "../RunWaitingBanner.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))

function ctx(st: Record<string, unknown> | null, over: Record<string, unknown> = {}) {
	return {
		runId: ref("r1"),
		runStatus: ref(st),
		deciding: ref(null),
		lastPollAt: ref(Date.parse("2026-11-24T10:00:00Z")),
		refreshRun: vi.fn(),
		approveNode: vi.fn(),
		denyNode: vi.fn(),
		respondPrompt: vi.fn(),
		...over
	}
}
function render(c: Record<string, unknown>) {
	return mount(RunWaitingBanner, { global: { provide: { [BuilderKey]: c } } })
}
const awaiting = { run_id: "r1", status: "awaiting_approval", nodes: [{ node_id: "q1", node_type: "velociraptor_quarantine", status: "awaiting_approval" }] }

describe("runWaitingBanner", () => {
	it("shows a Refresh while the run on screen waits; clicking it reads the run and decides nothing", async () => {
		const c = ctx(awaiting)
		const w = render(c)
		expect(w.find("[data-testid=rb-run-waiting]").exists()).toBe(true)
		expect(w.text()).toContain("Waiting for approval")
		expect(w.text()).toContain("every 30 seconds")
		expect(w.text()).toContain("Last read at")
		const refresh = w.find("[data-testid=rb-run-waiting-refresh]")
		expect(refresh.exists()).toBe(true)
		await refresh.trigger("click")
		expect(c.refreshRun).toHaveBeenCalledTimes(1)
		expect(c.approveNode).not.toHaveBeenCalled()
		expect(c.denyNode).not.toHaveBeenCalled()
		expect(c.respondPrompt).not.toHaveBeenCalled()
	})

	it("says it waits for an answer when only a question is open", () => {
		const w = render(ctx({ run_id: "r1", status: "awaiting_approval", nodes: [{ node_id: "p1", node_type: "prompt", status: "awaiting_prompt" }] }))
		expect(w.text()).toContain("Waiting for an answer")
	})

	it("disables Refresh while a decision is being sent", () => {
		const w = render(ctx(awaiting, { deciding: ref({ nodeId: "q1", kind: "approve" }) }))
		expect(w.find("[data-testid=rb-run-waiting-refresh]").attributes("disabled")).toBeDefined()
	})

	it("renders nothing for a finished run, another run, or a partial context", () => {
		expect(render(ctx({ run_id: "r1", status: "completed", nodes: [] })).find("[data-testid=rb-run-waiting]").exists()).toBe(false)
		expect(render(ctx({ ...awaiting, run_id: "r2" })).find("[data-testid=rb-run-waiting]").exists()).toBe(false)
		expect(render({}).find("[data-testid=rb-run-waiting]").exists()).toBe(false)
	})

	it("spins and disables Refresh while its read is in flight", () => {
		const w = render(ctx(awaiting, { waitRefreshing: ref(true) }))
		expect(w.find("[data-testid=rb-run-waiting-refresh]").attributes("disabled")).toBeDefined()
	})

	it("says when the last read of the waiting run failed", () => {
		const w = render(ctx(awaiting, { waitReadFailed: ref(true) }))
		const failed = w.find("[data-testid=rb-run-waiting-failed]")
		expect(failed.exists()).toBe(true)
		expect(failed.text()).toContain("Couldn't read the run")
		expect(render(ctx(awaiting)).find("[data-testid=rb-run-waiting-failed]").exists()).toBe(false)
	})

	it("keeps the read time out of the live region: only the title is a status", () => {
		const w = render(ctx(awaiting))
		const live = w.findAll("[role=status]")
		expect(live).toHaveLength(1)
		expect(live[0].text()).toBe("Waiting for approval")
		expect(w.find("[data-testid=rb-run-waiting]").attributes("role")).toBeUndefined()
	})
})
