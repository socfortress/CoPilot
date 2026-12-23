/**
 * DE-3: a dry run executes nothing, so it never reads as a green, finished response. Its executed (`ok`) blocks read
 * "Would run" (info) through the one helper every surface uses (blockView statusView), a block whose preview would be
 * refused reads "Would be refused" (warning), and the run reads "Dry run finished — N of M blocks would run". A live
 * run's words and tones are unchanged, and every other dry-run status keeps its own text.
 */
import type { PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { readdirSync, readFileSync, statSync } from "node:fs"
import { join, resolve } from "node:path"
import { describe, expect, it } from "vitest"
import {
	DRY_RUN_OK_VIEW,
	DRY_RUN_REFUSED_VIEW,
	dryRunExtras,
	dryRunHasRefusals,
	dryRunResultRefused,
	dryRunTally,
	isDryRunData,
	isDryRunOk,
	isDryRunResult,
	resultStatusView,
	STATUS_VIEW,
	statusView,
	wouldRefuse
} from "../blockView"
import { runOutcomeText } from "../graphView"
import { runDoneView } from "../runState"
import { rollupResult } from "../subplaybookRuns"

const SUCCESS_OK = { word: "OK", icon: "carbon:checkmark-filled", tone: "success" }

function row(status: PlaybookNodeRun["status"], data?: unknown): { status: string; data?: unknown } {
	return { status, data }
}

describe("statusView: a dry run's ok reads 'Would run' (DE-3)", () => {
	it("a dry-run ok is 'Would run', play-outline, info", () => {
		expect(statusView("ok", { dry_run: true })).toEqual({ word: "Would run", icon: "carbon:play-outline", tone: "info" })
		expect(statusView("ok", { dry_run: true, resolved_inputs: { a: "1" } })).toEqual(DRY_RUN_OK_VIEW)
		// CF-8: an input on its default is still a would-run block
		expect(statusView("ok", { dry_run: true, defaulted_inputs: ["value2"] }).word).toBe("Would run")
	})

	it("a dry-run ok that would be refused reads 'Would be refused' (warning)", () => {
		expect(statusView("ok", { dry_run: true, would_refuse: "untrusted command input" })).toEqual({
			word: "Would be refused",
			icon: "carbon:warning-alt",
			tone: "warning"
		})
		expect(statusView("ok", { dry_run: true, would_refuse: "x" })).toEqual(DRY_RUN_REFUSED_VIEW)
		// an empty or absent reason is no refusal
		expect(statusView("ok", { dry_run: true, would_refuse: "" }).word).toBe("Would run")
		expect(statusView("ok", { dry_run: true, would_refuse: null }).word).toBe("Would run")
	})

	it("the run-level flag alone marks it too", () => {
		expect(statusView("ok", {}, { dryRun: true }).word).toBe("Would run")
		expect(statusView("ok", undefined, { dryRun: true }).tone).toBe("info")
		expect(statusView("ok", {}, { dryRun: false })).toEqual(SUCCESS_OK)
	})

	it("a live ok, and data that only looks like a dry run, stay 'OK' (success)", () => {
		expect(statusView("ok")).toEqual(SUCCESS_OK)
		expect(statusView("ok", {})).toEqual(SUCCESS_OK)
		expect(statusView("ok", { dry_run: false })).toEqual(SUCCESS_OK)
		expect(statusView("ok", { dry_run: "true" })).toEqual(SUCCESS_OK)
		expect(statusView("ok", { dry_run: 1 })).toEqual(SUCCESS_OK)
		expect(statusView("ok", [true])).toEqual(SUCCESS_OK)
		expect(statusView("ok", null)).toEqual(SUCCESS_OK)
		// an inherited property is not the block's own flag
		expect(statusView("ok", Object.create({ dry_run: true }))).toEqual(SUCCESS_OK)
		// a result naming "constructor" breaks nothing
		expect(statusView("ok", { constructor: "x" })).toEqual(SUCCESS_OK)
		expect(statusView("ok", { constructor: "x", dry_run: true }).word).toBe("Would run")
	})

	it("every other dry-run status keeps its own view", () => {
		expect(statusView("skipped", { dry_run: true, failure_path: true })).toEqual(STATUS_VIEW.skipped)
		expect(statusView("skipped", { dry_run: true, failure_path: true, would_refuse: "x" }).word).toBe("Skipped")
		expect(statusView("error", { dry_run: true })).toEqual(STATUS_VIEW.error)
		expect(statusView("pending", { dry_run: true })).toEqual(STATUS_VIEW.pending)
		expect(statusView("error", { dry_run: true }, { dryRun: true }).word).toBe("Error")
	})

	it("the STATUS_VIEW table itself is unchanged, and the view handed out is a copy", () => {
		expect(STATUS_VIEW.ok).toEqual(SUCCESS_OK)
		const v = statusView("ok", { dry_run: true })
		v.word = "changed"
		expect(statusView("ok", { dry_run: true }).word).toBe("Would run")
		expect(DRY_RUN_OK_VIEW.word).toBe("Would run")
	})

	it("the predicates read only own, exact values", () => {
		expect(isDryRunData({ dry_run: true })).toBe(true)
		expect(isDryRunData({ dry_run: "true" })).toBe(false)
		expect(isDryRunData([])).toBe(false)
		expect(isDryRunData(undefined)).toBe(false)
		expect(isDryRunOk("ok", { dry_run: true })).toBe(true)
		expect(isDryRunOk("skipped", { dry_run: true })).toBe(false)
		expect(isDryRunOk(null, { dry_run: true })).toBe(false)
		expect(isDryRunOk("ok", {}, { dryRun: true })).toBe(true)
		expect(wouldRefuse({ would_refuse: "reason" })).toBe(true)
		expect(wouldRefuse({ would_refuse: false })).toBe(false)
		expect(wouldRefuse({})).toBe(false)
	})
})

describe("dryRunTally and dryRunExtras (DE-3)", () => {
	it("counts would run, refused, failure-path skips and other skips", () => {
		const t = dryRunTally(
			[
				row("ok", { dry_run: true }),
				row("ok", { dry_run: true }),
				row("ok", { dry_run: true, would_refuse: "untrusted" }),
				row("skipped", { dry_run: true, failure_path: true }),
				row("skipped", { dry_run: true, failure_path: true }),
				row("skipped", null)
			],
			3
		)
		expect(t).toEqual({ wouldRun: 2, refused: 1, failurePathSkipped: 2, failurePathRefused: 0, otherSkipped: 1 })
		expect(dryRunExtras(t)).toEqual(["1 would be refused", "2 skipped (failure path)", "1 skipped"])
	})

	it("without rows, the server's ok count is what would run", () => {
		expect(dryRunTally(null, 4)).toEqual({ wouldRun: 4, refused: 0, failurePathSkipped: 0, failurePathRefused: 0, otherSkipped: 0 })
		expect(dryRunTally([], 2).wouldRun).toBe(2)
		expect(dryRunTally(undefined, Number.NaN).wouldRun).toBe(0)
	})

	it("says nothing extra when nothing was refused or skipped", () => {
		expect(dryRunExtras({ wouldRun: 4, refused: 0, failurePathSkipped: 0, failurePathRefused: 0, otherSkipped: 0 })).toEqual([])
	})
})

describe("runOutcomeText: a finished dry run (DE-3)", () => {
	it("all blocks would run: info, play-outline, 'blocks would run'", () => {
		const rows = [row("ok", { dry_run: true }), row("ok", { dry_run: true }), row("ok", { dry_run: true }), row("ok", { dry_run: true })]
		const o = runOutcomeText("completed", true, 4, 4, rows)
		expect(o).toEqual({ icon: "carbon:play-outline", tone: "info", text: "Dry run finished — 4 of 4 blocks would run" })
		expect(o.text).not.toContain("succeeded")
	})

	it("says the skipped failure path and a refused block plainly", () => {
		const rows = [row("ok", { dry_run: true }), row("ok", { dry_run: true }), row("ok", { dry_run: true }), row("skipped", { dry_run: true, failure_path: true })]
		expect(runOutcomeText("completed", true, 3, 4, rows).text).toBe("Dry run finished — 3 of 4 blocks would run · 1 skipped (failure path)")
		const refused = [row("ok", { dry_run: true }), row("ok", { dry_run: true, would_refuse: "untrusted command input" })]
		expect(runOutcomeText("completed", true, 2, 2, refused).text).toBe("Dry run finished — 1 of 2 blocks would run · 1 would be refused")
		// a refusal is the dry run's most important finding: the warning tone, never the calm info one
		expect(runOutcomeText("completed", true, 2, 2, refused)).toMatchObject({ tone: "warning", icon: "carbon:warning-alt" })
	})

	it("one block is 'block', singular", () => {
		expect(runOutcomeText("completed", true, 1, 1, [row("ok", { dry_run: true })]).text).toBe("Dry run finished — 1 of 1 block would run")
	})

	it("a live run, and a dry run that did not finish, read as before", () => {
		expect(runOutcomeText("completed", false, 9, 9)).toEqual({ icon: "carbon:checkmark-filled", tone: "success", text: "Run completed — 9 of 9 succeeded" })
		expect(runOutcomeText("completed", false, 9, 9, [row("ok", null)]).text).toBe("Run completed — 9 of 9 succeeded")
		expect(runOutcomeText("failed", true, 0, 3)).toEqual({ icon: "carbon:warning-filled", tone: "error", text: "Dry run failed. The run stopped: CoPilot hit an internal error" })
		expect(runOutcomeText("running", true, 1, 3).text).toBe("Dry run running")
	})
})

describe("runDoneView: the end-of-run toast (DE-3)", () => {
	function run(status: PlaybookRunStatusResponse["status"], nodes: PlaybookNodeRun[], dry: boolean): PlaybookRunStatusResponse {
		return { success: true, run_id: "r1", status, dry_run: dry, mode: "live", simulated: false, node_count: nodes.length, ok_count: 0, nodes }
	}
	const n = (status: PlaybookNodeRun["status"], data: unknown): PlaybookNodeRun => ({ node_id: `n-${status}`, node_type: "agent_info", status, summary: "", data })

	it("a finished dry run is an info toast saying what would run", () => {
		const v = runDoneView(run("completed", [n("ok", { dry_run: true }), n("skipped", { dry_run: true, failure_path: true })], true))
		expect(v).toEqual({ type: "info", text: "Dry run finished — 1/2 would run · 1 skipped (failure path)" })
	})

	it("a live finished run is still a success", () => {
		expect(runDoneView(run("completed", [n("ok", null)], false))).toEqual({ type: "success", text: "Run completed — 1/1 with results" })
	})
})

// Every block status goes through statusView: no builder file but blockView reads the STATUS_VIEW table itself, so a
// dry run's "Would run" can never be bypassed by a surface that maps statuses on its own.
describe("source guard: STATUS_VIEW is read only through statusView (DE-3)", () => {
	const roots = [resolve(__dirname, ".."), resolve(__dirname, "../../../views/responseBuilder")]
	function sources(dir: string): string[] {
		const out: string[] = []
		for (const name of readdirSync(dir)) {
			const p = join(dir, name)
			if (statSync(p).isDirectory()) {
				if (name !== "__tests__") out.push(...sources(p))
			} else if (/\.(?:ts|vue)$/.test(name) && !/\.spec\.ts$/.test(name)) {
				out.push(p)
			}
		}
		return out
	}

	it("no builder source outside blockView.ts names STATUS_VIEW", () => {
		const files = roots.flatMap(sources)
		expect(files.length).toBeGreaterThan(20)
		// DE-9: RUN_STATUS_VIEW (the run vocabulary, built from STATUS_VIEW in blockView.ts) is not STATUS_VIEW itself
		const offenders = files.filter(f => !/[\\/]blockView\.ts$/.test(f) && /(?<![A-Z_])STATUS_VIEW\b/.test(readFileSync(f, "utf-8")))
		expect(offenders).toEqual([])
	})
})

// DE-3 review: a sub-playbook block's result is a rollup the client builds from its inner rows, with no data of its
// own, so its data can't say "dry run". In a dry run the rollup carries `dry_run_rollup`, and every surface reading a
// canvas block's own result (card chip and stripe, BlockConfig head, ResultViewer, Data pane) goes through
// resultStatusView, so the block reads "Would run" like its inner rows, never a green "OK".
describe("a dry run's sub-playbook rollup (DE-3)", () => {
	type Status = PlaybookNodeRun["status"]
	const inner = (id: string, status: Status, data: unknown) => ({
		run: { node_id: `sp/${id}`, node_type: "format", status, summary: "", data } as PlaybookNodeRun,
		blockId: "sp",
		path: [],
		synthetic: false,
		deferred: false
	})

	it("a dry run's rollup of would-run inner blocks reads 'Would run' (info), with no data of its own", () => {
		const r = rollupResult("sp", [inner("a", "ok", { dry_run: true }), inner("b", "ok", { dry_run: true })], { live: false, dryRun: true })
		expect(r.status).toBe("ok")
		expect(r.data).toBeNull()
		expect(r.dry_run_rollup).toEqual({ refused: 0, unchecked: 0 })
		expect(isDryRunResult(r)).toBe(true)
		expect(dryRunResultRefused(r)).toBe(false)
		expect(resultStatusView(r)).toEqual(DRY_RUN_OK_VIEW)
		// statusView alone (status + data) can't tell: this is why the surfaces read the whole result
		expect(statusView(r.status, r.data)).toEqual(SUCCESS_OK)
	})

	it("an inner block the real run would refuse makes the rollup 'Would be refused' (warning)", () => {
		const r = rollupResult("sp", [inner("a", "ok", { dry_run: true }), inner("b", "ok", { dry_run: true, would_refuse: "untrusted" })], { live: false, dryRun: true })
		expect(r.dry_run_rollup).toEqual({ refused: 1, unchecked: 0 })
		expect(dryRunResultRefused(r)).toBe(true)
		expect(resultStatusView(r)).toEqual(DRY_RUN_REFUSED_VIEW)
	})

	it("a live rollup carries no dry-run mark and reads 'OK' as before", () => {
		const r = rollupResult("sp", [inner("a", "ok", null), inner("b", "ok", null)], { live: false })
		expect(Object.hasOwn(r, "dry_run_rollup")).toBe(false)
		expect(isDryRunResult(r)).toBe(false)
		expect(resultStatusView(r)).toEqual(SUCCESS_OK)
		expect(rollupResult("sp", [inner("a", "ok", null)], { live: false, dryRun: false }).dry_run_rollup).toBeUndefined()
	})

	it("a dry-run rollup that is not ok keeps its own view", () => {
		const r = rollupResult("sp", [inner("a", "error", { dry_run: true })], { live: false, dryRun: true })
		expect(r.status).toBe("error")
		expect(isDryRunResult(r)).toBe(false)
		expect(resultStatusView(r)).toEqual(STATUS_VIEW.error)
	})

	it("resultStatusView matches statusView for a plain block's result, dry or live", () => {
		for (const res of [
			{ status: "ok" as Status, data: { dry_run: true } },
			{ status: "ok" as Status, data: { dry_run: true, would_refuse: "x" } },
			{ status: "ok" as Status, data: {} },
			{ status: "interrupted" as Status, data: { may_have_run: true } },
			{ status: "skipped" as Status, data: { dry_run: true, failure_path: true } }
		]) {
			expect(resultStatusView(res)).toEqual(statusView(res.status, res.data))
		}
	})
})

describe("a dry run that found a refusal is said in the warning tone (DE-3)", () => {
	function run(status: PlaybookRunStatusResponse["status"], nodes: PlaybookNodeRun[]): PlaybookRunStatusResponse {
		return { success: true, run_id: "r1", status, dry_run: true, mode: "live", simulated: false, node_count: nodes.length, ok_count: 0, nodes }
	}
	const n = (id: string, status: PlaybookNodeRun["status"], data: unknown): PlaybookNodeRun => ({ node_id: id, node_type: "agent_info", status, summary: "", data })

	it("a refusal on a failure path is counted and said, and turns the outcome to warning", () => {
		const rows = [row("ok", { dry_run: true }), row("skipped", { dry_run: true, failure_path: true, would_refuse: "untrusted" }), row("skipped", { dry_run: true, failure_path: true })]
		const t = dryRunTally(rows, 1)
		expect(t).toEqual({ wouldRun: 1, refused: 0, failurePathSkipped: 2, failurePathRefused: 1, otherSkipped: 0 })
		expect(dryRunHasRefusals(t)).toBe(true)
		expect(dryRunExtras(t)).toEqual(["2 skipped (failure path, 1 of them would be refused)"])
		expect(runOutcomeText("completed", true, 1, 3, rows)).toEqual({
			icon: "carbon:warning-alt",
			tone: "warning",
			text: "Dry run finished — 1 of 3 blocks would run · 2 skipped (failure path, 1 of them would be refused)"
		})
	})

	it("no refusal anywhere stays info", () => {
		const t = dryRunTally([row("ok", { dry_run: true }), row("skipped", { dry_run: true, failure_path: true })], 1)
		expect(dryRunHasRefusals(t)).toBe(false)
	})

	it("the end-of-run toast names the refusal and is a warning", () => {
		const v = runDoneView(run("completed", [n("a", "ok", { dry_run: true }), n("b", "ok", { dry_run: true, would_refuse: "untrusted command input" })]))
		expect(v).toEqual({ type: "warning", text: "Dry run finished — 1/2 would run · 1 would be refused" })
	})
})

// The new sentences are long: they must wrap, never be cut, and their tones use the shared ink tokens, which are
// derived from the theme's own colours (so both themes get a contrasting ink).
describe("the dry-run sentences: inks and nothing cut (DE-3)", () => {
	const read = (f: string) => readFileSync(resolve(__dirname, "..", f), "utf-8")
	function block(src: string, selector: string): string {
		const at = src.indexOf(`${selector} {`)
		expect(at).toBeGreaterThan(-1)
		let depth = 0
		for (let i = src.indexOf("{", at); i < src.length; i++) {
			if (src[i] === "{") depth++
			else if (src[i] === "}" && --depth === 0) return src.slice(at, i + 1)
		}
		return src.slice(at)
	}

	it("the End card's outcome and the run outcome's dry statuses use the info and warning inks, and wrap", () => {
		const tn = block(read("TerminalNode.vue"), ".tn-outcome")
		expect(tn).toContain("&.tone-info { color: var(--rb-ink-info); }")
		expect(tn).toContain("&.tone-warning { color: var(--rb-ink-warning); }")
		expect(tn).toContain("overflow-wrap: anywhere")
		const ro = block(read("RunOutcome.vue"), ".rb-end-status")
		expect(ro).toContain("&.st-dry { color: var(--rb-ink-info);")
		expect(ro).toContain("&.st-dry-refused { color: var(--rb-ink-warning);")
		for (const css of [tn, ro]) {
			expect(css).not.toMatch(/text-overflow|line-clamp|white-space:\s*nowrap/)
		}
	})

	it("the info ink is one token, derived from the theme's info and foreground colours", () => {
		const tokens = read("tokens.scss")
		expect(tokens.match(/--rb-ink-info:/g)).toHaveLength(1)
		expect(tokens).toContain("--rb-ink-info: color-mix(in srgb, var(--info-color) 55%, var(--fg-default-color));")
	})
})
