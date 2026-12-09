/**
 * SH10: the server's "any tool" issues (SH7b) on the canvas, like any other Shuffle issue: `shuffle_category_unset`
 * (no tool chosen in the customer's Shuffle) rings its block with the backend's fixed text whole, is judged for the
 * customer it was sent with, and the value's issues name the "Value" input (or the argument) they are about.
 */
import type { IdentityNode } from "../playbookIdentity"
import type { PlaybookValidationIssue } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { contextKey, isContextIssue, issueBasis, liveServerIssues, mergeIssues, nodeIssueMarks } from "../validationIssues"
import { shuffleDefs } from "./fixtures/shuffle"

const UNSET = "This customer's Shuffle has no EDR tool chosen; choose one in Shuffle's app framework."

function categoryNode(id = "n1", bindings: Record<string, unknown> = {}): IdentityNode {
	const def = shuffleDefs().find(d => d.type === "shuffle_action_change")
	if (!def) throw new Error("no def")
	return {
		id,
		position: { x: 0, y: 0 },
		data: { def, bindings: { app_id: "category:EDR", action: "label:Isolate host", credential_id: "", arguments: "{}", ...bindings } }
	}
}

function issue(over: Partial<PlaybookValidationIssue>): PlaybookValidationIssue {
	return { code: "shuffle_category_unset", message: UNSET, severity: "error", node_id: "n1", input: "app_id", ...over }
}

function live(nodes: IdentityNode[], issues: PlaybookValidationIssue[], context = contextKey("acme", null)) {
	const basis = issueBasis(nodes, [], context)
	return liveServerIssues([{ source: "validate", issues, basis }], { ...basis })
}

describe("validation issues: an any-tool block (SH10)", () => {
	it("shuffle_category_unset gives the block an error mark carrying the backend's whole message", () => {
		const nodes = [categoryNode()]
		const marks = nodeIssueMarks(live(nodes, [issue({})]), nodes)
		const m = marks.get("n1")
		expect(m?.severity).toBe("error")
		expect(m?.items).toEqual([{ code: "shuffle_category_unset", message: UNSET, input: "app_id", inputLabel: "Shuffle app", inner: null }])
		expect(isContextIssue("shuffle_category_unset")).toBe(true)
	})

	it("is judged for the customer it was sent with: another customer makes it stale", () => {
		const nodes = [categoryNode()]
		const basis = issueBasis(nodes, [], contextKey("acme", null))
		const record = { source: "validate" as const, issues: [issue({})], basis }
		expect(liveServerIssues([record], issueBasis(nodes, [], contextKey("acme", null)))).toHaveLength(1)
		expect(liveServerIssues([record], issueBasis(nodes, [], contextKey("globex", null)))).toHaveLength(0)
	})

	it("the value's issues name the Value input, or the argument it went to", () => {
		const nodes = [categoryNode("n1", { "arg._value": { entity: "host" } })]
		const rows = mergeIssues(
			[],
			live(nodes, [
				issue({
					code: "shuffle_category_value_input",
					message: "CoPilot can't tell which input of this customer's tool takes the block's value (hostname, ip); set the input by its name.",
					input: "arg._value"
				}),
				issue({
					code: "shuffle_category_value_mapped",
					message: "The block's value goes to the hostname input of CrowdStrike · contain_host.",
					input: "arg.hostname",
					severity: "warning"
				})
			]),
			nodes
		)
		expect(rows.map(r => [r.code, r.inputLabel, r.severity])).toEqual([
			["shuffle_category_value_input", "Value", "error"],
			["shuffle_category_value_mapped", "Argument hostname", "warning"]
		])
		expect(rows[1].detail).toBe("The block's value goes to the hostname input of CrowdStrike · contain_host.")
	})
})
