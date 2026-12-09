/**
 * RB-31: a Validate answer is recorded for the context it was sent with. When that context isn't the one a launch
 * sends (a use-case template validated for its section's customer while the Run inputs name none), checkedElsewhere
 * says so for an unchanged graph with a Shuffle block, counting the Shuffle issues it holds back; contextOf reads a
 * contextKey back; contextTargetText says a context exactly as the launch dialogs do.
 */
import type { IdentityNode } from "../playbookIdentity"
import type { ServerIssueRecord } from "../validationIssues"
import { describe, expect, it } from "vitest"
import { checkedElsewhere, checkedElsewhereText, checkState, contextKey, contextOf, contextTargetText, issueBasis } from "../validationIssues"

function node(id: string, type: string, bindings: Record<string, unknown> = {}): IdentityNode {
	return { id, position: { x: 0, y: 0 }, data: { def: { type, inputs: [] }, bindings, foreach: null } }
}

const SHUFFLE = [node("sh", "shuffle_action_read", { app_id: "a1" })]
const PLAIN = [node("c", "alert_comment", { body: "x" })]

function record(nodes: IdentityNode[], ctx: string, issues: ServerIssueRecord["issues"] = [], source: ServerIssueRecord["source"] = "validate"): ServerIssueRecord {
	return { source, issues, basis: issueBasis(nodes, [], ctx) }
}

describe("contextOf (RB-31)", () => {
	it("reads a context key back", () => {
		expect(contextOf(contextKey("acme", null))).toEqual({ customer: "acme", alertId: null })
		expect(contextOf(contextKey(null, 7))).toEqual({ customer: null, alertId: 7 })
		expect(contextOf(contextKey("", undefined))).toEqual({ customer: null, alertId: null })
	})

	it("is null for anything that isn't one", () => {
		for (const bad of ["", "nope", "[1,2,3]", "[1,null]", "[\"a\",\"b\"]", "{}", "null"]) expect(contextOf(bad)).toBeNull()
	})
})

describe("contextTargetText (RB-31)", () => {
	it("says a context the way the launch dialogs do (untrusted codes marked)", () => {
		expect(contextTargetText(7, "acme")).toBe("alert #7 · customer acme")
		expect(contextTargetText(7, null)).toBe("alert #7")
		expect(contextTargetText(null, "acme")).toBe("customer acme (no alert)")
		expect(contextTargetText(null, null)).toBe("no alert or customer")
		expect(contextTargetText(null, "ac‮me")).toBe("customer ac⟨U+202E⟩me (no alert)")
	})
})

describe("checkedElsewhere (RB-31)", () => {
	const acme = contextKey("acme", null)
	const none = contextKey(null, null)

	it("names the context checked and counts the Shuffle issues held back", () => {
		const rec = record(SHUFFLE, acme, [
			{ code: "shuffle_unknown_action", message: "No such action", severity: "error", node_id: "sh", input: "action" },
			{ code: "missing_required_input", message: "x", severity: "error", node_id: "sh", input: "x" }
		])
		const c = checkedElsewhere(rec, issueBasis(SHUFFLE, [], none), SHUFFLE)
		expect(c).toEqual({ customer: "acme", alertId: null, hidden: 1 })
	})

	it("a clean answer for another context vouches for nothing, and says so", () => {
		const rec = record(SHUFFLE, acme)
		const now = issueBasis(SHUFFLE, [], none)
		expect(checkState(rec, now, SHUFFLE)).toBeNull()
		expect(checkedElsewhere(rec, now, SHUFFLE)).toEqual({ customer: "acme", alertId: null, hidden: 0 })
	})

	it("is null for the same context, a changed graph, no Shuffle block, or an answer that isn't a Validate", () => {
		expect(checkedElsewhere(record(SHUFFLE, acme), issueBasis(SHUFFLE, [], acme), SHUFFLE)).toBeNull()
		const changed = [node("sh", "shuffle_action_read", { app_id: "a2" })]
		expect(checkedElsewhere(record(SHUFFLE, acme), issueBasis(changed, [], none), changed)).toBeNull()
		expect(checkedElsewhere(record(PLAIN, acme), issueBasis(PLAIN, [], none), PLAIN)).toBeNull()
		expect(checkedElsewhere(record(SHUFFLE, acme, [], "launch"), issueBasis(SHUFFLE, [], none), SHUFFLE)).toBeNull()
		expect(checkedElsewhere(null, issueBasis(SHUFFLE, [], none), SHUFFLE)).toBeNull()
		expect(checkedElsewhere(record(SHUFFLE, acme), null, SHUFFLE)).toBeNull()
	})
})

describe("checkedElsewhereText (RB-31)", () => {
	it("says what was checked, what a launch sends, and what to do", () => {
		const t = checkedElsewhereText({ customer: "acme", alertId: null, hidden: 0 }, "no alert or customer")
		expect(t).toBe(
			"Checked for customer acme (no alert), but a launch sends no alert or customer. Shuffle blocks are checked for the customer and alert they run for: set them in Run inputs, or validate again for this launch."
		)
	})

	it("counts the Shuffle issues that show again once Run inputs match", () => {
		expect(checkedElsewhereText({ customer: "acme", alertId: 3, hidden: 1 }, "customer globex (no alert)")).toContain(
			"Checked for alert #3 · customer acme, but a launch sends customer globex (no alert)."
		)
		expect(checkedElsewhereText({ customer: "acme", alertId: null, hidden: 1 }, "x")).toMatch(/ 1 Shuffle issue found then shows again once Run inputs match\.$/)
		expect(checkedElsewhereText({ customer: "acme", alertId: null, hidden: 3 }, "x")).toMatch(/ 3 Shuffle issues found then show again once Run inputs match\.$/)
	})
})
