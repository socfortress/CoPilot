import type { FlaskBaseResponse } from "@/types/flask"
import { HttpClient } from "../http-client"

/**
 * Talon v2 automation policy (talon-analyst D85, plan AUTOMATION-POLICY.md AP-2): what an automatic
 * investigation may run on the alert's own host, per customer, and the global switch. Every shape
 * the UI reads or sends lives in this module, matching CoPilot's
 * `connectors/talon/schema/talon_automation.py`.
 *
 * - `GET`/`PUT /talon/v2/automation/{customer_code}`: the customer's policy. No row means every
 *   level is `off` (`exists: false`, `version: 0`). The `PUT` is a full replacement: the four modes
 *   every time, and `level_2_artifacts`, `file_allow_globs` and `caps` null when unset (`file_mode`
 *   left out keeps the stored one). A `PUT` that raises level 3 or 4 must carry
 *   `acknowledge_risk: true` (400 otherwise); `expected_version` is the version read (409 if another
 *   admin changed it); raising any level, or the file mode, for a customer the Talon service user
 *   isn't assigned is a 409.
 * - `GET`/`PUT /talon/v2/settings/automation`: the global `automation_enabled` kill switch.
 *
 * Both are admin only (token scope and database role), refuse the Talon service account, and answer
 * whatever the "Talon v2" setting says (the policy is set before the start route is turned on).
 * A refusal's text is read by `talonFailure` (`detail` or `message`).
 *
 * The agreement gate for levels 2–4 (plan AP-2b, SPEC D104): `auto` there is earned from the
 * customer's people's decisions on the level's actions, or turned on by an admin who acknowledges
 * there is no evidence yet; CoPilot demotes it to `propose` by itself.
 * - The policy's `level_N_mode` at levels 2–4 is the admin's choice; `level_gates[].effective_mode`
 *   is what CoPilot enforces, with the state and the numbers.
 * - `POST /talon/v2/automation/{customer_code}/promote`: turn auto on for a level whose choice is
 *   auto (admin only, like the policy).
 * - `GET /talon/v2/automation/{customer_code}/starts`: the automated starts and dry runs to judge
 *   (admin, analyst or responder; behind "Talon v2"). `PUT /talon/v2/automation/starts/{id}/judgment`:
 *   a decision (an admin, or a responder assigned to the customer; behind "Talon v2").
 * - `GET /talon/v2/automation/{customer_code}/verdicts`: the verdict context beside the score (D104 b;
 *   admin only, behind "Talon v2"), counted by talon-analyst. Context only.
 */

/** A level's mode. `shadow` records what would have run and runs nothing; only `auto` executes. */
export type TalonAutomationMode = "off" | "shadow" | "propose" | "auto"

export const AUTOMATION_MODES: readonly TalonAutomationMode[] = ["off", "shadow", "propose", "auto"]

/** The order the policy compares modes in (CoPilot's `RANK`): `off` < `shadow` < `propose` < `auto`. */
export const MODE_RANK: Record<TalonAutomationMode, number> = { off: 0, shadow: 1, propose: 2, auto: 3 }

export type TalonAutomationLevel = 1 | 2 | 3 | 4

export const AUTOMATION_LEVELS: readonly TalonAutomationLevel[] = [1, 2, 3, 4]

/** Levels whose raise needs the admin's acknowledgement of the honest risk (Q7). */
export const RISK_LEVELS: readonly TalonAutomationLevel[] = [3, 4]

export type TalonAutomationModes = Record<`level_${TalonAutomationLevel}_mode`, TalonAutomationMode>

/** CoPilot's 409 when another admin saved since the policy was read (`VERSION_CHANGED`). */
export const VERSION_CHANGED_TEXT =
	"The automation policy changed since it was read; read it again and review the change"

/** Whether a refusal is the stale-version 409 (the other 409 is an unassigned customer). */
export function isVersionConflict(failure: { status: number | null; detail: string }): boolean {
	return failure.status === 409 && failure.detail === VERSION_CHANGED_TEXT
}

/** The systems CoPilot collects single files from (talon-analyst AP-6f, SPEC D107), each with its own globs. */
export type TalonAutomationFileOs = "windows" | "linux"

export const FILE_OSES: readonly TalonAutomationFileOs[] = ["windows", "linux"]

/** File globs per OS; an OS left out has none. */
export type TalonAutomationFileGlobs = Partial<Record<TalonAutomationFileOs, string[]>>

/** The levels under the agreement gate (talon-analyst AP-2b, D104): `auto` there is earned. */
export type TalonAutomationGatedLevel = 2 | 3 | 4

export const GATED_LEVELS: readonly TalonAutomationGatedLevel[] = [2, 3, 4]

export function isGatedLevel(level: number): level is TalonAutomationGatedLevel {
	return (GATED_LEVELS as readonly number[]).includes(level)
}

/**
 * A gated level's state (CoPilot's `GateState`): `not_auto` (the admin's choice isn't auto),
 * `unearned` (auto chosen, running as propose, not enough agreement yet), `earned` (auto chosen,
 * running as propose, agreement enough: an admin may turn auto on), `auto` (on auto, earned),
 * `override` (on auto, turned on without evidence), `demoted` (CoPilot lowered it to propose).
 */
export type TalonAutomationGateState = "not_auto" | "unearned" | "earned" | "auto" | "override" | "demoted"

/** Why CoPilot demoted a level (`demoted_code`). */
export type TalonAutomationDemotionCode = "AGREEMENT_FELL" | "SHOULD_NOT_HAVE_RUN" | "MODEL_CHANGED"

/** One gated level as the policy answers it (`TalonAutomationLevelGate`). */
export interface TalonAutomationLevelGate {
	level: number
	/** The admin's choice: the policy's `level_N_mode`. */
	target_mode: TalonAutomationMode
	/** What CoPilot enforces, and talon-analyst reads. */
	effective_mode: TalonAutomationMode
	state: TalonAutomationGateState
	/** The lower bound the agreement must reach: 0.8, 0.85 or 0.9. */
	floor: number
	/** Decisions that agreed with Talon, in the last 90 days, on the current investigation model. */
	agreed: number
	/** Decisions that count (some reasons count neither way). */
	decided: number
	/** The agreement's one-sided 95% Wilson lower bound (0 with no decisions), 4 decimals. */
	lower_bound: number
	/** Its upper bound (1 with no decisions), 4 decimals. */
	upper_bound: number
	earned: boolean
	/** Further agreeing decisions, with none against, that would earn it: 0 when earned, null past 1000. */
	agreements_needed: number | null
	/** "Should not have run" marks on the level's automated starts in the last 30 days. */
	should_not_have_run_marks: number
	/** How many marks demote the level from auto (1 at level 4, 2 at levels 2–3). */
	marks_to_demote: number
	override_by_username: string | null
	/** Naive UTC, like every CoPilot datetime here (`parseUtc`). */
	override_at: string | null
	demoted_at: string | null
	demoted_code: TalonAutomationDemotionCode | string | null
	demoted_reason: string | null
}

/** `GET`/`PUT /talon/v2/automation/{customer_code}`'s answer (`TalonAutomationPolicyResponse`). */
export interface TalonAutomationPolicy extends FlaskBaseResponse, TalonAutomationModes {
	customer_code: string
	/** False while the customer has no row (every level `off`). */
	exists: boolean
	/** The global switch, as now. */
	automation_enabled: boolean
	/**
	 * Levels 2–4 under the agreement gate (AP-2b). Since then the policy's `level_N_mode` at those
	 * levels is the admin's choice, and each entry's `effective_mode` what CoPilot enforces. Absent
	 * from a CoPilot before AP-2b.
	 */
	level_gates?: TalonAutomationLevelGate[]
	/** The investigation model the evidence counts on (the last one Talon named); null before any. */
	automation_model?: string | null
	automation_model_since?: string | null
	/** The text an admin acknowledges to turn auto on for a level 2–4 that isn't earned. */
	no_evidence_acknowledgement_text?: string
	/**
	 * The customer's level-2 artifacts (talon-analyst AP-6a, SPEC D105): what an investigation may collect
	 * at level 2, by name only. Edited on the AI Automation section; CoPilot adds a name only if it is
	 * approved for the deployment, and keeps names already stored.
	 */
	level_2_artifacts: string[] | null
	/** The level-2 artifacts approved for this CoPilot (all customers); null: none. Absent before AP-6a. */
	level_2_approved_artifacts?: string[] | null
	/** The admin's mode for level 2's single files (AP-6f). Absent from a CoPilot before it, whose `PUT` refuses it. */
	file_mode?: TalonAutomationMode
	/** What a file start or dry run runs in: the stricter of `file_mode` and level 2's effective mode. */
	file_effective_mode?: TalonAutomationMode
	/** The paths a file may be collected from: absolute globs (`*` within a folder, `**` any folders, `?` one character). */
	file_allow_globs: TalonAutomationFileGlobs | null
	/** Stored globs CoPilot's glob syntax refuses (saved before it was checked): never matched, and may stay. */
	file_invalid_globs?: TalonAutomationFileGlobs
	/** Whether single-file collection is approved for this CoPilot (all customers; set through the API only). */
	file_collection_approved?: boolean
	/** The overrides as stored, by cap name. */
	caps: Record<string, number> | null
	/** Every cap with the overrides applied. */
	effective_caps: Record<string, number>
	cap_defaults: Record<string, number>
	/** The caps CoPilot enforces on starts today; the others are stored for the levels that use them. */
	enforced_caps: string[]
	/** The levels CoPilot can start in `auto` today; the others' starts are refused, but are settable. */
	startable_levels: number[]
	/** False: the Talon service user isn't assigned this customer, so no level can be raised. */
	service_user_assigned: boolean
	/** The honest-risk text the admin acknowledges to raise level 3 or 4. */
	risk_acknowledgement_text: string
	risk_acknowledged_by_user_id: number | null
	risk_acknowledged_by_username: string | null
	risk_acknowledged_at: string | null
	shadow_reviewed: Record<string, Record<string, unknown>> | null
	/** 0 when there is no row. */
	version: number
	updated_by_user_id: number | null
	updated_by_username: string | null
	updated_at: string | null
}

/** `PUT /talon/v2/automation/{customer_code}`'s body (`TalonAutomationPolicyUpdate`, strict). */
export interface TalonAutomationPolicyUpdate extends TalonAutomationModes {
	level_2_artifacts: string[] | null
	/** Left out, the stored mode stays. */
	file_mode?: TalonAutomationMode
	file_allow_globs: TalonAutomationFileGlobs | null
	/** Cap overrides by name, each between 0 and its default; null: none. */
	caps: Record<string, number> | null
	acknowledge_risk: boolean
	expected_version: number
}

/**
 * The parts of `GET /talon/v2/settings/collections`' answer (`TalonCollectionSettingsResponse`, admin
 * only, whatever "Talon v2" says) level 2's card shows: the deployment's approvals (artifacts, and
 * single files) and the pin state of each.
 */
export interface TalonCollectionSettings extends FlaskBaseResponse {
	/** The artifacts approved for level 2 on this CoPilot; null: none. */
	level_2_artifacts?: string[] | null
	/** Every level-2 artifact CoPilot knows, with the values it is always sent with. */
	level_2_catalogue?: Record<string, Record<string, string>>
	/** Per approved artifact: Velociraptor's definition is still the approved one (null: couldn't be read). */
	level_2_definitions_match?: Record<string, boolean | null>
	/** Whether `Generic.Collectors.File` is approved for level 2's single files. Absent before AP-6f. */
	file_collection_approved?: boolean
	/** Whether its Velociraptor definition is still the approved one (null: not approved, or couldn't be read). */
	file_definition_matches?: boolean | null
}

/** `GET`/`PUT /talon/v2/settings/automation`'s answer (`TalonAutomationSwitchResponse`). */
export interface TalonAutomationSettings extends FlaskBaseResponse {
	connector_name: string
	automation_enabled: boolean
	updated_by_user_id: number | null
	updated_at: string | null
}

/** `POST /talon/v2/automation/{customer_code}/promote`'s body (`TalonAutomationPromote`, strict). */
export interface TalonAutomationPromote {
	level: TalonAutomationGatedLevel
	/** True to turn auto on although the level isn't earned: recorded with the admin as an override. */
	acknowledge_no_evidence: boolean
	/** The version read (another version is a 409, `VERSION_CHANGED_TEXT`). */
	expected_version: number
}

export type TalonAutomationJudgment = "agree" | "disagree"

/** Why a person disagreed: CoPilot's closed list (`JudgmentReason`). */
export type TalonAutomationJudgmentReason =
	| "NOT_NEEDED"
	| "WRONG_TARGET"
	| "TOO_INTRUSIVE"
	| "UNSAFE"
	| "OTHER"
	| "DUPLICATE"
	| "HOST_UNAVAILABLE"
	| "ALREADY_COLLECTED"

/** Reasons that say Talon chose wrongly: they count against it (and on an automated start, mark it). */
export const QUALITY_REASONS: readonly TalonAutomationJudgmentReason[] = [
	"NOT_NEEDED",
	"WRONG_TARGET",
	"TOO_INTRUSIVE",
	"UNSAFE",
	"OTHER"
]

/** Reasons that say nothing about Talon's choice: the decision counts neither way. */
export const NEUTRAL_REASONS: readonly TalonAutomationJudgmentReason[] = [
	"DUPLICATE",
	"HOST_UNAVAILABLE",
	"ALREADY_COLLECTED"
]

/** `PUT /talon/v2/automation/starts/{start_id}/judgment`'s body: null clears; a disagree needs a reason. */
export interface TalonAutomationJudgmentUpdate {
	judgment: TalonAutomationJudgment | null
	reason: TalonAutomationJudgmentReason | null
}

/**
 * Where a started file collection is (CoPilot's `FILE_STATES`): Velociraptor is collecting it
 * (`pending`) or CoPilot is fetching it (`finishing`), then `collected`, `not_found`, `too_large`,
 * `mismatch` (what Velociraptor found wasn't the file asked for: nothing kept) or `failed`, and
 * `deleted` after 30 days.
 */
export type TalonAutomationFileState =
	"pending" | "finishing" | "collected" | "not_found" | "too_large" | "mismatch" | "failed" | "deleted"

/** One automated start (`mode` `auto`) or dry run (`mode` `shadow`), as CoPilot recorded it. */
export interface TalonAutomationStart {
	id: number
	/** Naive UTC (`parseUtc`). */
	created_at: string
	alert_id: number
	/** As talon-analyst's request named it: untrusted text. */
	hostname: string
	velociraptor_id: string
	/** CoPilot's classification; null when the artifact isn't in its catalogue. */
	level: number | null
	mode: "auto" | "shadow" | string
	artifact: string | null
	/** `[name, value]` pairs as sent: untrusted text. */
	parameters: [string, string][] | null
	/**
	 * A single file's path (AP-6f; absent before it): in CoPilot's canonical form or, if its path rules
	 * refused it, as asked for with every character outside printable ASCII written `<U+202E>`.
	 * Untrusted text either way.
	 */
	file_path?: string | null
	/** The collected file's own size, never its zip's. */
	file_bytes?: number | null
	file_sha256?: string | null
	/** Null on a dry run, and on a start that never started. */
	file_state?: TalonAutomationFileState | string | null
	/** A dry run: `would_start` or `refused`; a start: `reserved`, `started`, `failed` or `unknown`. */
	verdict: string
	/** The refusal's code, when refused. */
	code: string | null
	job_id: string | null
	trigger_source: string | null
	/** The investigation model the run named, if any. */
	model: string | null
	/** A dry run of a classified level, or a start that started (or may have). */
	judgeable: boolean
	judgment: TalonAutomationJudgment | null
	judgment_reason: TalonAutomationJudgmentReason | string | null
	judged_by_username: string | null
	judged_at: string | null
}

export interface TalonAutomationStartsQuery {
	alert_id?: number | null
	level?: number | null
	mode?: "auto" | "shadow" | null
	judged?: boolean | null
	/** 1–200; CoPilot's default 50. */
	limit?: number
	before_id?: number | null
}

/** `GET /talon/v2/automation/{customer_code}/starts`'s answer (`TalonAutomationStartsResponse`). */
export interface TalonAutomationStarts extends FlaskBaseResponse {
	customer_code: string
	/** Newest first. */
	starts: TalonAutomationStart[]
	/** Whether the caller may judge them: an admin, or a responder assigned to the customer. */
	can_judge: boolean
	/** The next page's `before_id`; null on the last page. */
	next_before_id: number | null
}

/** CoPilot's severities, highest first: the verdict context's columns. */
export const VERDICT_SEVERITIES = ["Critical", "High", "Medium", "Low", "Informational"] as const

export type TalonVerdictSeverity = (typeof VERDICT_SEVERITIES)[number]

/**
 * `GET /talon/v2/automation/{customer_code}/verdicts`' answer (`TalonAutomationVerdicts`): the verdict
 * context beside the gate's score (D104 b), counted by talon-analyst (its FR-API-47) and checked by
 * CoPilot. Context only: it never earns or demotes a level.
 */
export interface TalonAutomationVerdicts extends FlaskBaseResponse {
	customer_code: string
	/** The window: the customer's reports created in the last this many days (the score's 90). */
	days: number
	since: string | null
	/** The newest report per alert in the window, testing included. */
	reports: number
	/** Reports that suspected testing: never counted (D28). */
	testing_left_out: number
	/** Alerts without a true or false positive verdict yet. */
	undecided: number
	/** Decided alerts whose report has no known severity. */
	unrated: number
	true_positive: Record<TalonVerdictSeverity, number>
	false_positive: Record<TalonVerdictSeverity, number>
	/** How much of CoPilot's verdict column talon-analyst could read (`missing`, `denied`: none). */
	verdicts: "read" | "verdict_only" | "missing" | "denied"
	/** More reports than talon-analyst counts in one answer: the newest were counted. */
	capped: boolean
	/** CoPilot's rule: a true positive rated High or Critical, a false positive rated Low or Informational. */
	agreed: number
	/** Every true and false positive with a known severity but Medium. */
	compared: number
	/** True and false positives rated Medium: they count neither way (in neither `agreed` nor `compared`). */
	neutral: number
}

/** `PUT …/judgment`'s answer: the row as it is now and its level's gate after it (levels 2–4). */
export interface TalonAutomationJudgmentResult extends FlaskBaseResponse {
	start: TalonAutomationStart
	level_gate: TalonAutomationLevelGate | null
}

export function modesOf(policy: TalonAutomationModes): TalonAutomationModes {
	return {
		level_1_mode: policy.level_1_mode,
		level_2_mode: policy.level_2_mode,
		level_3_mode: policy.level_3_mode,
		level_4_mode: policy.level_4_mode
	}
}

export function modeKey(level: TalonAutomationLevel): `level_${TalonAutomationLevel}_mode` {
	return `level_${level}_mode`
}

/** The levels this change raises (to a higher mode than they had), as CoPilot computes them. */
export function raisedLevels(before: TalonAutomationModes, after: TalonAutomationModes): TalonAutomationLevel[] {
	return AUTOMATION_LEVELS.filter(level => MODE_RANK[after[modeKey(level)]] > MODE_RANK[before[modeKey(level)]])
}

/** The levels 3–4 this change raises: each needs the acknowledgement. */
export function riskRaises(before: TalonAutomationModes, after: TalonAutomationModes): TalonAutomationLevel[] {
	return raisedLevels(before, after).filter(level => RISK_LEVELS.includes(level))
}

/** Each value once, sorted: how CoPilot stores a level-2 list and an OS's file globs. */
export function uniqueSorted(values: readonly string[]): string[] {
	return [...new Set(values)].sort()
}

/** Whether two such lists hold the same values, whatever their order (a null list is empty). */
export function sameValues(a: readonly string[] | null, b: readonly string[] | null): boolean {
	const left = uniqueSorted(a ?? [])
	const right = uniqueSorted(b ?? [])
	return left.length === right.length && left.every((value, index) => value === right[index])
}

/** Whether both allow the same globs on every OS (a missing, null or empty list is none). */
export function sameGlobs(a: TalonAutomationFileGlobs | null, b: TalonAutomationFileGlobs | null): boolean {
	return FILE_OSES.every(os => sameValues(a?.[os] ?? null, b?.[os] ?? null))
}

/** Level 2's single files as edited. */
export interface TalonAutomationFilesEdit {
	mode: TalonAutomationMode
	globs: TalonAutomationFileGlobs
}

/** The globs as the `PUT` takes them: as read when unchanged; else the systems that have any, null for none. */
function globsUpdate(
	stored: TalonAutomationFileGlobs | null,
	edited: TalonAutomationFileGlobs | undefined
): TalonAutomationFileGlobs | null {
	if (!edited || sameGlobs(edited, stored)) return stored ? { ...stored } : null
	const globs: TalonAutomationFileGlobs = {}
	for (const os of FILE_OSES) {
		const list = uniqueSorted(edited[os] ?? [])
		if (list.length) globs[os] = list
	}
	return Object.keys(globs).length ? globs : null
}

/**
 * The full-replacement body: the edited modes and cap overrides (an empty override is the default,
 * and no override at all is null), level 2's artifacts and single files as edited (left out, as
 * read: an unchanged empty list stays null), and the version read. The file mode goes only to a
 * CoPilot that answered one: an older one refuses the field.
 */
export function buildPolicyUpdate(
	policy: TalonAutomationPolicy,
	modes: TalonAutomationModes,
	capOverrides: Record<string, number | null | undefined>,
	acknowledgeRisk: boolean,
	level2Artifacts?: readonly string[],
	files?: TalonAutomationFilesEdit | null
): TalonAutomationPolicyUpdate {
	const caps: Record<string, number> = {}
	for (const [name, value] of Object.entries(capOverrides)) {
		if (name in policy.cap_defaults && typeof value === "number") caps[name] = value
	}
	return {
		...modesOf(modes),
		level_2_artifacts:
			level2Artifacts === undefined || sameValues(level2Artifacts, policy.level_2_artifacts)
				? policy.level_2_artifacts
					? [...policy.level_2_artifacts]
					: null
				: uniqueSorted(level2Artifacts),
		...(files && policy.file_mode !== undefined ? { file_mode: files.mode } : {}),
		file_allow_globs: globsUpdate(policy.file_allow_globs, files?.globs),
		caps: Object.keys(caps).length ? caps : null,
		acknowledge_risk: acknowledgeRisk,
		expected_version: policy.version
	}
}

export default {
	getPolicy(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<TalonAutomationPolicy>(`/talon/v2/automation/${encodeURIComponent(customerCode)}`, {
			signal
		})
	},
	putPolicy(customerCode: string, body: TalonAutomationPolicyUpdate) {
		return HttpClient.put<TalonAutomationPolicy>(`/talon/v2/automation/${encodeURIComponent(customerCode)}`, body)
	},
	getSettings(signal?: AbortSignal) {
		return HttpClient.get<TalonAutomationSettings>(`/talon/v2/settings/automation`, { signal })
	},
	/** The Talon collection setting (admin only): level 2's approvals and their pin state. */
	getCollectionSettings(signal?: AbortSignal) {
		return HttpClient.get<TalonCollectionSettings>(`/talon/v2/settings/collections`, { signal })
	},
	putSettings(automationEnabled: boolean) {
		return HttpClient.put<TalonAutomationSettings>(`/talon/v2/settings/automation`, {
			automation_enabled: automationEnabled
		})
	},
	/** Turn auto on for a level 2–4 whose choice is auto: on evidence, or with the acknowledgement. */
	promote(customerCode: string, body: TalonAutomationPromote) {
		return HttpClient.post<TalonAutomationPolicy>(
			`/talon/v2/automation/${encodeURIComponent(customerCode)}/promote`,
			body
		)
	},
	/** The customer's automated starts and dry runs, newest first (only the filters given are sent). */
	listStarts(customerCode: string, query: TalonAutomationStartsQuery = {}, signal?: AbortSignal) {
		const params: Record<string, string | number | boolean> = {}
		for (const [name, value] of Object.entries(query)) {
			if (value !== null && value !== undefined) params[name] = value
		}
		return HttpClient.get<TalonAutomationStarts>(
			`/talon/v2/automation/${encodeURIComponent(customerCode)}/starts`,
			{
				params,
				signal
			}
		)
	},
	/** The verdict context beside the gate's score (admin only; behind "Talon v2"). */
	getVerdicts(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<TalonAutomationVerdicts>(
			`/talon/v2/automation/${encodeURIComponent(customerCode)}/verdicts`,
			{ signal }
		)
	},
	judgeStart(startId: number, body: TalonAutomationJudgmentUpdate) {
		return HttpClient.put<TalonAutomationJudgmentResult>(
			`/talon/v2/automation/starts/${encodeURIComponent(String(startId))}/judgment`,
			body
		)
	}
}
