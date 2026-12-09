/**
 * SBD-3: a successful launch's `warnings` (backend RunResponse.warnings, e.g. SB-4's shuffle_runs_blocked) are listed
 * with the issues as the server's text, never as errors and never blocking: launchWarnings reads them (a 2xx launch was
 * never refused, so each is a warning), afterLaunchAnswer keeps today's result when there are none and otherwise
 * records them on the launched canvas with the earlier warnings carried beside them, and launchWarningsText is the toast.
 */
import type { ServerIssueRecord } from "../validationIssues"
import type { PlaybookValidationIssue } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import {
	afterLaunchAnswer,
	afterLaunchSuccess,
	checkState,
	contextKey,
	issueBasis,
	launchWarnings,
	launchWarningsText,
	liveServerIssues,
	mergeIssues
} from "../validationIssues"

const RUNS_BLOCKED = "Shuffle is refusing runs: the organization's app-run limit is reached"
const HOSTILE = `<img src=x onerror="alert(1)">`

const basis = issueBasis([], [], contextKey("00001", null))

function warn(code: string, message: string): PlaybookValidationIssue {
	return { code, message, severity: "warning", node_id: null, input: null }
}

describe("launchWarnings (SBD-3)", () => {
	it("reads every well-formed item as a warning, whatever severity it carried, and drops the rest", () => {
		const raw = [
			{ code: "shuffle_runs_blocked", message: RUNS_BLOCKED, severity: "warning" },
			{ code: "odd", message: "an error-looking warning", severity: "error", node_id: "n1", input: "x" },
			{ code: "no-message" },
			"text",
			null,
			{ message: "no code" }
		]
		expect(launchWarnings(raw)).toEqual([
			{ code: "shuffle_runs_blocked", message: RUNS_BLOCKED, severity: "warning", node_id: null, input: null },
			{ code: "odd", message: "an error-looking warning", severity: "warning", node_id: "n1", input: "x" }
		])
	})

	it("reads an older backend's answer (no warnings) and a non-list as none", () => {
		expect(launchWarnings(undefined)).toEqual([])
		expect(launchWarnings(null)).toEqual([])
		expect(launchWarnings({ code: "x", message: "y" })).toEqual([])
	})
})

describe("afterLaunchAnswer (SBD-3)", () => {
	const earlier: ServerIssueRecord = {
		source: "validate",
		issues: [warn("shuffle_runs_blocked", RUNS_BLOCKED), { ...warn("missing_required_input", "x"), severity: "error" }],
		basis
	}
	const carried: ServerIssueRecord = { source: "save", issues: [warn("other_warning", "kept")], basis }

	it("is exactly afterLaunchSuccess when the launch answered none", () => {
		expect(afterLaunchAnswer(earlier, carried, [], basis)).toEqual({ server: afterLaunchSuccess(earlier), carried })
		expect(afterLaunchAnswer(null, null, [], basis)).toEqual({ server: null, carried: null })
	})

	it("records the launch's warnings on the launched canvas and carries the earlier ones", () => {
		const launched = issueBasis([], [], contextKey("00001", null))
		const warnings = [warn("shuffle_runs_blocked", RUNS_BLOCKED)]
		const next = afterLaunchAnswer(earlier, carried, warnings, launched)
		expect(next.server).toEqual({ source: "launch", issues: warnings, basis: launched })
		expect(next.server?.issues).not.toBe(warnings)
		// the earlier answer's warnings, re-labelled as the launch's (its error is gone: the launch passed)
		expect(next.carried?.source).toBe("launch")
		expect(next.carried?.issues).toEqual([warn("shuffle_runs_blocked", RUNS_BLOCKED)])
		// with no earlier warnings the carried ones stay
		expect(afterLaunchAnswer(null, carried, warnings, launched).carried).toBe(carried)
	})

	it("lists each warning once (a carried copy collapses) and never reads as a clean check", () => {
		const warnings = [warn("shuffle_runs_blocked", RUNS_BLOCKED), warn("shuffle_other", HOSTILE)]
		const next = afterLaunchAnswer(earlier, null, warnings, basis)
		const live = liveServerIssues([next.server, next.carried], basis)
		expect(live.map(l => l.issue.code)).toEqual(["shuffle_runs_blocked", "shuffle_other"])
		expect(live.every(l => l.issue.severity === "warning")).toBe(true)
		expect(checkState(next.server, basis, [])).toBeNull()
		// the issues panel shows the server's text as given (escaped by the view, never rewritten here)
		const rows = mergeIssues([], live, [])
		expect(rows.map(r => r.detail)).toEqual([RUNS_BLOCKED, HOSTILE])
		expect(rows.every(r => r.severity === "warning" && r.kind === "server")).toBe(true)
	})

	it("hides a Shuffle warning once the customer changes, as Validate's do", () => {
		const next = afterLaunchAnswer(null, null, [warn("shuffle_runs_blocked", RUNS_BLOCKED)], basis)
		expect(liveServerIssues([next.server, next.carried], issueBasis([], [], contextKey("00002", null)))).toEqual([])
	})
})

describe("launchWarningsText (SBD-3)", () => {
	it("says nothing without warnings, the server text for one, a count for several", () => {
		expect(launchWarningsText([])).toBeNull()
		expect(launchWarningsText([warn("shuffle_runs_blocked", RUNS_BLOCKED)])).toBe(`The run started with a warning: ${RUNS_BLOCKED}`)
		expect(launchWarningsText([warn("a", "one"), warn("b", "two")])).toBe("The run started with 2 different warnings: see Issues")
	})

	it("says one text carried by every block once, with how many blocks carry it", () => {
		const three = [warn("shuffle_runs_blocked", RUNS_BLOCKED), warn("shuffle_runs_blocked", RUNS_BLOCKED), warn("shuffle_runs_blocked", RUNS_BLOCKED)]
		expect(launchWarningsText(three)).toBe(`The run started with a warning: ${RUNS_BLOCKED} (3 blocks)`)
		// two kinds among four rows are counted as two
		expect(launchWarningsText([...three, warn("other", "two")])).toBe("The run started with 2 different warnings: see Issues")
	})
})
