import type {
	TalonAutomationGateState,
	TalonAutomationJudgment,
	TalonAutomationJudgmentReason,
	TalonAutomationLevelGate,
	TalonAutomationStart,
	TalonAutomationVerdicts
} from "@/api/endpoints/talonAutomation"
import { NEUTRAL_REASONS, QUALITY_REASONS } from "@/api/endpoints/talonAutomation"

/**
 * Words for the agreement gate (talon-analyst plan AP-2b, SPEC D104): a level 2–4's state, its
 * numbers, and people's decisions on automated starts and dry runs. Pure, so the views and their
 * tests read the same text.
 */

type TagType = "default" | "success" | "warning" | "error" | "info"

/** Each state's tag and the sentence under it. */
export const GATE_STATE_TEXT: Record<TalonAutomationGateState, { label: string; type: TagType; detail: string }> = {
	not_auto: {
		label: "Auto not chosen",
		type: "default",
		detail: "The gate applies once auto is chosen for this level. Decisions count already."
	},
	unearned: {
		label: "Not earned yet",
		type: "warning",
		detail: "Auto is chosen, and CoPilot runs it as propose until people's decisions earn it or an admin turns auto on without evidence."
	},
	earned: {
		label: "Earned",
		type: "success",
		detail: "People's decisions meet the floor: an admin can turn auto on. Until then CoPilot runs it as propose."
	},
	auto: {
		label: "On auto (earned)",
		type: "success",
		detail: "Turned on because people's decisions earned it. CoPilot moves it back to propose by itself if the evidence stops holding."
	},
	override: {
		label: "On auto without evidence",
		type: "warning",
		detail: "An admin turned auto on before the level was earned. CoPilot moves it back to propose by itself if the evidence turns against it."
	},
	demoted: {
		label: "Demoted to propose",
		type: "error",
		detail: "CoPilot moved this level back to propose. Only an admin turns auto on again."
	}
}

export const DEMOTION_CODE_TEXT: Record<string, string> = {
	AGREEMENT_FELL: "agreement fell under the floor",
	SHOULD_NOT_HAVE_RUN: "marked “should not have run”",
	MODEL_CHANGED: "the investigation model changed"
}

/** A bound or a floor as a number to two places ("0.82"). */
export function formatBound(value: number): string {
	return Number.isFinite(value) ? value.toFixed(2) : "–"
}

/** "12 of 13 decisions agreed with Talon". */
export function agreementText(gate: Pick<TalonAutomationLevelGate, "agreed" | "decided">): string {
	if (gate.decided === 0) return "No decisions yet"
	const noun = gate.decided === 1 ? "decision" : "decisions"
	return `${gate.agreed} of ${gate.decided} ${noun} agreed with Talon`
}

/** What earning still needs, or null once earned. */
export function neededText(gate: Pick<TalonAutomationLevelGate, "earned" | "agreements_needed">): string | null {
	if (gate.earned) return null
	if (gate.agreements_needed === null) return "More than 1,000 further agreeing decisions would be needed to earn it."
	const noun = gate.agreements_needed === 1 ? "decision" : "decisions"
	return `${gate.agreements_needed} more agreeing ${noun}, with none against, would earn it.`
}

/** "1 of 2 "should not have run" marks in the last 30 days". */
export function marksText(gate: Pick<TalonAutomationLevelGate, "should_not_have_run_marks" | "marks_to_demote">) {
	const marks = gate.should_not_have_run_marks
	return `${marks} of ${gate.marks_to_demote} “should not have run” ${marks === 1 ? "mark" : "marks"} in the last 30 days`
}

/**
 * Whether an admin may turn auto on for the level now, and how: on evidence (`earned`), or with the
 * acknowledgement (`override`). Only a level whose choice is auto and that isn't on auto.
 */
export function promotion(gate: TalonAutomationLevelGate): "earned" | "override" | null {
	if (gate.target_mode !== "auto" || gate.effective_mode === "auto") return null
	if (gate.state === "not_auto" || gate.state === "auto" || gate.state === "override") return null
	return gate.earned ? "earned" : "override"
}

// ── decisions on starts and dry runs ─────────────────────────────────────────

export function isDryRun(start: Pick<TalonAutomationStart, "mode">): boolean {
	return start.mode === "shadow"
}

/** A dry run is judged "would run" or "would not run"; an automated start "appropriate" or "should not have run". */
export function judgmentLabel(start: Pick<TalonAutomationStart, "mode">, judgment: TalonAutomationJudgment): string {
	if (isDryRun(start)) return judgment === "agree" ? "Would run" : "Would not run"
	return judgment === "agree" ? "Appropriate" : "Should not have run"
}

export const REASON_TEXT: Record<TalonAutomationJudgmentReason, string> = {
	NOT_NEEDED: "Not needed",
	WRONG_TARGET: "Wrong target",
	TOO_INTRUSIVE: "Too intrusive",
	UNSAFE: "Unsafe",
	OTHER: "Other",
	DUPLICATE: "Duplicate",
	HOST_UNAVAILABLE: "Host unavailable",
	ALREADY_COLLECTED: "Already collected"
}

export function reasonText(reason: string | null): string | null {
	if (!reason) return null
	return REASON_TEXT[reason as TalonAutomationJudgmentReason] ?? reason
}

export function isNeutralReason(reason: string | null): boolean {
	return !!reason && (NEUTRAL_REASONS as readonly string[]).includes(reason)
}

/** The reason picker's groups: the reasons that count against Talon, then those that count neither way. */
export const REASON_OPTIONS = [
	{
		type: "group" as const,
		label: "Counts against Talon",
		key: "quality",
		children: QUALITY_REASONS.map(value => ({ label: REASON_TEXT[value], value }))
	},
	{
		type: "group" as const,
		label: "Counts neither way",
		key: "neutral",
		children: NEUTRAL_REASONS.map(value => ({ label: REASON_TEXT[value], value }))
	}
]

export function kindText(start: Pick<TalonAutomationStart, "mode">): string {
	return isDryRun(start) ? "Dry run" : "Automated start"
}

const VERDICT_TEXT: Record<string, string> = {
	would_start: "Would start",
	refused: "Refused",
	reserved: "Reserved",
	started: "Started",
	failed: "Failed",
	unknown: "May have started"
}

export function verdictText(start: Pick<TalonAutomationStart, "verdict" | "code">): string {
	const text = VERDICT_TEXT[start.verdict] ?? start.verdict
	return start.verdict === "refused" && start.code ? `${text} (${start.code})` : text
}

/** Why a row takes no decision, for the rows that don't. */
export function notJudgeableText(start: Pick<TalonAutomationStart, "level" | "mode" | "judgeable">): string | null {
	if (start.judgeable) return null
	if (start.level === null) return "Not in CoPilot's catalogue: nothing to decide"
	if (!isDryRun(start)) return "It didn't start: nothing to decide"
	return "Nothing to decide"
}

// ── the verdict context (D104 b) ─────────────────────────────────────────────

/** "16 of 19 decided alerts agreed with Talon's severity (84%)": the ones rated Medium count neither way. */
export function verdictAgreementText(
	v: Pick<TalonAutomationVerdicts, "agreed" | "compared" | "neutral" | "unrated">
): string {
	if (v.compared === 0) {
		// Decided alerts rated Medium, or whose report has no severity, are decided but never compared.
		return v.neutral || v.unrated
			? "No decided alert counts either way yet."
			: "No alert with a report has a true or false positive verdict yet."
	}
	const noun = v.compared === 1 ? "decided alert" : "decided alerts"
	const percent = Math.round((100 * v.agreed) / v.compared)
	return `${v.agreed} of ${v.compared} ${noun} agreed with Talon's severity (${percent}%)`
}

function plural(count: number, one: string, many: string): string {
	return `${count} ${count === 1 ? one : many}`
}

/**
 * What wasn't counted, so the total adds up: testing and undecided always named (even at 0); decided
 * alerts rated Medium (they count neither way) and reports without a severity only when there are some.
 */
export function verdictLeftOutText(
	v: Pick<TalonAutomationVerdicts, "testing_left_out" | "undecided" | "neutral" | "unrated">
): string {
	const parts = [
		plural(v.testing_left_out, "report that suspected testing", "reports that suspected testing"),
		plural(v.undecided, "alert without a verdict yet", "alerts without a verdict yet")
	]
	if (v.neutral) parts.push(plural(v.neutral, "decided alert rated Medium", "decided alerts rated Medium"))
	if (v.unrated) parts.push(plural(v.unrated, "report without a severity", "reports without a severity"))
	return `Not counted: ${parts.join(", ")}.`
}
