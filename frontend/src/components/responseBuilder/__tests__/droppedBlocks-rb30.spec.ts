/**
 * RB-30: the reopened run's warning (droppedRunToast) and the refusal a load gets while the block library has no answer
 * (unloadedRefusal). A run is evidence: it never says the blocks are "no longer offered". Untrusted text goes through
 * visibleText, nothing cut.
 */
import { describe, expect, it } from "vitest"
import { droppedRunToast, unloadedRefusal } from "../droppedBlocks"

const gone = { id: "gone", name: "old‮block", type: "gone_type" }
const other = { id: "x2", name: null, type: "retired" }

describe("droppedRunToast (RB-30)", () => {
	it("names one block, says the log still lists it, never 'no longer offers'", () => {
		const t = droppedRunToast("r1", [gone])
		expect(t).toBe(
			"Opened run r1. This CoPilot can't draw this run's block old⟨U+202E⟩block (gone_type). It is not on the canvas; the run's log still lists it."
		)
		expect(t).not.toContain("‮")
		expect(t).not.toContain("no longer offers")
	})

	it("counts and names several (an unnamed one by its id)", () => {
		const t = droppedRunToast("r1", [gone, other])
		expect(t).toContain("This CoPilot can't draw 2 of this run's blocks: old⟨U+202E⟩block (gone_type), x2 (retired).")
		expect(t).toContain("They are not on the canvas; the run's log still lists them.")
		expect(t).not.toContain("no longer offers")
	})

	it("says what read them was cleared, and where a waiting one is decided", () => {
		const t = droppedRunToast("r1", [gone], {
			detached: [{ id: "cm", name: "Comment", inputs: ["body"], foreach: true }],
			waiting: [gone]
		})
		expect(t).toContain("What read it was cleared: Comment: body, its for-each list.")
		expect(t).toContain("old⟨U+202E⟩block (gone_type) is waiting for a decision: decide it from the Approvals queue.")
		const two = droppedRunToast("r1", [gone, other], { waiting: [gone, other] })
		expect(two).toContain("are waiting for a decision: decide them from the Approvals queue.")
	})

	it("escapes the run id too", () => {
		expect(droppedRunToast("r‮1", [gone])).toContain("Opened run r⟨U+202E⟩1.")
	})
})

describe("unloadedRefusal (RB-30)", () => {
	it("leads with the catalogue's error, then says nothing on the canvas changed, with Retry and Close", () => {
		const r = unloadedRefusal("run r1", "node types down")
		expect(r.title).toBe("Couldn't open run r1")
		expect(r.content).toBe("node types down. Run r1 isn't opened until the block library loads. Nothing on the canvas changed.")
		expect(r.positiveText).toBe("Retry")
		expect(r.negativeText).toBe("Close")
	})

	it("falls back when there is no error text, and never doubles a full stop", () => {
		expect(unloadedRefusal("this playbook", null).content).toBe(
			"The block library could not be read. This playbook isn't opened until the block library loads. Nothing on the canvas changed."
		)
		expect(unloadedRefusal("“A”", "Timed out after 60 s.").content.startsWith("Timed out after 60 s. “A” isn't opened")).toBe(true)
	})

	it("escapes hidden characters in the error", () => {
		const r = unloadedRefusal("this playbook", "bad‮text")
		expect(r.content).toContain("bad⟨U+202E⟩text")
		expect(r.content).not.toContain("‮")
	})
})
