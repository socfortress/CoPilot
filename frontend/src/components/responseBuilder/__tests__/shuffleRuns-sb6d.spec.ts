/**
 * SB-6D: "Recent runs of a Shuffle workflow" (`shuffle_workflow_runs`) in the builder's model. Its result as a view
 * (newest first as sent, every flag the server sets, junk rows skipped, nothing for a failed block's data), its status
 * pills and durations, the server's texts word for word, its entry in the Shuffle app's Run history group (read-only,
 * no egress, untrusted output, `limit` empty, shared org refused with the server's text), never counted as a write,
 * never in a for-each, and the datapaths it offers.
 */
import type { PlaybookNodeType } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { actionIdentifier, blockBadges, inputRows } from "../blockView"
import { buildCatalog, riskWordFor } from "../catalog"
import { declaredOutputs } from "../datapaths"
import { foreachRefusal, RUNS_IN_FOREACH_TEXT, SHUFFLE_RUNS_TYPE } from "../shuffleForeach"
import { clearShuffleLabels, rememberShuffleWorkflowName } from "../shuffleLabels"
import {
	droppedTag,
	isShuffleRunsType,
	LISTING_CUT_TAG,
	MORE_TAG,
	RESULT_CUT_TAG,
	RUNS_EMPTY_TEXT,
	RUNS_GROUP,
	RUNS_ISSUE_TEXTS,
	RUNS_LIMIT_INVALID,
	RUNS_NOT_IN_FOREACH,
	RUNS_NOTE,
	RUNS_RATE_LIMITED,
	RUNS_READS_BUSY,
	RUNS_TOO_LARGE,
	RUNS_WORKFLOW_NEEDED,
	runStatusPill,
	secondsText,
	shuffleRecentRunsView,
	STEPS_UNLISTED_TEXT,
	stepsMoreText
} from "../shuffleRuns"
import { blastChips } from "../workspace"
import { CUSTOMER, SHARED, SHARED_WORKFLOWS, sharedStatus, shuffleData, statusAnswer } from "./fixtures/shuffle"
import { datastoreDefs } from "./fixtures/shuffleDatastore"
import { runsData, runsDef, runsSources } from "./fixtures/shuffleRuns"

const KEY = "node:shuffle_workflow_runs"

function runsEntry(sources = runsSources()) {
	const model = buildCatalog(sources)
	const e = model.byKey.get(KEY)
	if (!e) throw new Error("no runs entry")
	return { model, e }
}

describe("shuffleRecentRunsView (SB-6D)", () => {
	it("maps every run newest first as sent, with local and UTC times", () => {
		const v = shuffleRecentRunsView(runsData())
		expect(v).not.toBeNull()
		if (!v) return
		expect(v.header).toBe("2 recent run(s) of Enrich IP")
		expect(v.rows.map(r => r.executionId)).toEqual(["3f1c9a2e-7b1d-4c55-9a0e-1d2b3c4d5e6f", "9a8b7c6d-0000-4111-8222-333344445555"])
		const [first, second] = v.rows
		expect(first.position).toBe(1)
		expect(first.pill).toMatchObject({ word: "Finished", tone: "success", icon: "carbon:checkmark-filled", raw: "FINISHED" })
		expect(first.started?.utc).toBe("2026-11-26T10:00:00.000Z")
		expect(first.started?.local).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/) // DE-9: no milliseconds
		expect(first.completed?.utc).toBe("2026-11-26T10:03:20.000Z")
		expect(first.duration).toBe("3.3 min")
		expect(first.appRefused).toBe(true)
		expect(first.steps.map(s => [s.label, s.app, s.action, s.pill.tone])).toEqual([
			["Look up IP", "OpenCTI", "search", "success"],
			["Open case", "TheHive 5", "create_case", "error"]
		])
		expect(first.result).toEqual({ verdict: "benign", score: 3 })
		expect(second.pill.tone).toBe("error")
		expect(second.started).toBeNull()
		expect(second.duration).toBe("")
		expect(second.stepsListed).toBe(false)
		expect(v.more).toBe(false)
		expect(v.listingCut).toBe(false)
		expect(v.dropped).toBe(0)
	})

	it("reads more, the cut listing and the entries left out", () => {
		const v = shuffleRecentRunsView(runsData({ more: true, listing_truncated: true, dropped: 3 }))
		expect(v).toMatchObject({ more: true, listingCut: true, dropped: 3 })
		expect(droppedTag(3)).toBe("3 entries left out")
		expect(droppedTag(1)).toBe("1 entry left out")
		expect(MORE_TAG).toBe("Shuffle has more runs")
		expect(LISTING_CUT_TAG).toBe("Listing cut")
	})

	it("reads cut steps, unlisted steps, an app refusal and a cut result", () => {
		const data = runsData()
		data.runs[0] = { ...data.runs[0], steps_truncated: true, step_count: 30, result_truncated: true, execution_id: null }
		const v = shuffleRecentRunsView(data)
		const row = v?.rows[0]
		expect(row?.stepsTruncated).toBe(true)
		expect(row?.stepCount).toBe(30)
		expect(stepsMoreText(30)).toBe("+ more steps not shown (of 30)")
		expect(row?.resultTruncated).toBe(true)
		expect(row?.executionId).toBeNull()
		expect(v?.rows[1].stepsListed).toBe(false)
		expect(STEPS_UNLISTED_TEXT).toBe("Shuffle didn't list this run's steps")
		expect(RESULT_CUT_TAG).toBe("Result cut at 16 KB")
	})

	it("an empty listing has a header and no rows", () => {
		const v = shuffleRecentRunsView(runsData({ runs: [], count: 0 }))
		// the empty state says there are none: the header never reads "0 recent run(s)"
		expect(v?.header).toBe("Recent runs of Enrich IP")
		expect(v?.rows).toEqual([])
		expect(RUNS_EMPTY_TEXT).toBe("Shuffle has no runs of this workflow in its recent executions")
	})

	it("is null for anything that isn't the block's result", () => {
		for (const d of [null, undefined, [], {}, "runs", { error: RUNS_RATE_LIMITED }, { runs: "nope" }]) {
			expect(shuffleRecentRunsView(d)).toBeNull()
		}
	})

	it("skips junk rows and steps, keeping each run's index for its datapath", () => {
		const data = { workflow_name: "", workflow_id: "wf-9", runs: ["x", null, { status: "WAITING", steps: [null, "s", { label: "ok" }] }] }
		const v = shuffleRecentRunsView(data)
		expect(v?.workflowName).toBe("wf-9")
		expect(v?.rows).toHaveLength(1)
		expect(v?.rows[0].index).toBe(2)
		expect(v?.rows[0].steps.map(s => s.label)).toEqual(["ok"])
		expect(v?.count).toBe(1)
	})
})

describe("run status pills and durations (SB-6D)", () => {
	it("finished is success, aborted and failure are errors, running is neutral and waiting (SB-15) a warning", () => {
		expect(runStatusPill("FINISHED").tone).toBe("success")
		expect(runStatusPill("ABORTED").tone).toBe("error")
		expect(runStatusPill("FAILURE").tone).toBe("error")
		expect(runStatusPill("EXECUTING")).toMatchObject({ tone: "neutral", word: "Running" })
		expect(runStatusPill("WAITING")).toMatchObject({ tone: "warning", word: "Waiting", icon: "carbon:time" })
		expect(runStatusPill("Weird")).toMatchObject({ tone: "neutral", word: "Weird", raw: "Weird" })
		expect(runStatusPill("")).toMatchObject({ word: "No status", tone: "neutral" })
		for (const s of ["FINISHED", "ABORTED", "EXECUTING", "WAITING", "x", null]) {
			const p = runStatusPill(s)
			expect(p.icon).toMatch(/^carbon:/)
			expect(p.word).not.toBe("")
		}
	})

	it("formats whole seconds with the builder's one duration formatter (RB-19)", () => {
		expect(secondsText(0)).toBe("under 1 s")
		expect(secondsText(45)).toBe("45 s")
		expect(secondsText(200)).toBe("3.3 min")
		expect(secondsText(3725)).toBe("62.1 min")
		expect(secondsText(null)).toBe("")
		expect(secondsText(-1)).toBe("")
		expect(secondsText(1.5)).toBe("")
	})
})

describe("the server's texts, word for word (SB-6D)", () => {
	it("copies backend domain/shuffle.py and domain/validate.py", () => {
		expect(RUNS_RATE_LIMITED).toBe(
			"Shuffle is rate-limiting this organization; the request for this workflow's recent runs was not sent (nothing was run)"
		)
		expect(RUNS_READS_BUSY).toBe("Another listing of Shuffle workflow runs is in progress; nothing was asked, try again shortly")
		expect(RUNS_TOO_LARGE).toBe("This workflow's recent runs are too large for CoPilot to list; nothing was run")
		expect(RUNS_LIMIT_INVALID).toBe("Choose how many runs to list: 1 to 10")
		expect(RUNS_NOT_IN_FOREACH).toBe("Recent runs of a Shuffle workflow lists one workflow's runs, so it can't run once per item; nothing was sent")
		expect(RUNS_WORKFLOW_NEEDED).toBe("Choose which of this customer's Shuffle workflows to list the recent runs of")
		expect(RUNS_ISSUE_TEXTS).toEqual({
			shuffle_runs_in_foreach: "Recent runs of a Shuffle workflow lists one workflow's runs; it can't run inside a for-each.",
			shuffle_runs_limit_invalid: "Choose how many runs to list: 1 to 10.",
			shuffle_runs_too_many_blocks: "A run may hold at most 2 Recent runs of a Shuffle workflow blocks."
		})
		expect(RUNS_NOTE).toBe("Reads Shuffle's record only: runs nothing, uses no app run.")
	})
})

describe("apps & Actions: the Recent runs entry (SB-6D)", () => {
	it("sits in the Shuffle app's Run history group, between Workflows and Datastore", () => {
		const sources = runsSources()
		const nt = sources.nodeTypes.data
		if (nt) nt.node_types = [...nt.node_types, ...datastoreDefs()]
		const { model, e } = runsEntry(sources)
		expect(e.appId).toBe("shuffle")
		expect(e.groupPath).toEqual([RUNS_GROUP])
		const app = model.apps.find(a => a.id === "shuffle")
		const groups = [...new Set((app?.entries ?? []).map(x => x.groupPath[0]))]
		expect(groups.indexOf("Workflows")).toBeLessThan(groups.indexOf(RUNS_GROUP))
		expect(groups.indexOf(RUNS_GROUP)).toBeLessThan(groups.indexOf("Datastore"))
	})

	it("is read-only, sends nothing out and marks its output untrusted", () => {
		const { e } = runsEntry()
		expect(e.risk).toBe("read")
		expect(riskWordFor(e.risk, e.appId)).toBe("Read-only")
		expect(e.egress).toBeNull()
		expect(e.untrusted).toBe(true)
		expect(e.nodeType).toBe(SHUFFLE_RUNS_TYPE)
		expect(isShuffleRunsType(e.nodeType)).toBe(true)
	})

	it("presets no workflow and an empty limit (5 runs), never the first option", () => {
		const { e } = runsEntry()
		expect(e.preset.bindings).toEqual({ workflow_id: "", limit: "" })
	})

	it("a shared organization refuses it with the server's text", () => {
		const refused = runsEntry(runsSources({ data: shuffleData(CUSTOMER, { status: sharedStatus(false) }) })).e
		expect(refused.available).toBe(false)
		expect(refused.unavailableReason).toBe(SHARED)
		const usable = runsEntry(
			runsSources({ data: shuffleData(CUSTOMER, { status: sharedStatus(true), workflows: { success: true, message: SHARED_WORKFLOWS, workflows: [], shared: true } }) })
		).e
		expect(usable.available).toBe(false)
		expect(usable.unavailableReason).toBe(SHARED_WORKFLOWS)
	})

	it("an unavailable Shuffle says why; no customer leaves it available", () => {
		const down = runsEntry(runsSources({ data: shuffleData(CUSTOMER, { status: statusAnswer(false, "no org mapped") }) })).e
		expect(down.available).toBe(false)
		expect(down.unavailableReason).toBe("no org mapped")
		const none = runsEntry(runsSources({ customer: null, data: null })).e
		expect(none.available).toBe(true)
	})

	it("the Shuffle app is shown when only the runs block is offered", () => {
		const { model } = runsEntry(runsSources({}, { withShuffleDefs: false }))
		const app = model.apps.find(a => a.id === "shuffle")
		expect(app?.entries.map(x => x.key)).toEqual([KEY])
	})
})

describe("never a write, never in a for-each (SB-6D)", () => {
	const def: PlaybookNodeType = runsDef()

	it("counts as no write in the blast radius", () => {
		const chips = blastChips([{ data: { def, bindings: { workflow_id: "wf-1", limit: "" }, foreach: null } }])
		expect(chips.map(c => c.key)).toEqual(["blocks"])
		expect(chips.some(c => c.text.includes("via Shuffle") || c.text.includes("to CoPilot"))).toBe(false)
	})

	it("its card says untrusted output, not a write, not an egress", () => {
		const badges = blockBadges(def, null, {})
		expect(badges.map(b => b.word)).toEqual(["Untrusted output"])
	})

	it("is refused in a for-each with the server's text", () => {
		expect(foreachRefusal(SHUFFLE_RUNS_TYPE, "read")).toBe(RUNS_IN_FOREACH_TEXT)
	})

	it("offers workflow_name, runs (with its item fields), count and more", () => {
		const leaves = declaredOutputs(def)
		const paths = leaves.map(l => l.path)
		for (const p of ["workflow_name", "runs", "count", "more"]) expect(paths).toContain(p)
		const runs = leaves.find(l => l.path === "runs")
		for (const f of ["execution_id", "status", "steps", "result", "steps_listed", "app_refused"]) expect(runs?.itemFields).toContain(f)
	})
})

describe("the canvas card of a Recent runs block (SB-6D)", () => {
	it("names the workflow it lists once the workflows are read, the raw id before; workflow blocks' summaries never move", () => {
		clearShuffleLabels()
		const before = inputRows(runsDef(), { workflow_id: "wf-1", limit: "" }, {}, {}).rows.find(r => r.name === "workflow_id")
		expect(before?.text).toBe("wf-1")
		buildCatalog(runsSources())
		const after = inputRows(runsDef(), { workflow_id: "wf-1", limit: "" }, {}, {}).rows.find(r => r.name === "workflow_id")
		expect(after?.text).toBe("Enrich IP")
		rememberShuffleWorkflowName(CUSTOMER, "wf-x", "Contain host")
		expect(inputRows(runsDef(), { workflow_id: "wf-x" }, {}, {}).rows.find(r => r.name === "workflow_id")?.text).toBe("Contain host")
		// a Shuffle workflow read block's identifier (its auto name and summary) stays the id, as before SB-6
		const readDef = { ...runsDef(), type: "shuffle_workflow_read" }
		expect(actionIdentifier({ def: readDef, bindings: { workflow_id: "wf-1" } })?.text).toBe("wf-1")
		clearShuffleLabels()
	})
})
