/**
 * The agreement gate's words (talon-analyst plan AP-2b, SPEC D104): when "Turn on auto" is offered and
 * how, what earning needs, and a decision's labels by kind.
 */
import type { TalonAutomationLevelGate } from "@/api/endpoints/talonAutomation"
import { describe, expect, it } from "vitest"
import { modeDetail } from "../automation"
import {
	agreementText,
	judgmentLabel,
	marksText,
	neededText,
	notJudgeableText,
	promotion,
	reasonText,
	verdictText
} from "../gate"

function gate(over: Partial<TalonAutomationLevelGate>): TalonAutomationLevelGate {
	return {
		level: 2,
		target_mode: "auto",
		effective_mode: "propose",
		state: "unearned",
		floor: 0.8,
		agreed: 0,
		decided: 0,
		lower_bound: 0,
		upper_bound: 1,
		earned: false,
		agreements_needed: 11,
		should_not_have_run_marks: 0,
		marks_to_demote: 2,
		override_by_username: null,
		override_at: null,
		demoted_at: null,
		demoted_code: null,
		demoted_reason: null,
		...over
	}
}

describe("the agreement gate's words", () => {
	it("offers auto on evidence when earned, without it otherwise, and nothing off auto's target or on auto", () => {
		expect(promotion(gate({ state: "earned", earned: true }))).toBe("earned")
		expect(promotion(gate({ state: "unearned" }))).toBe("override")
		// A demotion by marks can leave the level earned: promotion on evidence, as CoPilot allows.
		expect(promotion(gate({ state: "demoted", earned: true }))).toBe("earned")
		expect(promotion(gate({ state: "demoted" }))).toBe("override")
		expect(promotion(gate({ state: "not_auto", target_mode: "shadow", effective_mode: "shadow" }))).toBeNull()
		expect(promotion(gate({ state: "auto", effective_mode: "auto", earned: true }))).toBeNull()
		expect(promotion(gate({ state: "override", effective_mode: "auto" }))).toBeNull()
	})

	it("says what earning needs", () => {
		expect(neededText(gate({ agreements_needed: 1 }))).toBe(
			"1 more agreeing decision, with none against, would earn it."
		)
		expect(neededText(gate({ agreements_needed: null }))).toBe(
			"More than 1,000 further agreeing decisions would be needed to earn it."
		)
		expect(neededText(gate({ earned: true, agreements_needed: 0 }))).toBeNull()
		expect(agreementText(gate({}))).toBe("No decisions yet")
		expect(agreementText(gate({ agreed: 0, decided: 1 }))).toBe("0 of 1 decision agreed with Talon")
		expect(marksText(gate({ should_not_have_run_marks: 1 }))).toBe(
			"1 of 2 “should not have run” mark in the last 30 days"
		)
	})

	it("names a decision by the kind of row", () => {
		expect(judgmentLabel({ mode: "shadow" }, "agree")).toBe("Would run")
		expect(judgmentLabel({ mode: "shadow" }, "disagree")).toBe("Would not run")
		expect(judgmentLabel({ mode: "auto" }, "agree")).toBe("Appropriate")
		expect(judgmentLabel({ mode: "auto" }, "disagree")).toBe("Should not have run")
		expect(reasonText("TOO_INTRUSIVE")).toBe("Too intrusive")
		expect(reasonText("SOMETHING_NEW")).toBe("SOMETHING_NEW")
		expect(verdictText({ verdict: "unknown", code: null })).toBe("May have started")
		expect(notJudgeableText({ level: 2, mode: "auto", judgeable: true })).toBeNull()
	})

	it("says auto is earned at levels 2-4 only", () => {
		expect(modeDetail(2, "auto")).toMatch(/^Auto is earned at this level/)
		expect(modeDetail(1, "auto")).toMatch(/^Runs on the alert's own host/)
		expect(modeDetail(3, "shadow")).toMatch(/^Would-have-run/)
	})
})
