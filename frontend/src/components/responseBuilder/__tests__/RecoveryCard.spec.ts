/**
 * D34: the recovery card an interrupted block carries, over a stub builder context. Re-run and Skip appear only as the
 * server offers them and call settleBlock with the block's own id (an inner `sub/c` unchanged), they wait while another
 * decision is being sent, a partial context still renders, and a sub-playbook's interrupted inner row carries the card.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import RecoveryCard from "../RecoveryCard.vue"
import SubplaybookInner from "../SubplaybookInner.vue"
import { gatherInnerRuns, innerRows, rollupResult } from "../subplaybookRuns"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

function interrupted(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return {
		node_id: "sub/c",
		node_type: "alert_comment",
		status: "interrupted",
		summary: "",
		data: { may_have_run: true, restarted: true },
		can_settle: true,
		settle_outcomes: ["rerun", "skip"],
		...over
	}
}

function render(result: PlaybookNodeRun, c: Record<string, unknown>, nodeId = "sub/c") {
	return mount(RecoveryCard, { props: { nodeId, result, risk: "write" }, global: { provide: { [BuilderKey]: c } } })
}
function button(w: ReturnType<typeof render>, text: string) {
	return w.findAll("button").find(b => b.text().trim() === text)
}

describe("recoveryCard", () => {
	it("re-run and Skip call settleBlock with the inner id unchanged", async () => {
		const settleBlock = vi.fn()
		const w = render(interrupted(), { settleBlock, deciding: ref(null), runStatus: ref({ status: "interrupted", dry_run: false }) })
		expect(w.text()).toContain("Outcome unknown — it may have run")
		await button(w, "Re-run")?.trigger("click")
		await button(w, "Skip")?.trigger("click")
		expect(settleBlock.mock.calls).toEqual([
			["sub/c", "rerun"],
			["sub/c", "skip"]
		])
	})

	it("the buttons are disabled while another decision is being sent", () => {
		const w = render(interrupted(), { settleBlock: vi.fn(), deciding: ref({ nodeId: "", kind: "cancel" }), runStatus: ref({ status: "interrupted" }) })
		expect(button(w, "Re-run")?.attributes("disabled")).toBeDefined()
		expect(button(w, "Skip")?.attributes("disabled")).toBeDefined()
	})

	it("renders from a context without settleBlock, deciding or runStatus", async () => {
		const w = render(interrupted(), {})
		expect(w.text()).toContain("Outcome unknown — it may have run")
		await button(w, "Re-run")?.trigger("click")
	})

	it("renders nothing for a block that isn't interrupted, and no button the server didn't offer", () => {
		expect(render(interrupted({ status: "ok" }), {}).find(".rb-recovery").exists()).toBe(false)
		const w = render(interrupted({ can_settle: false, settle_outcomes: [] }), {})
		expect(button(w, "Re-run")).toBeUndefined()
		expect(button(w, "Skip")).toBeUndefined()
	})

	it("shows untrusted text from the data as text", () => {
		const w = render(interrupted({ attempt: 1 }), {})
		expect(w.find(".rb-recovery-attempt").text()).toBe("Re-run attempt 1")
		expect(w.html()).not.toContain("<script")
	})
})

describe("subplaybookInner: an interrupted inner block (D34)", () => {
	it("lists it with its recovery card, and settles it through its own inner id", async () => {
		const runs: PlaybookNodeRun[] = [
			{ node_id: "sub/a", node_type: "format", status: "ok", summary: "" },
			interrupted({ node_id: "sub/c", attempt: 1 })
		]
		const blocks = [{ id: "sub", type: "subplaybook" }]
		const inner = gatherInnerRuns(blocks, runs)
		const block = { id: "sub", data: { def: { type: "subplaybook", label: "Sub" }, result: rollupResult("sub", inner.get("sub") ?? [], { live: false }) } }
		const settleBlock = vi.fn()
		const c = {
			nodes: ref([block]),
			subplaybookInner: (id: string) => innerRows(inner.get(id) ?? [], { typeLabels: {}, riskOf: (t: string) => (t === "alert_comment" ? "write" : "read"), names: {} }),
			innerFocusId: ref<string | null>(null),
			deciding: ref(null),
			runStatus: ref({ status: "interrupted", dry_run: false }),
			settleBlock,
			respondPrompt: vi.fn()
		}
		const w = mount(SubplaybookInner, { props: { blockId: "sub" }, global: { provide: { [BuilderKey]: c } } })
		expect(w.find(".rb-recovery").exists()).toBe(true)
		expect(w.find(".rb-inner-attempt").text()).toBe("Re-run attempt 1")
		expect(w.text()).toContain("Interrupted — may have run")
		await w.findAll("button").find(b => b.text().trim() === "Skip")?.trigger("click")
		expect(settleBlock).toHaveBeenCalledWith("sub/c", "skip")
	})
})
