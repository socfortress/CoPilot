/**
 * SBD-6: the runs-blocked banner never says "Shuffle is refusing runs:" twice. The backend's own text (RUNS_BLOCKED,
 * domain/shuffle.py) already starts with it, so it is shown as given; any other reason is still prefixed, and a blank
 * one still reads the fallback.
 */
import { describe, expect, it } from "vitest"
import { shuffleRunsBlocked } from "../shuffle"

// backend domain/shuffle.py RUNS_BLOCKED, as the status answer carries it
const RUNS_BLOCKED = "Shuffle is refusing runs: the organization's app-run limit is reached"

describe("shuffleRunsBlocked (SBD-6)", () => {
	it("shows the server's text once, as given", () => {
		expect(shuffleRunsBlocked({ runs_blocked: true, runs_blocked_reason: RUNS_BLOCKED })).toBe(RUNS_BLOCKED)
		expect(shuffleRunsBlocked({ runs_blocked: true, runs_blocked_reason: `  ${RUNS_BLOCKED}  ` })).toBe(RUNS_BLOCKED)
		// whatever its case
		expect(shuffleRunsBlocked({ runs_blocked: true, runs_blocked_reason: "shuffle is refusing runs for now" })).toBe("shuffle is refusing runs for now")
		expect(shuffleRunsBlocked({ runs_blocked: true, runs_blocked_reason: RUNS_BLOCKED })?.match(/refusing runs/g)).toHaveLength(1)
	})

	it("still prefixes any other reason, and a blank reason reads the fallback", () => {
		expect(shuffleRunsBlocked({ runs_blocked: true, runs_blocked_reason: "the org's licence lapsed" })).toBe(
			"Shuffle is refusing runs: the org's licence lapsed"
		)
		expect(shuffleRunsBlocked({ runs_blocked: true, runs_blocked_reason: "" })).toBe("Shuffle is refusing runs for this customer")
		expect(shuffleRunsBlocked({ runs_blocked: true })).toBe("Shuffle is refusing runs for this customer")
		expect(shuffleRunsBlocked({ runs_blocked: false, runs_blocked_reason: RUNS_BLOCKED })).toBeNull()
	})
})
