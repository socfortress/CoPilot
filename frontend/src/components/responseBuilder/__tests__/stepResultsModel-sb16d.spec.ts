/**
 * SB-16D: a workflow block's step results as a view (sorted by the run's order, only known fields, keys checked), a
 * step's status as a pill, the listing's step keys kept aligned with its steps, and the picker's step rows for a
 * picked workflow (by id or by name, for its customer only). (Named apart from ShuffleStepResults-sb16d.spec.ts: the
 * two would be one file on a case-insensitive disk.)
 */
import type { WorkflowListingLike } from "../shuffleStepResults"
import { describe, expect, it } from "vitest"
import { workflowStepKeys } from "../shuffle"
import {
	isStepResultsBlock,
	STEP_KEYS_FAILED,
	STEP_KEYS_HINT,
	STEP_KEYS_LOADING,
	STEP_KEYS_UNAVAILABLE,
	STEP_KEYS_UNLISTED,
	stepKeyRowsFor,
	stepKeysHint,
	stepResultSubline,
	stepResultsView,
	stepStatusView
} from "../shuffleStepResults"

describe("stepResultsView (SB-16D)", () => {
	it("sorts the steps by index, never by the object's key order", () => {
		const v = stepResultsView({
			step_results: {
				Tag_it: { index: 2, label: "Tag it", app: "TheHive", action: "tag", status: "SUCCESS", result: {} },
				Open_case: { index: 1, label: "Open case", app: "TheHive", action: "create_case", status: "SUCCESS", result: { id: 7 } },
				Look_up: { index: 0, label: "Look up", app: "OpenCTI", action: "search", status: "FAILURE", result: { found: false } }
			}
		})
		expect(v?.steps.map(s => s.key)).toEqual(["Look_up", "Open_case", "Tag_it"])
		expect(v?.steps[1].result).toEqual({ id: 7 })
		expect(v?.truncated).toBe(false)
	})

	it("puts a step without a usable index last, ties by key", () => {
		const v = stepResultsView({
			step_results: { b: { index: "x", result: {} }, a: { index: 1.5, result: {} }, c: { index: 0, result: {} } }
		})
		expect(v?.steps.map(s => [s.key, s.index])).toEqual([
			["c", 0],
			["a", null],
			["b", null]
		])
	})

	it("drops a key that isn't a step key and a value that isn't an object", () => {
		const raw: unknown = JSON.parse('{"step_results":{"__proto__":{"index":0},"1abc":{"index":1},"a.b":{"index":2},"ok":{"index":3},"bad":[1],"nul":null}}')
		expect(stepResultsView(raw)?.steps.map(s => s.key)).toEqual(["ok"])
	})

	it("reads every flag only when it is exactly true, and the block-level truncation", () => {
		const v = stepResultsView({
			step_results: {
				a: { index: 0, result: null, result_truncated: true, result_omitted: true, duplicate_label: true, unmatched: true, repeated: true },
				b: { index: 1, result: {}, result_truncated: "yes", result_omitted: 1, duplicate_label: "true", unmatched: {}, repeated: [] }
			},
			step_results_truncated: true
		})
		expect(v?.steps[0]).toMatchObject({ resultTruncated: true, resultOmitted: true, duplicateLabel: true, unmatched: true, repeated: true, result: null })
		expect(v?.steps[1]).toMatchObject({ resultTruncated: false, resultOmitted: false, duplicateLabel: false, unmatched: false, repeated: false })
		expect(v?.truncated).toBe(true)
		expect(stepResultsView({ step_results: {}, step_results_truncated: "true" })?.truncated).toBe(false)
	})

	it("is null without a step_results object", () => {
		expect(stepResultsView(null)).toBeNull()
		expect(stepResultsView({})).toBeNull()
		expect(stepResultsView({ step_results: [] })).toBeNull()
		expect(stepResultsView({ step_results: "x" })).toBeNull()
		expect(stepResultsView([1])).toBeNull()
	})

	it("says app · action only when one is stated", () => {
		expect(stepResultSubline({ app: "TheHive", action: "tag" })).toBe("TheHive · tag")
		expect(stepResultSubline({ app: "", action: "tag" })).toBe("tag")
		expect(stepResultSubline({ app: "", action: "" })).toBeNull()
	})
})

describe("stepStatusView (SB-16D)", () => {
	it("maps Shuffle's statuses to a tone, an icon and a word", () => {
		expect(stepStatusView("SUCCESS")).toEqual({ word: "Success", tone: "success", icon: "carbon:checkmark-filled" })
		expect(stepStatusView("FAILURE")).toEqual({ word: "Failure", tone: "error", icon: "carbon:warning-filled" })
		expect(stepStatusView("ABORTED")).toEqual({ word: "Aborted", tone: "error", icon: "carbon:warning-filled" })
		expect(stepStatusView("EXECUTING")).toEqual({ word: "Executing", tone: "warning", icon: "carbon:warning-alt" })
		expect(stepStatusView("")).toEqual({ word: "No status", tone: "muted", icon: "carbon:circle-dash" })
		expect(stepStatusView("WAITING_FOR_X").word).toBe("Waiting for x")
	})
})

describe("workflowStepKeys (SB-16D)", () => {
	it("keeps every slot aligned with steps_detail, a bad entry null", () => {
		expect(
			workflowStepKeys([
				{ key: "Step", label: "Step", duplicate_label: true },
				"x",
				{ key: "1bad", label: "Bad" },
				{ key: "Get_case", label: 3, duplicate_label: "yes" }
			])
		).toEqual([{ key: "Step", label: "Step", duplicate: true }, null, null, { key: "Get_case", label: "", duplicate: false }])
		expect(workflowStepKeys(null)).toEqual([])
		expect(workflowStepKeys({ key: "a" })).toEqual([])
	})
})

const KEYS = [
	{ key: "Step", label: "Step", duplicate_label: true },
	{ key: "Step_2", label: "Step", duplicate_label: true },
	{ key: "Get_case", label: "Get case", duplicate_label: false }
]

function listing(customer = "acme", stepKeys = workflowStepKeys(KEYS)): WorkflowListingLike {
	return {
		entries: [
			{
				displayName: "Triage",
				identifier: "wf-1",
				meta: {
					kind: "shuffle_workflow",
					shuffle: {
						customer,
						stepKeys,
						stepsDetail: [
							{ label: "Step", app: "HTTP", action: "GET", risk: "read" },
							{ label: "Step", app: null, action: "POST", risk: "read" },
							{ label: "Get case", app: "TheHive 5", action: "get_case", risk: "read" }
						]
					}
				}
			},
			{ displayName: "Other", identifier: "wf-x", meta: { kind: "shuffle", shuffle: { customer } } }
		]
	}
}

describe("stepKeyRowsFor (SB-16D)", () => {
	it("lists one row per key with its label, duplicate flag, app · action and result path", () => {
		expect(stepKeyRowsFor(listing(), "acme", "wf-1")).toEqual([
			{ key: "Step", label: "Step", duplicate: true, sub: "HTTP · GET", resultPath: "step_results.Step.result" },
			{ key: "Step_2", label: "Step", duplicate: true, sub: "POST", resultPath: "step_results.Step_2.result" },
			{ key: "Get_case", label: "Get case", duplicate: false, sub: "TheHive 5 · get_case", resultPath: "step_results.Get_case.result" }
		])
	})

	it("matches a template's name:<Workflow> by its name", () => {
		expect(stepKeyRowsFor(listing(), "acme", "name:Triage")?.map(r => r.key)).toEqual(["Step", "Step_2", "Get_case"])
		expect(stepKeyRowsFor(listing(), "acme", "name:Nope")).toBeNull()
	})

	it("is null for another customer's workflow, no workflow, a non-literal binding or an unlisted id", () => {
		expect(stepKeyRowsFor(listing("globex"), "acme", "wf-1")).toBeNull()
		expect(stepKeyRowsFor(listing(), null, "wf-1")).toBeNull()
		expect(stepKeyRowsFor(listing(), "acme", "")).toBeNull()
		expect(stepKeyRowsFor(listing(), "acme", "  ")).toBeNull()
		expect(stepKeyRowsFor(listing(), "acme", { node: "n1", path: "id" })).toBeNull()
		expect(stepKeyRowsFor(listing(), "acme", "wf-unlisted")).toBeNull()
		expect(stepKeyRowsFor(listing(), "acme", "wf-x")).toBeNull()
		expect(stepKeyRowsFor(null, "acme", "wf-1")).toBeNull()
	})

	it("is null for a workflow whose listing names no step key", () => {
		expect(stepKeyRowsFor(listing("acme", []), "acme", "wf-1")).toBeNull()
		expect(stepKeyRowsFor(listing("acme", [null, null]), "acme", "wf-1")).toBeNull()
	})

	it("only the three workflow run blocks carry step results", () => {
		expect(isStepResultsBlock("shuffle_workflow_read")).toBe(true)
		expect(isStepResultsBlock("shuffle_workflow_change")).toBe(true)
		expect(isStepResultsBlock("shuffle_action_read")).toBe(false)
		expect(isStepResultsBlock("shuffle_workflow_runs")).toBe(false)
	})
})

describe("stepKeysHint (SB-16D)", () => {
	it("asks for a workflow only when none is chosen as a literal", () => {
		expect(stepKeysHint(undefined, "ready")).toBe(STEP_KEYS_HINT)
		expect(stepKeysHint("  ", "loading")).toBe(STEP_KEYS_HINT)
		expect(stepKeysHint({ node: "x", path: "id" }, "ready")).toBe(STEP_KEYS_HINT)
	})

	it("tells a chosen workflow's listing loading, failed, unavailable and unlisted apart", () => {
		expect(stepKeysHint("wf-1", "loading")).toBe(STEP_KEYS_LOADING)
		expect(stepKeysHint("wf-1", "idle")).toBe(STEP_KEYS_LOADING)
		expect(stepKeysHint("wf-1", "error")).toBe(STEP_KEYS_FAILED)
		expect(stepKeysHint("wf-1", "degraded")).toBe(STEP_KEYS_FAILED)
		expect(stepKeysHint("wf-1", "unknown")).toBe(STEP_KEYS_FAILED)
		expect(stepKeysHint("wf-1", "not_configured")).toBe(STEP_KEYS_UNAVAILABLE)
		expect(stepKeysHint("wf-1", "ready")).toBe(STEP_KEYS_UNLISTED)
		expect(stepKeysHint("name:Triage", undefined)).toBe(STEP_KEYS_UNLISTED)
	})
})
