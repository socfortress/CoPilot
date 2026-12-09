/**
 * The agreement gate's words (talon-analyst plan AP-2b, SPEC D104): when "Turn on auto" is offered and
 * how, what earning needs, and a decision's labels by kind.
 */
import type { TalonAutomationLevelGate } from "@/api/endpoints/talonAutomation"
import { describe, expect, it } from "vitest"
import { MODE_TEXT, modeDetail } from "../automation"
import {
	agreementText,
	judgmentLabel,
	marksText,
	neededText,
	notJudgeableText,
	promotion,
	reasonText,
	verdictAgreementText,
	verdictLeftOutText,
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

	it("says propose is a card, and counts toward the gate at levels 2-4 only", () => {
		expect(modeDetail(1, "propose")).toBe(MODE_TEXT.propose.detail)
		expect(MODE_TEXT.propose.detail).toMatch(/^Each action becomes a card/)
		for (const level of [2, 3, 4] as const) {
			expect(modeDetail(level, "propose")).toBe(
				`${MODE_TEXT.propose.detail} Either way, people's decisions on it count toward this level's agreement gate.`
			)
		}
	})
})

describe("the verdict context's words (D104 b)", () => {
	const none = { agreed: 0, compared: 0, neutral: 0, unrated: 0 }

	it("gives the agreement out of the alerts compared, Medium not among them", () => {
		expect(verdictAgreementText({ ...none, agreed: 16, compared: 19, neutral: 5 })).toBe(
			"16 of 19 decided alerts agreed with Talon's severity (84%)"
		)
		expect(verdictAgreementText({ ...none, agreed: 0, compared: 1, neutral: 3 })).toBe(
			"0 of 1 decided alert agreed with Talon's severity (0%)"
		)
	})

	it("tells nothing decided from decided alerts that count neither way", () => {
		expect(verdictAgreementText(none)).toBe("No alert with a report has a true or false positive verdict yet.")
		expect(verdictAgreementText({ ...none, neutral: 2 })).toBe("No decided alert counts either way yet.")
		expect(verdictAgreementText({ ...none, unrated: 1 })).toBe("No decided alert counts either way yet.")
	})

	it("names Medium and unrated only when there are some, testing and undecided always", () => {
		const left = { testing_left_out: 0, undecided: 0, neutral: 0, unrated: 0 }
		expect(verdictLeftOutText(left)).toBe(
			"Not counted: 0 reports that suspected testing, 0 alerts without a verdict yet."
		)
		expect(verdictLeftOutText({ ...left, testing_left_out: 1, undecided: 1, neutral: 1, unrated: 1 })).toBe(
			"Not counted: 1 report that suspected testing, 1 alert without a verdict yet, 1 decided alert rated Medium, 1 report without a severity."
		)
		expect(verdictLeftOutText({ ...left, neutral: 5 })).toBe(
			"Not counted: 0 reports that suspected testing, 0 alerts without a verdict yet, 5 decided alerts rated Medium."
		)
	})
})
