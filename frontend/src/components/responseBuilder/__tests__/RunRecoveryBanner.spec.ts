/**
 * D34: the interrupted-run banner over a stub builder context. It shows only for an interrupted run that is the run on
 * screen, is worded by interrupted_by, offers Resume only on can_resume, names the blocks that keep Resume away (each
 * a button that selects it), shows labels as text, and renders nothing from a partial context.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import RunRecoveryBanner from "../RunRecoveryBanner.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))

function ctx(st: Record<string, unknown> | null, over: Record<string, unknown> = {}) {
	return {
		runId: ref("r1"),
		runStatus: ref(st),
		deciding: ref(null),
		resumeRun: vi.fn(),
		refreshRun: vi.fn(),
		selectLogBlock: vi.fn(),
		runBlockLabel: (id: string) => ({ c1: "<b>Comment</b>" })[id] ?? id,
		...over
	}
}
function render(c: Record<string, unknown>) {
	return mount(RunRecoveryBanner, { global: { provide: { [BuilderKey]: c } } })
}
function button(w: ReturnType<typeof render>, text: string) {
	return w.findAll("button").find(b => b.text().trim() === text)
}

describe("runRecoveryBanner", () => {
	it("renders only for an interrupted run that is the run on screen", () => {
		expect(render(ctx({ run_id: "r1", status: "running", nodes: [] })).find(".rb-recover-banner").exists()).toBe(false)
		expect(render(ctx({ run_id: "r2", status: "interrupted", nodes: [] })).find(".rb-recover-banner").exists()).toBe(false)
		expect(render(ctx({ run_id: "r1", status: "interrupted", nodes: [] })).find(".rb-recover-banner").exists()).toBe(true)
	})

	it("is worded by interrupted_by and offers Resume only on can_resume", async () => {
		const c = ctx({ run_id: "r1", status: "interrupted", interrupted_by: "both", can_resume: true, nodes: [] })
		const w = render(c)
		expect(w.text()).toContain("This run was interrupted by a backend restart and by a block that timed out")
		await button(w, "Resume")?.trigger("click")
		expect(c.resumeRun).toHaveBeenCalledTimes(1)
		const no = render(ctx({ run_id: "r1", status: "interrupted", interrupted_by: "timeout", can_resume: false, nodes: [] }))
		expect(button(no, "Resume")).toBeUndefined()
		expect(no.text()).toContain("Resume isn't possible yet")
	})

	it("names a block that needs Re-run or Skip, as text, and selecting it calls selectLogBlock", async () => {
		const c = ctx({ run_id: "r1", status: "interrupted", can_resume: false, needs_settle: ["c1"], nodes: [] })
		const w = render(c)
		const block = w.find(".rb-rec-block")
		expect(block.text()).toBe("<b>Comment</b>")
		expect(block.find("b").exists()).toBe(false)
		await block.trigger("click")
		expect(c.selectLogBlock).toHaveBeenCalledWith("c1")
		await button(w, "Check again")?.trigger("click")
		expect(c.refreshRun).toHaveBeenCalledTimes(1)
	})

	it("renders nothing when the context lacks the run", () => {
		expect(render({}).find(".rb-recover-banner").exists()).toBe(false)
	})
})

// Review fixes: the block buttons go through selectRecoveryBlock (which also reveals the pane the card is in), Resume
// with blocks left to settle says Resume leaves them, and a dry run says nothing ran for real.
describe("runRecoveryBanner review fixes", () => {
	it("a block button calls selectRecoveryBlock when the builder has it, not selectLogBlock", async () => {
		const selectRecoveryBlock = vi.fn()
		const c = ctx({ run_id: "r1", status: "interrupted", can_resume: false, needs_settle: ["c1"], nodes: [] }, { selectRecoveryBlock })
		const w = render(c)
		await w.find(".rb-rec-block").trigger("click")
		expect(selectRecoveryBlock).toHaveBeenCalledWith("c1")
		expect(c.selectLogBlock).not.toHaveBeenCalled()
	})

	it("with Resume offered and a write left to settle, says Resume leaves it rather than 'first'", () => {
		const w = render(ctx({ run_id: "r1", status: "interrupted", can_resume: true, needs_settle: ["c1"], nodes: [] }))
		expect(button(w, "Resume")).toBeDefined()
		expect(w.text()).toContain("May have run: Resume leaves these for you to Re-run or Skip")
		expect(w.text()).not.toContain("these first")
	})

	it("a dry run's banner says Resume re-runs everything as a dry run", () => {
		const w = render(ctx({ run_id: "r1", status: "interrupted", dry_run: true, interrupted_by: "restart", can_resume: true, nodes: [] }))
		expect(w.text()).toContain("Dry run: nothing ran for real. Resume re-runs every interrupted block as a dry run.")
		expect(w.text()).not.toContain("wait for you to Re-run or Skip")
	})
})
