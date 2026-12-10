import type { PlaybookNodeRun } from "@/types/playbooks.d"
/**
 * SB-3D: "Check in Shuffle" on the recovery card, over a stub builder context. The button appears only when the
 * server offers it (`can_check_shuffle`) on an interrupted block or an error that may have run, calls checkShuffle with
 * the block's own id (an inner `sp/x` unchanged), spins for its own check and waits for any other decision, and the
 * answer the builder keeps for the block (the server's text, a refusal, a shared org's calm text) shows as text.
 */
import type { ShuffleCheckNote } from "@/views/responseBuilder/useBuilder"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import NodeCards from "../NodeCards.vue"
import RecoveryCard from "../RecoveryCard.vue"
import {
	CANT_TELL_YET,
	NO_EXECUTION_RECORDED,
	NOT_A_SHUFFLE_BLOCK,
	OUTCOME_ALREADY_SETTLED,
	OUTCOME_BUSY,
	OUTCOME_ORG_CHANGED,
	SHARED_ORG_TEXT,
	SHUFFLE_CHECK_LABEL
} from "../shuffle"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

function shuffleRow(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return {
		node_id: "sp/x",
		node_type: "shuffle_action_write",
		status: "error",
		summary: "",
		data: { may_have_run: true, timed_out: true },
		can_check_shuffle: true,
		...over
	}
}

function note(text: string, tone: ShuffleCheckNote["tone"] = "info"): ShuffleCheckNote {
	return { runId: "r1", status: "error", attempt: 0, error: "", settled: false, text, tone }
}

function render(result: PlaybookNodeRun, c: Record<string, unknown>, nodeId = "sp/x") {
	return mount(RecoveryCard, { props: { nodeId, result, risk: "write" }, global: { provide: { [BuilderKey]: c } } })
}
function checkButton(w: ReturnType<typeof render>) {
	return w.findAll("button").find(b => b.text().trim() === SHUFFLE_CHECK_LABEL)
}

describe("check in Shuffle button", () => {
	it("appears on an error and on an interrupted block only with can_check_shuffle", () => {
		expect(checkButton(render(shuffleRow(), {}))).toBeDefined()
		expect(checkButton(render(shuffleRow({ status: "interrupted", can_settle: true, settle_outcomes: ["skip"] }), {}))).toBeDefined()
		expect(render(shuffleRow({ can_check_shuffle: false }), {}).find(".rb-recovery").exists()).toBe(false)
		expect(render(shuffleRow({ can_check_shuffle: undefined }), {}).find(".rb-recovery").exists()).toBe(false)
		const interrupted = render(shuffleRow({ status: "interrupted", can_check_shuffle: false, can_settle: true, settle_outcomes: ["skip"] }), {})
		expect(interrupted.find(".rb-recovery").exists()).toBe(true)
		expect(checkButton(interrupted)).toBeUndefined()
	})

	it("sits beside Re-run and Skip on an interrupted block", () => {
		const w = render(shuffleRow({ status: "interrupted", can_settle: true, settle_outcomes: ["rerun", "skip"] }), {})
		expect(w.findAll(".rb-recovery-actions button").map(b => b.text().trim())).toEqual(["Re-run", "Skip", SHUFFLE_CHECK_LABEL])
	})

	it("calls checkShuffle with the inner id unchanged", async () => {
		const checkShuffle = vi.fn()
		const w = render(shuffleRow(), { checkShuffle, deciding: ref(null) })
		await checkButton(w)?.trigger("click")
		expect(checkShuffle).toHaveBeenCalledWith("sp/x")
	})

	it("spins for its own check and is disabled while any decision is being sent", () => {
		const own = render(shuffleRow(), { deciding: ref({ nodeId: "sp/x", kind: "shuffle_check" }) })
		expect(checkButton(own)?.attributes("disabled")).toBeDefined()
		expect(checkButton(own)?.classes().join(" ")).toContain("loading")
		const other = render(shuffleRow(), { deciding: ref({ nodeId: "", kind: "cancel" }) })
		expect(checkButton(other)?.attributes("disabled")).toBeDefined()
		expect(checkButton(other)?.classes().join(" ")).not.toContain("loading")
		const free = render(shuffleRow(), { deciding: ref(null) })
		expect(checkButton(free)?.attributes("disabled")).toBeUndefined()
	})

	it("renders from a context without checkShuffle, shuffleCheckNote or deciding", async () => {
		const w = render(shuffleRow(), {})
		await checkButton(w)?.trigger("click")
		expect(w.find(".rb-recovery-check").exists()).toBe(false)
		// the live region is there already, empty, waiting for an answer
		const live = w.find(".rb-recovery-live")
		expect(live.exists()).toBe(true)
		expect(live.attributes("role")).toBe("status")
		expect(live.attributes("aria-live")).toBe("polite")
		expect(live.text()).toBe("")
	})
})

describe("the answer of a check", () => {
	it("shuffle can't tell yet shows as text and the button stays enabled", () => {
		const w = render(shuffleRow(), { deciding: ref(null), shuffleCheckNote: (id: string) => (id === "sp/x" ? note(CANT_TELL_YET) : null) })
		expect(w.find(".rb-recovery-check").text()).toBe(CANT_TELL_YET)
		// the answer sits inside a live region that exists before it, so it is announced
		expect(w.find(".rb-recovery-check").element.parentElement?.getAttribute("role")).toBe("status")
		expect(checkButton(w)?.attributes("disabled")).toBeUndefined()
	})

	for (const text of [NOT_A_SHUFFLE_BLOCK, NO_EXECUTION_RECORDED, OUTCOME_ALREADY_SETTLED, OUTCOME_BUSY, OUTCOME_ORG_CHANGED]) {
		it(`a 409 refusal shows the server's text: ${text}`, () => {
			const w = render(shuffleRow(), { shuffleCheckNote: () => note(text, "warning") })
			const p = w.find(".rb-recovery-check")
			expect(p.text()).toBe(text)
			expect(p.classes()).toContain("tone-warning")
		})
	}

	it("a 404 shows the server's 'Run not found'", () => {
		const w = render(shuffleRow(), { shuffleCheckNote: () => note("Run not found", "error") })
		expect(w.find(".rb-recovery-check").text()).toBe("Run not found")
		expect(w.find(".rb-recovery-check").classes()).toContain("tone-error")
	})

	it("a shared organization shows SB-1's calm text", () => {
		const w = render(shuffleRow(), { shuffleCheckNote: () => note(SHARED_ORG_TEXT, "info") })
		expect(w.find(".rb-recovery-check").text()).toBe(SHARED_ORG_TEXT)
		expect(w.find(".rb-recovery-check").classes()).toContain("tone-info")
	})

	it("keeps the card (without the button) when the server stopped offering the check but an answer is shown", () => {
		const w = render(shuffleRow({ can_check_shuffle: false }), { shuffleCheckNote: () => note("Shuffle's record shows a step failed", "info") })
		expect(w.find(".rb-recovery").exists()).toBe(true)
		expect(checkButton(w)).toBeUndefined()
		expect(w.find(".rb-recovery-check").text()).toBe("Shuffle's record shows a step failed")
	})

	it("markup in the answer is text, and a long one is shown whole", () => {
		const long = `${"word ".repeat(80)}end`
		const w = render(shuffleRow(), { shuffleCheckNote: () => note(`<img src=x onerror=alert(1)> ${long}`, "error") })
		expect(w.find("img").exists()).toBe(false)
		expect(w.find(".rb-recovery-check").text()).toContain("<img src=x onerror=alert(1)>")
		expect(w.find(".rb-recovery-check").text()).toContain(long.trim())
		expect(w.html()).not.toContain("…")
	})
})

describe("nodeCards with a Shuffle error", () => {
	it("renders the card for an offered check, and nothing for an ordinary error", () => {
		const c = { deciding: ref(null) }
		const offered = mount(NodeCards, { props: { nodeId: "s1", result: shuffleRow({ node_id: "s1" }), risk: "write", untrusted: [], prompt: null }, global: { provide: { [BuilderKey]: c } } })
		expect(offered.find(".rb-recovery").exists()).toBe(true)
		const plain = mount(NodeCards, {
			props: { nodeId: "s1", result: shuffleRow({ node_id: "s1", can_check_shuffle: false }), risk: "write", untrusted: [], prompt: null },
			global: { provide: { [BuilderKey]: c } }
		})
		expect(plain.find(".rb-recovery").exists()).toBe(false)
		expect(plain.find("button").exists()).toBe(false)
	})
})
