/**
 * D22: the server's validation issues merged with D18's client checks, as pure functions. A server issue is
 * live (rings its block, lists in the panel) only while its block is structurally unchanged since the answer;
 * client and server rows for the same block, code and input dedupe to the server's; every string is kept as
 * it came (the view escapes it).
 */
import type { IdentityEdge, IdentityNode } from "../playbookIdentity"
import type { ServerIssueRecord } from "../validationIssues"
import type { PlaybookValidationIssue } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { apiErrorText } from "@/views/responseBuilder/summaryPost"
import { OPTIONAL_KIND_CODE, OPTIONAL_TEXTS } from "../optionalBindings"
import { playbookIssues } from "../playbookIdentity"
import {
	afterLaunchSuccess,
	canvasNodeFor,
	carryWarnings,
	checkState,
	CLIENT_CODE,
	contextKey,
	CROSS_BLOCK_CODES,
	groupIssues,
	hasShuffleBlock,
	hasSubplaybook,
	isCheckedClean,
	isContextIssue,
	issueBasis,
	issueRowText,
	issuesFromError,
	issueTally,
	liveServerIssues,
	mergeIssues,
	nodeFingerprint,
	nodeIssueMarks,
	parseServerIssues,
	sameMarks
} from "../validationIssues"

const ACTION_DEF = {
	type: "copilot_action",
	inputs: [
		{ name: "hostname", label: "Host", required: true },
		{ name: "action_name", label: "CoPilot Action", required: true },
		{ name: "parameters", label: "Parameters", required: false }
	]
}

function node(id: string, over: Partial<IdentityNode["data"]> = {}, pos = { x: 0, y: 0 }): IdentityNode {
	return { id, position: pos, data: { def: { type: "virustotal_ioc", inputs: [] }, bindings: {}, ...over } }
}

function issue(over: Partial<PlaybookValidationIssue> = {}): PlaybookValidationIssue {
	return { code: "data_cycle", message: "This block is part of a circular chain of block references.", severity: "error", node_id: "a", input: null, ...over }
}

function record(nodes: IdentityNode[], edges: IdentityEdge[], issues: PlaybookValidationIssue[], source: ServerIssueRecord["source"] = "validate"): ServerIssueRecord {
	return { source, issues, basis: issueBasis(nodes, edges) }
}

describe("parseServerIssues (D22)", () => {
	it("gives [] for a non-array", () => {
		expect(parseServerIssues(null)).toEqual([])
		expect(parseServerIssues({ code: "x" })).toEqual([])
		expect(parseServerIssues("issues")).toEqual([])
	})

	it("drops null items and items without a string code or message", () => {
		const out = parseServerIssues([null, { code: 1, message: "m" }, { code: "c" }, { code: "c", message: "m" }])
		expect(out).toEqual([{ code: "c", message: "m", severity: "error", node_id: null, input: null }])
	})

	it("reads 'warning' only when exactly that; an unknown or missing severity is an error", () => {
		const out = parseServerIssues([
			{ code: "a", message: "m", severity: "info" },
			{ code: "b", message: "m" },
			{ code: "c", message: "m", severity: "warning" }
		])
		expect(out.map(i => i.severity)).toEqual(["error", "error", "warning"])
	})

	it("turns a non-string node_id into null and keeps the text unaltered", () => {
		const evil = "x‮y"
		const out = parseServerIssues([{ code: evil, message: evil, node_id: 7, input: evil }])
		expect(out[0]).toEqual({ code: evil, message: evil, severity: "error", node_id: null, input: evil })
	})
})

describe("issuesFromError (D22)", () => {
	const refused = {
		response: {
			status: 400,
			data: {
				success: false,
				message: "The playbook graph is not valid: This choice input must be a fixed value, not another block's output.",
				issues: [{ code: "select_must_be_literal", message: "m", severity: "error", node_id: "act", input: "action_name" }]
			}
		}
	}

	it("returns the issues of a refused Save / Launch body", () => {
		expect(issuesFromError(refused)).toEqual([{ code: "select_must_be_literal", message: "m", severity: "error", node_id: "act", input: "action_name" }])
	})

	it("returns null for a {detail} body, a {success, message} 422 and a network error", () => {
		expect(issuesFromError({ response: { data: { detail: [{ msg: "x" }] } } })).toBeNull()
		expect(issuesFromError({ response: { status: 422, data: { success: false, message: "bad name" } } })).toBeNull()
		expect(issuesFromError(new Error("Network Error"))).toBeNull()
		expect(issuesFromError(null)).toBeNull()
	})

	it("returns R20's subplaybook_unavailable issue located at the sub-playbook block (D36)", () => {
		const issue = { code: "subplaybook_unavailable", severity: "error", node_id: "b1", input: "playbook", message: "That playbook is not available to you." }
		const err = { response: { status: 400, data: { success: false, message: "The playbook graph is not valid.", issues: [issue] } } }
		expect(issuesFromError(err)).toEqual([issue])
	})

	it("the toast still reads the body's message first", () => {
		expect(apiErrorText(refused, "fallback")).toBe(refused.response.data.message)
	})
})

describe("canvasNodeFor (D22)", () => {
	const ids = new Set(["sp1", "a"])
	it("an exact id wins", () => {
		expect(canvasNodeFor("a", ids)).toEqual({ canvasId: "a", inner: null })
	})
	it("an expanded sub-playbook id anchors on its sub-playbook block", () => {
		expect(canvasNodeFor("sp1/inner", ids)).toEqual({ canvasId: "sp1", inner: "inner" })
		expect(canvasNodeFor("sp1/x/y", ids)).toEqual({ canvasId: "sp1", inner: "x/y" })
	})
	it("an unknown id or null has no anchor", () => {
		expect(canvasNodeFor("zzz", ids)).toEqual({ canvasId: null, inner: null })
		expect(canvasNodeFor("zzz/a", ids)).toEqual({ canvasId: null, inner: null })
		expect(canvasNodeFor(null, ids)).toEqual({ canvasId: null, inner: null })
	})
	it("a __proto__ id is a plain key (no prototype lookup)", () => {
		const m = new Map<string, unknown>([["__proto__", "p"]])
		expect(canvasNodeFor("__proto__", m)).toEqual({ canvasId: "__proto__", inner: null })
		expect(canvasNodeFor("__proto__", new Set(["a"]))).toEqual({ canvasId: null, inner: null })
		expect(canvasNodeFor("constructor", new Set(["a"]))).toEqual({ canvasId: null, inner: null })
	})
})

describe("nodeFingerprint (D22)", () => {
	const base = node("a", { bindings: { x: "1", y: { entity: "ip" } }, name: "A", notes: "n" })
	const edges: IdentityEdge[] = [{ source: "a", target: "b" }]
	const print = nodeFingerprint(base, edges)

	it("ignores a move, a rename, notes, a result and the bindings' key order", () => {
		expect(nodeFingerprint({ ...base, position: { x: 99, y: 7 } }, edges)).toBe(print)
		expect(nodeFingerprint({ ...base, data: { ...base.data, name: "B", notes: "other" } }, edges)).toBe(print)
		expect(nodeFingerprint({ ...base, data: { ...base.data, result: { status: "ok" } } as IdentityNode["data"] }, edges)).toBe(print)
		expect(nodeFingerprint({ ...base, data: { ...base.data, bindings: { y: { entity: "ip" }, x: "1" } } }, edges)).toBe(print)
	})

	it("changes with a binding, a for-each, the type and the in/out edges", () => {
		expect(nodeFingerprint({ ...base, data: { ...base.data, bindings: { x: "2", y: { entity: "ip" } } } }, edges)).not.toBe(print)
		expect(nodeFingerprint({ ...base, data: { ...base.data, foreach: { node: "b" } } }, edges)).not.toBe(print)
		expect(nodeFingerprint({ ...base, data: { ...base.data, def: { type: "decision" } } }, edges)).not.toBe(print)
		expect(nodeFingerprint(base, [])).not.toBe(print)
		expect(nodeFingerprint(base, [...edges, { source: "a", target: "c" }])).not.toBe(print)
		expect(nodeFingerprint(base, [{ source: "a", target: "b", branch: "true" }])).not.toBe(print)
		expect(nodeFingerprint(base, [...edges, { source: "z", target: "a" }])).not.toBe(print)
	})
})

describe("liveServerIssues (D22)", () => {
	const a = node("a", { bindings: { x: "1" } })
	const b = node("b", { bindings: { x: "2" } })
	const rec = record([a, b], [], [issue({ node_id: "a" }), issue({ node_id: "b", code: "unknown_input", input: "q" })])

	it("editing block A drops A's issues and keeps B's", () => {
		const edited = node("a", { bindings: { x: "changed" } })
		const live = liveServerIssues(rec, issueBasis([edited, b], []))
		expect(live.map(l => l.canvasId)).toEqual(["b"])
	})

	it("removing A drops A's issues", () => {
		expect(liveServerIssues(rec, issueBasis([b], [])).map(l => l.canvasId)).toEqual(["b"])
	})

	it("a graph-level issue survives a move but not a structural edit; an unplaced id behaves alike", () => {
		const g = record([a, b], [], [issue({ code: "too_many_nodes", node_id: null }), issue({ code: "dangling_edge", node_id: "ghost" })])
		const moved = node("a", { bindings: { x: "1" } }, { x: 300, y: 300 })
		expect(liveServerIssues(g, issueBasis([moved, b], []))).toHaveLength(2)
		expect(liveServerIssues(g, issueBasis([a, b], [{ source: "a", target: "b" }]))).toHaveLength(0)
	})

	it("undoing back to the validated content restores the marks", () => {
		const edited = node("a", { bindings: { x: "changed" } })
		expect(liveServerIssues(rec, issueBasis([edited, b], []))).toHaveLength(1)
		expect(liveServerIssues(rec, issueBasis([a, b], []))).toHaveLength(2)
	})

	it("collapses identical issues into one row with a count", () => {
		const twice = record([a, b], [], [issue({ code: "dangling_edge", node_id: "a" }), issue({ code: "dangling_edge", node_id: "a" })])
		const live = liveServerIssues(twice, issueBasis([a, b], []))
		expect(live).toHaveLength(1)
		expect(live[0].count).toBe(2)
	})

	it("is empty without a basis", () => {
		expect(liveServerIssues(rec, null)).toEqual([])
	})
})

describe("mergeIssues (D22)", () => {
	const act = node("act", { def: ACTION_DEF, bindings: { hostname: { entity: "host" } }, name: "act_1" })
	const dec = node("dec", { def: { type: "decision" }, name: "dec_1" })

	it("one row for the same block, code and input: the server's", () => {
		const rec = record([act, dec], [], [issue({ code: "missing_required_input", node_id: "act", input: "action_name", message: "A required input is not set." })])
		const live = liveServerIssues(rec, rec.basis)
		const client = playbookIssues([act, dec], [])
		expect(client.some(c => c.kind === "missing-input" && c.input === "action_name")).toBe(true)
		const merged = mergeIssues(client, live, [act, dec])
		const forAction = merged.filter(r => r.nodeId === "act" && r.input === "action_name")
		expect(forAction).toHaveLength(1)
		expect(forAction[0]).toMatchObject({ kind: "server", severity: "error", code: "missing_required_input", inputLabel: "CoPilot Action" })
		// the client's no-branch row is kept
		expect(merged.some(r => r.nodeId === "dec" && r.kind === "no-branch" && r.code === "decision_no_branch")).toBe(true)
	})

	it("an issue inside a sub-playbook gets no input label from the outer block", () => {
		const sp = node("sp", { def: { type: "subplaybook", inputs: [{ name: "action_name", label: "Outer label" }] }, bindings: { playbook: "1" } })
		const rec = record([sp], [], [issue({ code: "select_must_be_literal", node_id: "sp/act", input: "action_name" })])
		const merged = mergeIssues([], liveServerIssues(rec, rec.basis), [sp])
		expect(merged[0]).toMatchObject({ nodeId: "sp", inner: "act", inputLabel: null })
	})

	it("keeps warnings as warnings, rows in canvas order, and the count is the list's length", () => {
		const first = node("first", { bindings: { x: "1" } })
		const second = node("second", { bindings: { x: "2" } })
		const rec = record(
			[first, second],
			[],
			[issue({ node_id: "second", code: "write_in_foreach", severity: "warning" }), issue({ node_id: "first", code: "data_cycle" })]
		)
		const merged = mergeIssues([], liveServerIssues(rec, rec.basis), [first, second])
		expect(merged.map(r => r.nodeId)).toEqual(["first", "second"])
		expect(merged[1].severity).toBe("warning")
		expect(new Set(merged.map(r => r.key)).size).toBe(merged.length)
	})
})

describe("groupIssues, marks, tally and clean (D22)", () => {
	const a = node("a", { bindings: { x: "1" }, name: "alpha" })
	const b = node("b", { bindings: { x: "2" }, name: "beta" })

	it("groups: the graph first, then blocks in order; errors before warnings; the worst row wins", () => {
		const rec = record(
			[a, b],
			[],
			[
				issue({ node_id: "a", code: "write_in_foreach", severity: "warning" }),
				issue({ node_id: "a", code: "data_cycle" }),
				issue({ node_id: "b", code: "write_in_foreach", severity: "warning" }),
				issue({ node_id: null, code: "invalid_graph" })
			]
		)
		const merged = mergeIssues([], liveServerIssues(rec, rec.basis), [a, b])
		const groups = groupIssues(merged, ["b", "a"])
		expect(groups.map(g => g.name)).toEqual(["Playbook", "beta", "alpha"])
		const alpha = groups[2]
		expect(alpha.severity).toBe("error")
		expect(alpha.issues.map(i => i.severity)).toEqual(["error", "warning"])
		expect(groups[1].severity).toBe("warning")
	})

	it("marks: error beats warning; client-only issues produce no mark", () => {
		const rec = record([a, b], [], [issue({ node_id: "a", severity: "warning", code: "w" }), issue({ node_id: "a", code: "e" })])
		const marks = nodeIssueMarks(liveServerIssues(rec, rec.basis), [a, b])
		expect(marks.get("a")?.severity).toBe("error")
		expect(marks.get("a")?.items).toHaveLength(2)
		expect(marks.has("b")).toBe(false)
		expect(nodeIssueMarks([], [a, b]).size).toBe(0)
	})

	it("sameMarks: equal content is the same, a change is not", () => {
		const rec = record([a], [], [issue({ node_id: "a" })])
		const one = nodeIssueMarks(liveServerIssues(rec, rec.basis), [a])
		const two = nodeIssueMarks(liveServerIssues(rec, rec.basis), [a])
		expect(sameMarks(one, two)).toBe(true)
		const other = nodeIssueMarks(liveServerIssues(record([a], [], [issue({ node_id: "a", code: "x" })]), rec.basis), [a])
		expect(sameMarks(one, other)).toBe(false)
		expect(sameMarks(one, new Map())).toBe(false)
	})

	it("tally counts a missing severity as an error", () => {
		expect(issueTally([{}, { severity: "warning" }, { severity: "error" }])).toEqual({ errors: 2, warnings: 1 })
	})

	it("clean only for a Validate record with no issues and an unchanged graph", () => {
		const rec = record([a], [], [])
		expect(isCheckedClean(rec, rec.basis)).toBe(true)
		expect(isCheckedClean({ ...rec, source: "save" }, rec.basis)).toBe(false)
		expect(isCheckedClean(rec, issueBasis([node("a", { bindings: { x: "9" } })], []))).toBe(false)
		expect(isCheckedClean(record([a], [], [issue()]), rec.basis)).toBe(false)
		expect(isCheckedClean(null, rec.basis)).toBe(false)
	})

	it("row text keeps D18's wording and shows the server's message", () => {
		expect(issueRowText({ kind: "no-branch", detail: "x" })).toBe("Decision has no branch")
		expect(issueRowText({ kind: "missing-input", detail: "Action" })).toBe("Missing: Action")
		expect(issueRowText({ kind: "server", detail: "msg" })).toBe("msg")
	})
})

describe("acceptance (D22): action_name bound to a block output", () => {
	const vt = node("vt", { bindings: { ioc: { entity: "ip" } }, name: "vt_1" })
	const act = node("act", { def: ACTION_DEF, bindings: { hostname: { entity: "host" }, action_name: { node: "vt", path: "ioc" } }, name: "act_1" })
	const edges: IdentityEdge[] = [{ source: "vt", target: "act" }]
	const answer = [
		{
			code: "select_must_be_literal",
			message: "This choice input must be a fixed value, not another block's output.",
			severity: "error",
			node_id: "act",
			input: "action_name"
		}
	]
	const rec: ServerIssueRecord = { source: "validate", issues: parseServerIssues(answer), basis: issueBasis([vt, act], edges) }

	it("rings the block red and lists select_must_be_literal", () => {
		const live = liveServerIssues(rec, issueBasis([vt, act], edges))
		const marks = nodeIssueMarks(live, [vt, act])
		expect(marks.get("act")?.severity).toBe("error")
		expect(marks.has("vt")).toBe(false)
		const merged = mergeIssues(playbookIssues([vt, act], edges), live, [vt, act])
		const row = merged.find(r => r.code === "select_must_be_literal")
		expect(row).toMatchObject({ nodeId: "act", inputLabel: "CoPilot Action", severity: "error" })
		expect(groupIssues(merged).map(g => g.nodeId)).toEqual(["act"])
	})

	it("re-binding action_name to a fixed value clears the mark and the row", () => {
		const fixed = node("act", { def: ACTION_DEF, bindings: { hostname: { entity: "host" }, action_name: "SOME-ACTION" }, name: "act_1" })
		const live = liveServerIssues(rec, issueBasis([vt, fixed], edges))
		expect(nodeIssueMarks(live, [vt, fixed]).size).toBe(0)
		expect(mergeIssues(playbookIssues([vt, fixed], edges), live, [vt, fixed]).some(r => r.code === "select_must_be_literal")).toBe(false)
	})

	it("a clean Validate gives an empty, checked-clean list", () => {
		const clean: ServerIssueRecord = { source: "validate", issues: [], basis: issueBasis([vt, act], edges) }
		const live = liveServerIssues(clean, clean.basis)
		expect(isCheckedClean(clean, clean.basis)).toBe(true)
		expect(groupIssues(mergeIssues([], live, [vt, act]))).toEqual([])
	})
})

describe("review fixes (D22): cross-block codes, warnings across refusals, launch, sub-playbooks, client rings", () => {
	it("a data_cycle mark clears on every block once the cycle is broken at one of them", () => {
		const a = node("a", { bindings: { x: { node: "b", path: "v" } } })
		const b = node("b", { bindings: { x: { node: "a", path: "v" } } })
		const rec = record([a, b], [], [issue({ node_id: "a" }), issue({ node_id: "b" })])
		expect(liveServerIssues(rec, rec.basis).map(l => l.canvasId)).toEqual(["a", "b"])
		const fixedA = node("a", { bindings: { x: { entity: "ip" } } })
		// b's own fingerprint is unchanged, yet its cycle mark goes too
		expect(liveServerIssues(rec, issueBasis([fixedA, b], []))).toEqual([])
		expect(nodeIssueMarks(liveServerIssues(rec, issueBasis([fixedA, b], [])), [fixedA, b]).size).toBe(0)
	})

	it("a three-block cycle broken at one block clears the others; a block-scoped code still follows its own block", () => {
		const a = node("a", { bindings: { x: { node: "c", path: "v" } } })
		const b = node("b")
		const c = node("c")
		const d = node("d")
		const edges: IdentityEdge[] = [
			{ source: "a", target: "b" },
			{ source: "b", target: "c" },
			{ source: "c", target: "d" }
		]
		const rec = record([a, b, c, d], edges, [
			issue({ node_id: "b" }),
			issue({ node_id: "c" }),
			issue({ node_id: "d", code: "select_must_be_literal", input: "x" })
		])
		const unlinked = node("a", { bindings: { x: { entity: "ip" } } })
		const live = liveServerIssues(rec, issueBasis([unlinked, b, c, d], edges))
		expect(live.map(l => [l.canvasId, l.issue.code])).toEqual([["d", "select_must_be_literal"]])
	})

	it("warningsOf / afterLaunchSuccess: a successful launch keeps only warnings and never reads as a clean Validate", () => {
		const a = node("a", { bindings: { x: { node: "b", path: "v" } } })
		const b = node("b")
		const errOnly = record([a, b], [], [issue({ code: "select_must_be_literal", node_id: "a" })])
		expect(afterLaunchSuccess(errOnly)).toBeNull()
		expect(afterLaunchSuccess(null)).toBeNull()
		const mixed = record([a, b], [], [issue({ code: "select_must_be_literal" }), issue({ code: "write_in_foreach", severity: "warning" })])
		const after = afterLaunchSuccess(mixed)
		expect(after?.source).toBe("launch")
		expect(after?.issues.map(i => i.code)).toEqual(["write_in_foreach"])
		// validate (errors) → rebind → launch succeeds → undo to the validated graph: never clean
		expect(isCheckedClean(after, mixed.basis)).toBe(false)
		expect(checkState(afterLaunchSuccess(errOnly), mixed.basis)).toBeNull()
	})

	it("carryWarnings keeps the earlier answer's warnings beside a refusal, else the ones already carried", () => {
		const a = node("a")
		const validated = record([a], [], [issue({ code: "write_in_foreach", severity: "warning" }), issue({ code: "select_must_be_literal" })])
		const carried = carryWarnings(validated, null)
		expect(carried?.issues.map(i => i.code)).toEqual(["write_in_foreach"])
		const refusal = record([a], [], [issue({ code: "select_must_be_literal" })], "save")
		// a refusal after a refusal keeps what was carried
		expect(carryWarnings(refusal, carried)).toBe(carried)
		expect(carryWarnings(null, null)).toBeNull()
		// both records are live together, and the carried warning is not counted twice
		const live = liveServerIssues([refusal, carried, carried], issueBasis([a], []))
		expect(live.map(l => [l.issue.code, l.count])).toEqual([
			["select_must_be_literal", 1],
			["write_in_foreach", 1]
		])
	})

	it("a clean Validate of a graph with a sub-playbook is 'partial', never 'clean'", () => {
		const sp = node("sp", { def: { type: "subplaybook", inputs: [] } })
		const a = node("a")
		const rec = record([a, sp], [], [])
		expect(checkState(rec, rec.basis, [a, sp])).toBe("partial")
		expect(isCheckedClean(rec, rec.basis, [a, sp])).toBe(false)
		expect(hasSubplaybook([a, sp])).toBe(true)
		const plain = record([a], [], [])
		expect(checkState(plain, plain.basis, [a])).toBe("clean")
		expect(checkState(record([a], [], [issue()]), plain.basis, [a])).toBeNull()
	})

	it("client rows ring their block too (as errors) and the badge counts what the panel group lists", () => {
		const act = node("act", { def: ACTION_DEF, bindings: { hostname: "", action_name: { node: "a", path: "x" } }, name: "act_1" })
		const a = node("a")
		const rec = record([a, act], [], [issue({ code: "select_must_be_literal", node_id: "act", input: "action_name" })])
		const live = liveServerIssues(rec, rec.basis)
		const client = playbookIssues([a, act], [])
		const marks = nodeIssueMarks(live, [a, act], client)
		const merged = mergeIssues(client, live, [a, act])
		const group = groupIssues(merged).find(g => g.nodeId === "act")
		expect(marks.get("act")?.severity).toBe("error")
		expect(marks.get("act")?.items.length).toBe(group?.issues.length)
		expect(marks.get("act")?.items.map(i => i.code)).toContain("missing_required_input")
		// a client row the server already reported is not counted twice
		const dupe = record([a, act], [], [issue({ code: "missing_required_input", node_id: "act", input: "hostname" })])
		const dupeMarks = nodeIssueMarks(liveServerIssues(dupe, dupe.basis), [a, act], client)
		expect(dupeMarks.get("act")?.items.filter(i => i.code === "missing_required_input")).toHaveLength(1)
	})
})

describe("the launch context in the basis (CF-D1)", () => {
	const sh = node("sh", { def: { type: "shuffle_action_read", inputs: [] } })
	const A = contextKey("00001", null)
	const B = contextKey("00002", null)

	it("a Shuffle issue is live only in the context it was judged in; a structural one in any", () => {
		const rec: ServerIssueRecord = {
			source: "validate",
			issues: [issue({ code: "shuffle_unknown_action", node_id: "sh" }), issue({ code: "missing_required_input", node_id: "sh" })],
			basis: issueBasis([sh], [], A)
		}
		expect(liveServerIssues(rec, issueBasis([sh], [], A)).map(l => l.issue.code)).toEqual(["shuffle_unknown_action", "missing_required_input"])
		expect(liveServerIssues(rec, issueBasis([sh], [], B)).map(l => l.issue.code)).toEqual(["missing_required_input"])
		expect(liveServerIssues(rec, issueBasis([sh], [], contextKey("00001", 7))).map(l => l.issue.code)).toEqual(["missing_required_input"])
	})

	it("a clean check of Shuffle blocks vouches only for its context; without one, the context doesn't matter", () => {
		const clean: ServerIssueRecord = { source: "validate", issues: [], basis: issueBasis([sh], [], A) }
		expect(checkState(clean, issueBasis([sh], [], A), [sh])).toBe("clean")
		expect(checkState(clean, issueBasis([sh], [], B), [sh])).toBeNull()
		const vt = node("vt")
		const plain: ServerIssueRecord = { source: "validate", issues: [], basis: issueBasis([vt], [], A) }
		expect(checkState(plain, issueBasis([vt], [], B), [vt])).toBe("clean")
	})

	it("contextKey treats an empty customer as none; codes and blocks are told by their prefix", () => {
		expect(contextKey("", null)).toBe(contextKey(null, undefined))
		expect(contextKey("00001", 1)).not.toBe(contextKey("00001", 2))
		expect(issueBasis([sh], []).context).toBe(contextKey(null, null))
		expect(isContextIssue("shuffle_needs_customer")).toBe(true)
		expect(isContextIssue("data_cycle")).toBe(false)
		expect(isContextIssue(null)).toBe(false)
		expect(hasShuffleBlock([sh])).toBe(true)
		expect(hasShuffleBlock([node("vt")])).toBe(false)
	})
})

// --- CF-7: the failure-branch and block-result checks in the one issues list ----------------------------------
describe("client checks for failure paths in the merged issues list (CF-7)", () => {
	const fmtDef = { type: "format", inputs: [{ name: "value1", label: "Value 1", required: false }], can_fail: true }
	const fmt = (id: string, over: Partial<IdentityNode["data"]> = {}) => node(id, { def: fmtDef, ...over })
	const CONFLICT_EDGES: IdentityEdge[] = [
		{ source: "a", target: "b" },
		{ source: "a", target: "c", branch: "failure" },
		{ source: "c", target: "b" }
	]

	it("maps each new kind to the backend code", () => {
		expect(CLIENT_CODE["failure-not-allowed"]).toBe("failure_branch_not_allowed")
		expect(CLIENT_CODE["failure-conflict"]).toBe("failure_branch_conflict")
		expect(CLIENT_CODE["meta-path"]).toBe("invalid_block_meta_path")
		expect(CLIENT_CODE["meta-subplaybook"]).toBe("block_meta_of_subplaybook")
	})

	it("treats the codes that depend on other blocks as cross-block", () => {
		for (const code of ["failure_branch_conflict", "failure_branch_not_allowed", "block_meta_of_subplaybook"]) expect(CROSS_BLOCK_CODES.has(code)).toBe(true)
	})

	it("lists a client row with the fixed text verbatim, and drops it under a live server row for the same block, code and input", () => {
		const nodes = [fmt("a"), fmt("b"), fmt("c")]
		const client = playbookIssues(nodes, CONFLICT_EDGES)
		const alone = mergeIssues(client, [], nodes)
		expect(alone).toHaveLength(1)
		expect(alone[0]).toMatchObject({ nodeId: "a", kind: "failure-conflict", code: "failure_branch_conflict", severity: "error" })
		expect(issueRowText(alone[0])).toBe(
			"A block can't follow both a block's failure path and its normal path, directly or further on: that block could never run. Join them with a Join to run after either."
		)
		const server = issue({ code: "failure_branch_conflict", message: "server text", node_id: "a", input: null })
		const live = liveServerIssues(record(nodes, CONFLICT_EDGES, [server]), issueBasis(nodes, CONFLICT_EDGES))
		const merged = mergeIssues(client, live, nodes)
		expect(merged.map(r => [r.kind, r.code, r.detail])).toEqual([["server", "failure_branch_conflict", "server text"]])
	})

	it("a meta-path row carries its input's label, and the block's badge counts what its panel group lists", () => {
		const nodes = [fmt("a"), fmt("r", { bindings: { value1: { node: "a", path: "block_status.x" } } })]
		const client = playbookIssues(nodes, [])
		const rows = mergeIssues(client, [], nodes)
		expect(rows).toHaveLength(1)
		expect(rows[0]).toMatchObject({ nodeId: "r", kind: "meta-path", input: "value1", inputLabel: "Value 1" })
		const marks = nodeIssueMarks([], nodes, client)
		expect(marks.get("r")?.items).toHaveLength(groupIssues(rows).find(g => g.nodeId === "r")?.issues.length ?? -1)
		expect(marks.get("r")?.items[0]).toMatchObject({ code: "invalid_block_meta_path", inputLabel: "Value 1" })
	})
})

describe("cF-8: the optional-binding checks in the issues list", () => {
	const fmt = { type: "format", risk: "read", inputs: [{ name: "value1", label: "Value 1" }] }
	const cmdDef = { type: "velociraptor_command", risk: "change", inputs: [{ name: "command", label: "Command" }] }

	it("playbookIssues yields the CF-8 kinds with the server's fixed texts", () => {
		const reader = node("r", { def: fmt, bindings: { value1: { node: "a", path: "text", optional: true } } })
		const stray = node("s", { def: fmt, bindings: { value1: { node: "a", path: "text", optional: "yes", default: "a\tb" } } })
		const cmd = node("c", { def: cmdDef, bindings: { command: { node: "a", optional: true } } })
		const issues = playbookIssues([node("a"), reader, stray, cmd], [{ source: "r", target: "c" }])
		const pick = (kind: string) => issues.filter(i => i.kind === kind)
		expect(pick("optional-reaches-change")).toEqual([
			{ nodeId: "r", name: "r", kind: "optional-reaches-change", detail: OPTIONAL_TEXTS.optional_reaches_change, input: "value1" }
		])
		expect(pick("invalid-optional-flag")[0]).toMatchObject({ nodeId: "s", input: "value1", detail: OPTIONAL_TEXTS.invalid_optional_flag })
		expect(pick("invalid-binding-default")[0]).toMatchObject({ nodeId: "s", input: "value1", detail: OPTIONAL_TEXTS.invalid_binding_default })
		expect(pick("default-without-optional")[0]).toMatchObject({ nodeId: "s", detail: OPTIONAL_TEXTS.default_without_optional })
		expect(pick("optional-on-change")[0]).toMatchObject({ nodeId: "c", input: "command", detail: OPTIONAL_TEXTS.optional_not_allowed_on_change })
		for (const k of ["invalid-optional-flag", "invalid-binding-default", "default-without-optional", "optional-on-change", "optional-reaches-change"] as const) {
			expect(CLIENT_CODE[k]).toBe(OPTIONAL_KIND_CODE[k])
		}
	})

	it("judges a default against the catalogue's max when given one", () => {
		const reader = node("r", { def: fmt, bindings: { value1: { node: "a", path: "text", optional: true, default: "z".repeat(51) } } })
		expect(playbookIssues([node("a"), reader], [])).toEqual([])
		expect(playbookIssues([node("a"), reader], [], 50).map(i => i.kind)).toEqual(["invalid-binding-default"])
	})

	it("a valid optional binding feeding no change gives no row", () => {
		const reader = node("r", { def: fmt, bindings: { value1: { node: "a", path: "text", optional: true, default: "n/a" } } })
		expect(playbookIssues([node("a"), reader], [{ source: "a", target: "r" }])).toEqual([])
	})

	it("mergeIssues drops the client row when the server sent the same block, code and input", () => {
		const reader = node("r", { def: fmt, bindings: { value1: { node: "a", path: "text", optional: true } } })
		const cmd = node("c", { def: cmdDef })
		const edges = [{ source: "r", target: "c" }]
		const client = playbookIssues([reader, cmd], edges)
		const rec = record([reader, cmd], edges, [
			issue({ code: "optional_reaches_change", message: OPTIONAL_TEXTS.optional_reaches_change, node_id: "r", input: "value1" })
		])
		const merged = mergeIssues(client, liveServerIssues(rec, rec.basis), [reader, cmd])
		const rows = merged.filter(r => r.code === "optional_reaches_change")
		expect(rows).toHaveLength(1)
		expect(rows[0]).toMatchObject({ kind: "server", nodeId: "r", input: "value1", detail: OPTIONAL_TEXTS.optional_reaches_change })
		expect(CROSS_BLOCK_CODES.has("optional_reaches_change")).toBe(true)
	})
})
