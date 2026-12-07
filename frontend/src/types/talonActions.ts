/**
 * Talon v2 action proposals as CoPilot mirrors them (plan M5-11a; talon-analyst SPEC §5.3 M5-11,
 * §8 "v2 API" Actions, §9.5). `GET /api/talon/actions/{id}` reads the proposal back from
 * talon-analyst as the caller and answers CoPilot's mirror row (`ActionOut`), plus whether the
 * caller may decide it and whether they asked for it.
 *
 * Everything the card shows comes from here, never from the chat stream: `target`, `args`,
 * `customer_code` and `reason` are talon-analyst's record as CoPilot stored it. `reason` and a
 * comment are untrusted plain data (the model wrote them): shown as text, never rendered.
 *
 * An automatic investigation's **card** (talon-analyst AP-5; SPEC D106, D85 e) is the same record
 * bound to the investigation's job instead of a chat thread: `job_id` set, `thread_id` null,
 * requested by `talon-investigation` (no person), with CoPilot's alert, automation level and the
 * investigation model. CoPilot mirrors it only once its binding checks passed. A single file
 * (`collect_endpoint_file`; talon-analyst AP-6b, SPEC D107) is only ever such a card's.
 */

/** talon-analyst's own status of the record. */
export type TalonActionTalonStatus = "pending" | "approved" | "denied" | "expired" | "executed" | "failed" | "withdrawn"

/** CoPilot's state of the mirror row (`talon_action_request.state`). */
export type TalonActionState =
	| "pending"
	| "claiming"
	| "claimed"
	| "executing"
	| "executed"
	| "failed"
	| "denied"
	| "expired"
	| "withdrawn"
	| "refused"
	| "claim_lost"
	| "unreported"

export type TalonActionName =
	| "set_alert_status"
	| "assign_alert"
	| "comment_on_alert"
	| "quarantine_host"
	| "release_host"
	| "collect_artifact"
	| "endpoint_command"
	| "collect_endpoint_file"

export interface TalonActionProvenance {
	/** The thread had read text the injection defender flagged, before this turn. */
	untrusted_seen?: boolean
	/** The injection defender flagged text read in the turn that proposed this. */
	injection_detected?: boolean
	/** The thread used web text. */
	web_used?: boolean
	/** Endpoint actions (EA-3): the turn read the rows of one of the thread's own Velociraptor flows. */
	endpoint_output_used?: boolean
	/** A command only: a run of 24 or more of its characters appears in that endpoint output. */
	copied_from_output?: boolean
	/**
	 * A command only: talon-analyst's heuristic risk labels (`network_fetch`, `delete_or_kill`,
	 * `registry_or_service`, `account_change`, `persistence`, `shutdown_or_reboot`). They inform.
	 */
	risk_labels?: unknown
	/** A command only: `read-only` (a plain read or a pipeline of reads) or `free-form`. */
	shape?: unknown
	/** A collection only: the catalogue's one-line note for the artifact, plain text. */
	catalogue_note?: unknown
	/**
	 * A single file's card only: what named its path, the alert's context field or a level-1
	 * collection's artifact and column, as talon-analyst wrote it. CoPilot checks that itself.
	 */
	file_source?: unknown
	/** An investigation's card: `investigation`. */
	source?: unknown
	/** A card the investigation would have run on Auto but proposed instead: `auto`; else null. */
	downgraded_from?: unknown
	/**
	 * Why it was proposed instead of run: `flagged` (the investigation read text the injection
	 * defender flagged or couldn't fully scan) or `policy` (the level was lowered while it ran).
	 */
	downgrade?: unknown
	/** A card: characters of text the investigation read that the injection defender didn't scan. */
	unscanned_chars?: unknown
	[key: string]: unknown
}

export interface TalonActionResult {
	success?: boolean
	message?: string
	status_code?: number | null
	[key: string]: unknown
}

/**
 * Where the file an approved card collects is (`ActionFile`; talon-analyst AP-6b): the run only starts
 * the collection. Named as the automated starts' list names them (`TalonAutomationStart`).
 */
export interface TalonActionFile {
	start_id: number
	/** `TalonAutomationFileState`; `pending` and `finishing` are still under way. */
	file_state?: string | null
	/** The collected file's size (never the zip's) and SHA-256. */
	file_bytes?: number | null
	file_sha256?: string | null
	/** CoPilot's code for why it wasn't collected. */
	code: string | null
}

export interface TalonAction {
	id: string
	/** A chat proposal's thread; null for an investigation's card. */
	thread_id: string | null
	/** An investigation's card: its job (CoPilot's `ai_analyst_job` id); null for a chat proposal. */
	job_id?: string | null
	/** An investigation's card: its job's alert, as CoPilot's binding checked it. */
	alert_id?: number | null
	/** An investigation's card: the automation level CoPilot classified its artifact at (1–4). */
	level?: number | null
	/** An investigation's card: the investigation model the run named, if any (untrusted text). */
	model?: string | null
	customer_code: string
	/** CoPilot's user id of whoever asked Talon for it, as a string (talon-analyst's `user_id`). */
	requester_user_id: string
	/** The requester's CoPilot user name, read now; null if the user no longer exists. */
	requester_username?: string | null
	action: TalonActionName | string
	side_effect: "external-action" | "endpoint-action" | string
	executes_through?: string | null
	/**
	 * `{alert_id}` for an alert action; `{customer_code, agent_id, velociraptor_id, hostname}` for a
	 * host, plus `os` (`windows`, `linux`) for a collection or a command.
	 */
	target: Record<string, unknown>
	/**
	 * CoPilot's arguments for the route that runs it (a comment is in `args.comment`). A collection:
	 * `{hostname, velociraptor_id, artifact_name, parameters: {env: [{key, value}]}}`; a command:
	 * `{hostname, velociraptor_id, artifact_name, command}`, the command verbatim; a single file:
	 * `{hostname, velociraptor_id, file_path}`, the path as it is collected.
	 */
	args: Record<string, unknown>
	/** The model's reason as one plain line: untrusted, shown as text. */
	reason: string
	/** A comment that holds a link: shown raw, the links highlighted, never clickable. */
	links: boolean
	provenance: TalonActionProvenance
	talon_status: TalonActionTalonStatus | string
	state: TalonActionState | string
	/** CoPilot's fixed text for how the row got to its state, or null. */
	state_reason?: string | null
	/** `expires_at` passed while nobody decided it (CoPilot's own clock). */
	expired: boolean
	/** Naive UTC (`DATETIME`), without an offset. */
	expires_at: string
	/** Seconds until `expires_at` by CoPilot's clock when it answered (0 once passed). */
	expires_in_seconds?: number
	/** For an approved record: when talon-analyst stops waiting for its result (naive UTC); null before. */
	result_due_by?: string | null
	created_at?: string | null
	decision?: "approve" | "deny" | string | null
	approver_user_id?: number | null
	approver_username?: string | null
	decided_at?: string | null
	/**
	 * Why it was denied: a reason from the agreement gate's list (`JudgmentReason`), required to deny
	 * an investigation's card (its denial is evidence, SPEC D104), optional for a chat proposal.
	 */
	deny_reason?: string | null
	execution_result?: TalonActionResult | null
	executed_at?: string | null
	/** An executed single file's card: where its file is; null for anything else. */
	file?: TalonActionFile | null
	/** talon-analyst has the result (`executed` or `failed`). */
	outcome_reported: boolean
	can_decide: boolean
	is_requester: boolean
}

export interface TalonActionResponse {
	success: boolean
	message: string
	action: TalonAction
}

export interface TalonActionListResponse {
	success: boolean
	message: string
	actions: TalonAction[]
}

export type TalonActionScope = "pending" | "mine"
