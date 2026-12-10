/**
 * RB-5D / RB-6D: the texts the builder shows for a crashed run, a frozen run's refusals and a changed endpoint mode
 * are copies of the backend's (runs.py, executor.py). This reads those files and fails on any drift, or when a name
 * the copies mirror is gone.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import { FAILED_DECISION_TEXT, FINISHED_DECISION_TEXT } from "../approvalCard"
import { ENGINE_FAILED_SUMMARY, MODE_CHANGED_SKIP_SUMMARY } from "../blockView"
import { CANCELLED_PROMPT_TEXT, FAILED_PROMPT_TEXT, FINISHED_PROMPT_TEXT, INTERRUPTED_PROMPT_TEXT, PROMPT_CLOSE_HINT } from "../promptCard"

const SERVICES = join(__dirname, "../../../../../backend/app/playbooks/services")
const RUNS_PY = readFileSync(join(SERVICES, "runs.py"), "utf8").replace(/\r\n/g, "\n")
const EXECUTOR_PY = readFileSync(join(SERVICES, "executor.py"), "utf8").replace(/\r\n/g, "\n")

/** The value of a top-level `NAME = "text"` assignment, or null when there is none. */
function constant(source: string, name: string): string | null {
	const m = source.match(new RegExp(String.raw`^${name}\s*=\s*"([^"\n]*)"`, "m"))
	return m ? m[1] : null
}

describe("rb-5D / RB-6D the builder's copies follow the backend's texts", () => {
	it("eNGINE_FAILED_SUMMARY follows runs.py", () => {
		const v = constant(RUNS_PY, "ENGINE_FAILED_SUMMARY")
		expect(v, "ENGINE_FAILED_SUMMARY in runs.py").not.toBeNull()
		expect(ENGINE_FAILED_SUMMARY).toBe(v)
	})

	const executor: [string, string][] = [
		["MODE_CHANGED_SKIP_SUMMARY", MODE_CHANGED_SKIP_SUMMARY],
		["PROMPT_CLOSE_HINT", PROMPT_CLOSE_HINT],
		["_FAILED_DECISION", FAILED_DECISION_TEXT],
		["_FINISHED_DECISION", FINISHED_DECISION_TEXT],
		["_FAILED_PROMPT", FAILED_PROMPT_TEXT],
		["_FINISHED_PROMPT", FINISHED_PROMPT_TEXT],
		["_CANCELLED_PROMPT", CANCELLED_PROMPT_TEXT],
		["_INTERRUPTED_DECISION", INTERRUPTED_PROMPT_TEXT]
	]
	for (const [name, copy] of executor) {
		it(`${name} follows executor.py`, () => {
			const v = constant(EXECUTOR_PY, name)
			expect(v, `${name} in executor.py`).not.toBeNull()
			expect(copy).toBe(v)
		})
	}

	it("the prompt refusal path still answers a frozen run with these texts (_finished_refusal names them)", () => {
		const start = EXECUTOR_PY.indexOf("def _finished_refusal(")
		expect(start).toBeGreaterThan(0)
		const body = EXECUTOR_PY.substring(start, EXECUTOR_PY.indexOf("\n\n\n", start)) // rb-allow-slice: a test reading backend source
		for (const name of ["_CANCELLED_PROMPT", "_INTERRUPTED_DECISION", "_FAILED_PROMPT", "_FINISHED_PROMPT", "_FAILED_DECISION", "_FINISHED_DECISION"]) {
			expect(body, name).toContain(name)
		}
	})
})
