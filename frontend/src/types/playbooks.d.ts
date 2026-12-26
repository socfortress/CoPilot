// Response-playbook builder shapes — mirror backend app/playbooks/schema/playbooks.py.

export interface PlaybookNodeInputDef {
	name: string
	label: string
	kind: "entity" | "literal" | "select"
	entity_type?: string | null
	required: boolean
	options?: string[] | null
	placeholder?: string | null
	help?: string | null
	/** A readable label per option ("24h" → "Last 24 hours"), when the backend sends one. */
	option_labels?: Record<string, string> | null
	/** The kinds of value it accepts (ip, host, hash…); empty = any value. A hint, never enforced (D13). */
	contains?: string[]
	/** The value type it needs (`list` for a Filter or Merge source); null = any (D13). */
	accepts_type?: PlaybookOutputType | null
	/** The pick list (GET /pickers) the builder offers for this typed value; null = free text only (D14). */
	picker?: "event_source" | "assignee" | "alert_tag" | null
	/** Whether the engine refuses this input bound to untrusted data (a free-text command surface). */
	refuses_untrusted?: boolean | null
	/**
	 * RB-17: why the run refuses fetched (untrusted) data bound to this input, from the backend's taint tables:
	 * `command` (a command or free-text argument the run executes with), `datastore_id` (the key or category that picks a
	 * Shuffle datastore entry), `file_id` (the id that picks a Shuffle file). `null`: not refused. Absent: an older backend
	 * that doesn't send it (the builder then falls back to its own mirrors).
	 */
	refuses_untrusted_kind?: "command" | "datastore_id" | "file_id" | null
	/**
	 * CF-8: whether a block-output binding of this input may be optional (read a default when its source didn't run):
	 * false on a change block, a choice input and a Prompt's question / options. Absent (a client-built input, an older
	 * backend) = the switch is hidden.
	 */
	optional_allowed?: boolean
}

/** An output datapath's value type (backend domain.outputs.OUTPUT_TYPES). */
export type PlaybookOutputType = "string" | "number" | "boolean" | "object" | "list"

/** One row of a block's output table: DATA PATH | TYPE | CONTAINS (D13). */
export interface PlaybookOutputField {
	path: string
	type: PlaybookOutputType
	contains?: string[]
	description?: string
	/** For a list: the fields each item carries (empty = the items vary). */
	item_fields?: string[]
	/** Absent from some ok results. */
	optional?: boolean
}

export type PlaybookTaint = "trusted" | "untrusted" | "propagate"
export type PlaybookActionType = "investigate" | "write" | "contain" | "logic" | "prompt"

export interface PlaybookNodeType {
	type: string
	label: string
	category: "enrichment" | "endpoint" | "logic" | "action" | "response" | "prompt" | "output"
	description: string
	icon?: string | null
	inputs: PlaybookNodeInputDef[]
	required_scopes: string[]
	output_kind: string
	/** "read" (enrichment / read-only collect) or "change" (modifies an endpoint — approval phase). */
	risk?: string
	/** The datapaths this node's output exposes, offered by the datapath picker when binding to it. */
	output_fields?: string[]
	/** The block's typed output table (D13): every datapath with its type, what it contains and a list's item fields. */
	outputs?: PlaybookOutputField[]
	/** The app (connector) this block belongs to, one of `apps[].id` (D03). */
	app?: string | null
	/** Whether its output is fetched data (untrusted), analyst-made (trusted), or passes its inputs' taint on. */
	taint?: PlaybookTaint
	/**
	 * The datapaths of a `propagate` block whose output stays trusted even when its body is untrusted
	 * (`decision.result`, `prompt.answer`); a whole-output ref is never trusted (backend domain/taint.py).
	 */
	trusted_paths?: string[]
	/** What leaves CoPilot when this block runs (R08): an IOC value, other content, or null (nothing leaves). */
	egress?: "indicator" | "content" | null
	/** The third parties it sends to, as the backend names them (untrusted text); empty when `egress` is null. */
	egress_to?: string[]
	action_type?: PlaybookActionType | null
	/** Whether this block can run on this deployment (null: not known). */
	available?: boolean | null
	unavailable_reason?: string | null
	/**
	 * CF-7: whether the block can end in an error, so an "on failure" edge may leave it (false for a Join, a Prompt
	 * and a Sub-playbook block). Optional: an older backend does not send it.
	 */
	can_fail?: boolean
	/**
	 * RB-17: every per-value input starting with this prefix refuses fetched data (`arg.` on the Shuffle change blocks);
	 * null: none. Absent: an older backend (the builder falls back to its own mirror).
	 */
	refuses_untrusted_prefix?: string | null
	/**
	 * RB-17: a read or write Shuffle block refuses fetched data in an `arg.<input>` naming where a request goes or who
	 * receives it; which inputs those are is the chosen action's `destination_inputs`.
	 */
	refuses_untrusted_destinations?: boolean
}

/** An app (connector) of the Apps & Actions browser, with its configuration status. */
export interface PlaybookApp {
	id: string
	label: string
	icon?: string | null
	description: string
	status: "ready" | "not_configured" | "simulated" | "unknown"
	available?: boolean | null
	reason?: string | null
}

export interface PlaybookNodeTypesResponse {
	success: boolean
	message: string
	node_types: PlaybookNodeType[]
	/** Lab/demo switch is on — endpoint actions (collect/command/quarantine) are simulated. */
	simulate_endpoints?: boolean
	/** The apps the blocks belong to, in display order (D03). */
	apps?: PlaybookApp[]
	/** A block run once per item (`foreach`) outputs this wrapper, not its own table (D13). */
	foreach_outputs?: PlaybookOutputField[]
	/** CF-7: the datapaths every block's result exposes beside its own table (`block_status`, `block_error`). */
	block_outputs?: PlaybookOutputField[]
	/** CF-7: every value `block_status` can read (success, failed, unknown). */
	block_status_values?: string[]
	/** CF-7: the block-result datapaths that stay trusted whatever the block fetched (`block_status`). */
	block_trusted_paths?: string[]
	/** CF-8: the longest default an optional binding may carry, in characters (1000); absent from an older backend. */
	binding_default_max?: number
	/** RB-10: the longest reason (code points, after trimming) a Deny or a Withdraw may carry (500); absent from an older backend. */
	decision_reason_max?: number
	/** RB-27: the bounds a playbook, a launch and a save are held to; absent from an older backend. */
	playbook_limits?: PlaybookLimits
}

/** RB-27: the bounds the server holds a playbook, a launch and a save to (`domain/graph_limits.py:PLAYBOOK_LIMITS`). */
export interface PlaybookLimits {
	blocks_max?: number
	edges_max?: number
	inputs_per_block_max?: number
	literal_max_chars?: number
	graph_max_chars?: number
	entities_max?: number
	entity_name_max?: number
	entity_value_max?: number
	description_max?: number
	tags_max?: number
	tag_max?: number
	subplaybooks_max?: number
}

/**
 * An upstream block's output (schema/playbooks.py NodeRef). CF-8: `optional: true` lets the reader run on `default`
 * when that block didn't run (skipped, denied, expired, withdrawn or failed); both keys are absent on an ordinary one.
 */
export interface PlaybookNodeRef {
	node: string
	path?: string | null
	optional?: boolean
	/** The author's literal: short single-line text, a number or a bool. */
	default?: string | number | boolean | null
}

/** A node input binding: a literal string, a run entity, an upstream node's output, or the current for-each item. */
export type PlaybookBinding = string | { entity: string } | PlaybookNodeRef | { item: string }

export interface PlaybookGraphNode {
	id: string
	type: string
	inputs: Record<string, PlaybookBinding>
	/** SOAR "for each": run this node once per item of an upstream node's list output (never optional: CF-8). */
	foreach?: { node: string; path?: string | null; optional?: boolean; default?: string | number | boolean | null } | null
	/** The analyst's name for the block (`virustotal_reputation_1`); display only, never run on. */
	name?: string | null
	/** The analyst's notes on the block; display only. */
	notes?: string | null
}

/**
 * An edge's branch label: "true"/"false" leave a Decision; CF-7's "failure" leaves any block that can fail and is
 * taken only when that block ended in an error.
 */
export type PlaybookBranch = "true" | "false" | "failure"

export interface PlaybookGraphEdge {
	source: string
	target: string
	/** "true"/"false" routes a Decision's branch, "failure" a block's error; null/absent = a plain flow edge. */
	branch?: PlaybookBranch | null
}

/** A canvas point (R19), as a launch sends it and a run's `layout` returns it. */
export interface PlaybookCanvasPoint {
	x: number
	y: number
}

/** The graph's own meta the backend keeps (allowlisted: the playbook's id and name, and the flow direction). */
export interface PlaybookGraphMeta {
	playbook_id?: string | null
	playbook_name?: string | null
	/** R19: the canvas's flow direction (`LR` | `TB`); returned inside a run's `graph.meta`. */
	layout?: { direction?: string } | null
}

export interface PlaybookGraph {
	nodes: PlaybookGraphNode[]
	edges: PlaybookGraphEdge[]
	meta?: PlaybookGraphMeta | null
}

export interface PlaybookRunRequest {
	graph: PlaybookGraph
	customer_code?: string | null
	/** The alert the run was launched from — the write-back nodes act on it. */
	alert_id?: number | null
	entities: Record<string, string>
	/** CF-D1: the playbook the run was launched from (a saved id, or `template:<slug>`); at most 80 characters. */
	playbook_id?: string | null
	/** CF-D1: the playbook's name, shown in Recent runs and the approvals queue; at most 255 characters. */
	playbook_name?: string | null
	/** R19: the canvas positions by block id, rounded; a reopened run lays out as launched. Display only. */
	positions?: Record<string, PlaybookCanvasPoint>
}

/** CF-D1: the context a Validate sends, the same a launch sends, so the server's Shuffle checks run before Launch. */
export interface PlaybookRunContext {
	customer_code?: string | null
	alert_id?: number | null
	entities?: Record<string, string>
}

/**
 * A dry run's block data (executor.py): what the block would run with, and CF-8's `defaulted_inputs`, the inputs that
 * would read their optional binding's default because the source block didn't run. Read defensively (nodeIo.ts).
 */
export interface PlaybookDryRunData {
	dry_run: true
	resolved_inputs?: Record<string, unknown>
	/** CF-8: the inputs the block would run on their default, sorted. */
	defaulted_inputs?: string[]
	would_refuse?: unknown
	failure_path?: unknown
	shuffle_unchecked?: unknown
}

export interface PlaybookNodeResult {
	node_id: string
	type: string
	status: "ok" | "empty" | "error"
	summary: string
	data?: unknown
	error?: string | null
}

/** Launch acknowledgement — the run executes in the background; poll the run id for results. */
export interface PlaybookRunResponse {
	success: boolean
	message: string
	run_id: string
	status: string
	node_count: number
	dry_run: boolean
	/**
	 * SBD-3: the launch's non-error issues (backend RunResponse.warnings: fixed server texts, e.g. SB-4's
	 * shuffle_runs_blocked); never a refusal. Absent from an older backend.
	 */
	warnings?: PlaybookValidationIssue[] | null
}

export interface PlaybookNodeRun {
	node_id: string
	node_type: string
	status:
		| "pending"
		| "running"
		| "ok"
		| "empty"
		| "error"
		| "awaiting_approval"
		| "awaiting_prompt"
		| "denied"
		| "blocked"
		| "skipped"
		| "expired"
		| "withdrawn"
		| "cancelled"
		| "interrupted"
		| "dismissed"
	summary: string
	data?: unknown
	error?: string | null
	/** The analyst's name for the block (`virustotal_reputation_1`), echoed by the run record. */
	name?: string | null
	/** For a change action that needed approval: who approved/denied it. */
	decided_by?: string | null
	/** Per-node timing (ISO, UTC) for the run-view timeline. */
	started_at?: string | null
	finished_at?: string | null
	/** R21: how long the block ran (server-measured, ms); null unless it executed. */
	duration_ms?: number | null
	/**
	 * R21/RB-19: "s" when both stored times are whole seconds (MySQL DATETIME: a sub-second block reads 0), "ms" when
	 * they carry fractions; null with `duration_ms`.
	 */
	duration_precision?: "s" | "ms" | null
	/**
	 * R13, per caller and never stored: whether the signed-in analyst may decide this awaiting change (role, the
	 * run's customer and the target host), and whether they (the launcher) may withdraw it. Absent = false.
	 */
	can_decide?: boolean
	can_withdraw?: boolean
	/** R15: when the block began awaiting a decision (ISO, UTC). */
	awaiting_since?: string | null
	/** R15, only while it awaits approval: when the approval expires (ISO, UTC) and the seconds left by the server's clock. */
	approval_expires_at?: string | null
	approval_expires_in_seconds?: number | null
	/**
	 * PB-5, only while it awaits an answer: when the prompt expires unanswered (ISO, UTC), the seconds left by the
	 * server's clock, and whether it is already past that time (an interrupted run: resuming it expires the prompt).
	 */
	prompt_expires_at?: string | null
	prompt_expires_in_seconds?: number | null
	prompt_past_window?: boolean
	/** R15: the target host's record as the change was queued (null when not taken). Untrusted. */
	target_snapshot?: Record<string, unknown> | null
	/**
	 * Client-only, never sent by the server: when the browser received this result (ms), stamped by the builder so
	 * `approval_expires_in_seconds` is counted from the read it came with, even when an older result is restored.
	 */
	received_at?: number
	/**
	 * D24, client-only, never sent by the server: set only on a sub-playbook block's rolled-up result (the server sends
	 * no row for the block itself); how many of its inner run nodes (the synthetic __exit join included) have settled,
	 * of how many.
	 */
	inner_rollup?: { settled: number; total: number }
	/**
	 * DE-3, client-only, never sent by the server: set only on a dry run's sub-playbook rollup (which carries no data,
	 * so its data can't say it is a dry run); `refused` counts its inner blocks the real run would refuse, `unchecked`
	 * (SBD-11) its inner Shuffle blocks the dry run didn't check against Shuffle.
	 */
	dry_run_rollup?: { refused: number; unchecked?: number }
	/** R18: how many times the block was run again after an interruption (0 = never). */
	attempt?: number
	/** R18, per caller and never stored: whether this caller may settle this interrupted block. Absent = false. */
	can_settle?: boolean
	/**
	 * R18, per caller: how this interrupted block may be settled (`rerun` and/or `skip`; a for-each write of a real
	 * run can only be skipped; empty once the run is finished). The server sends strings: the UI keeps only these two.
	 */
	settle_outcomes?: string[]
	/** R18: an interrupted change whose own host lock from the interrupted attempt still lives: when it expires (ISO, UTC). */
	lock_held_until?: string | null
	/** R18: an interrupted block this backend is still finishing in the background: nothing can be done with it yet. */
	still_finishing?: boolean
	/**
	 * SB-3, per caller and never stored: whether this caller may check this Shuffle block in Shuffle (an interrupted
	 * block, or an error that may have run, of a real run). Offered only by the server; absent = false.
	 */
	can_check_shuffle?: boolean
	/**
	 * RB-39, per read and never stored, on an `awaiting_prompt` row only: whether the question carries fetched
	 * (untrusted) data, in the shape of the approvals queue's `PlaybookPromptItem.untrusted_inputs`
	 * (`{question: {block_id, block_name, block_type} | block id}`). Not a change row's `data.untrusted_inputs`.
	 */
	untrusted_inputs?: Record<string, unknown> | null
}

/** R18: what to do with an interrupted block: run it again (a change is re-queued for a fresh approval) or skip it. */
export type PlaybookSettleOutcome = "rerun" | "skip"

/**
 * A block's own note that it cut a list (R46): `data.truncated` on a list block (event search,
 * vulnerabilities, SCA, packages, host cases, alert comments, Velociraptor collect and command,
 * filter, merge), and on a for-each with `field: "items"`. `field` is a top-level key of the same
 * data; `total` is how many items the source had. The boolean `truncated` the comment write-backs
 * output (the comment was cut, not a list) is not a TruncatedNote.
 */
export interface TruncatedNote {
	/** The top-level key of the list that was cut. */
	field: string
	/** How many items the list kept. */
	kept: number
	/** How many items there were, as the source counted them. */
	total: number
}

export interface PlaybookRunStatusResponse {
	success: boolean
	run_id: string
	status: "running" | "completed" | "failed" | "awaiting_approval" | "cancelled" | "interrupted"
	dry_run: boolean
	/** How the run executed ("live" | "simulated"), R11. */
	mode: string
	/** Whether a change action was actually faked (R11): the builder marks the whole run view "Simulated". */
	simulated: boolean
	/** The saved playbook's name the run was launched from, when the graph carried one. Untrusted. */
	playbook_name?: string | null
	/** R17: how many blocks are still running; a client keeps polling while this is above 0, whatever `status`. */
	in_flight?: number
	/** R17, per caller: whether this caller may cancel the run. */
	can_cancel?: boolean
	/** R18: what a recovery route did (for example, that settling a block resumed the rest of the run). Empty otherwise. */
	message?: string
	/** SB-3: on the answer of a Shuffle check only: how Shuffle's record settled the block. Absent otherwise. */
	shuffle_outcome?: ShuffleOutcomeDecision | null
	/** R18, per caller: whether this caller may resume the interrupted run now. */
	can_resume?: boolean
	/**
	 * R47/RB-6: why nothing on the run can be approved, answered or resumed now (a fixed text: it was launched with
	 * another endpoint mode than the switch says now), else null. Deny and Withdraw stay open.
	 */
	mode_changed?: string | null
	/** R18, on an interrupted run: what interrupted it, `restart` | `timeout` | `both` (an unknown value is worded generically). */
	interrupted_by?: string | null
	/** R18: the interrupted writes that need Re-run or Skip before a resume can move anything. */
	needs_settle?: string[]
	/** R18: interrupted changes waiting for their own host lock: block id → when it expires (ISO, UTC), or null when unread. */
	waiting_for_lock?: Record<string, string | null>
	/** R18: interrupted blocks this backend is still finishing in the background. */
	still_finishing?: string[]
	/** R18: when the backend last showed it was working on the run (ISO, UTC). */
	heartbeat_at?: string | null
	customer_code?: string | null
	/** The alert the run was launched from: where its summary is posted. */
	alert_id?: number | null
	created_by?: string | null
	created_at?: string | null
	completed_at?: string | null
	node_count: number
	ok_count: number
	nodes: PlaybookNodeRun[]
	/**
	 * The graph the run executed (sub-playbooks expanded as run), as stored at launch; null when unreadable.
	 * D08/D17: the Debugger reopens a past run from this, rebuilding its nodes, bindings, for-each and branches.
	 * It arrives as a raw dict; its `meta.layout.direction` is the flow direction it was launched with, and the
	 * blocks' positions come in `layout` (else replay parses defensively and auto-arranges).
	 */
	graph?: PlaybookGraph | null
	/** The entity values the run resolved its bindings from; replay restores them. */
	entities?: Record<string, string>
	/**
	 * R19: the canvas positions the run was launched from, by block id. Empty for a run launched without
	 * positions; a block a sub-playbook brought in (`sp/x`) never has one.
	 */
	layout?: Record<string, PlaybookCanvasPoint>
	/**
	 * CF-5: who posted the run's summary comment to its alert and when (ISO UTC), recorded on the run by the server so
	 * it survives reloads and sessions; null when not posted. A run's summary is posted at most once.
	 */
	summary_posted?: PlaybookSummaryPosted | null
}

/** CF-5: who posted a run's summary and when (ISO UTC; null when the record has no time). */
export interface PlaybookSummaryPosted {
	by: string
	at: string | null
}

/**
 * CF-5: a post-summary refused (409): the run isn't final yet (`summary_not_final`) or its summary was already posted
 * (`summary_already_posted`, with who posted it and when).
 */
export interface PlaybookSummaryRefusal {
	success: false
	message: string
	code: "summary_not_final" | "summary_already_posted"
	summary_posted?: PlaybookSummaryPosted | null
}

// --- Phase 6: the saved-playbook library ---

/** A saved graph with canvas positions (what the library stores and restores). */
export interface PlaybookSavedGraph {
	nodes: {
		id: string
		type: string
		position?: { x: number; y: number }
		inputs: Record<string, PlaybookBinding>
		foreach?: { node: string; path?: string | null } | null
		/** The analyst's name for the block; stored verbatim with the saved graph. */
		name?: string | null
		/** The analyst's notes on the block; stored verbatim with the saved graph. */
		notes?: string | null
	}[]
	edges: { source: string; target: string; branch?: PlaybookBranch | null }[]
}

export interface PlaybookSummary {
	/**
	 * "<int>" for a saved playbook, "template:<slug>" for a built-in or SOCFortress repo template,
	 * "template:custom:<customer>:<slug>" for a customer repo's (#1473).
	 */
	id: string
	name: string
	description: string
	tags: string[]
	customer_code?: string | null
	/**
	 * #1473: where a template comes from ("builtin", "socfortress" or "customer"); null for a saved playbook. A Shuffle
	 * use case's template carries its own ("shuffle_usecase").
	 */
	source?: string | null
	/** #1473: a repo template's repo (owner/name) and its folder in it. */
	source_repo?: string | null
	source_path?: string | null
	enabled: boolean
	is_template: boolean
	node_count: number
	/** When listed for an alert: this playbook uses at least one entity the alert provides. */
	suggested?: boolean
	/**
	 * PB-1: a suggested starter template's fit, higher first (a vendor match, then a host OS match, then the entity types
	 * shared); null (or absent) for anything not suggested and for saved playbooks.
	 */
	suggest_score?: number | null
	/**
	 * PB-7: a suggested starter template the alert's own detection (its name) points to; its score includes the detection
	 * bonus. PB-11: also kept on a template that is not suggested because its Shuffle step can't run for this customer.
	 * False (or absent) for anything else. Computed per request, never stored.
	 */
	detection_match?: boolean
	created_by?: string | null
	updated_at?: string | null
	/** R20: how many saved playbooks use this one as a sub-playbook (computed by the server on every read). */
	used_by?: number
	/** SH5: the Shuffle app names the playbook's Shuffle blocks use (`name:<App>` refs, resolved per customer). */
	requires_shuffle_apps?: string[]
	/** SH5: the ones this customer's Shuffle lacks; null (or absent) when unknown: no claim is made. */
	shuffle_missing_apps?: string[] | null
	/** SH5 review: when listed for a customer, whether it has a Shuffle set up at all; null (or absent) when unknown. */
	shuffle_available?: boolean | null
	/**
	 * SH5 review / SB-8: the Shuffle apps the playbook uses that need a saved credential this customer's Shuffle has none
	 * of; null (or absent) when unknown: no claim is made.
	 */
	shuffle_unready_apps?: string[] | null
	/**
	 * SB-25: the Shuffle apps the playbook uses whose actions CoPilot didn't read for this customer (`shuffle_actions_unread`),
	 * so none of their actions can be checked; null (or absent) when unknown.
	 */
	shuffle_unchecked_apps?: string[] | null
	/** SH7b: the tool categories the playbook's "any tool" blocks name (`category:<Category>`), by display name (`EDR`). */
	requires_shuffle_categories?: string[]
	/** SH7b: the ones this customer's Shuffle has no usable tool for; null (or absent) when unknown: no claim is made. */
	shuffle_missing_categories?: string[] | null
	/**
	 * RB-12: the block types on this playbook (and the sub-playbooks it names) that /node-types reports `available: false`
	 * on this deployment: such a block may not run. `null` or absent: not computed (never read it as "all available");
	 * `[]`: none unavailable.
	 */
	unavailable_types?: string[] | null
}

/** R20: a saved playbook that uses another as a sub-playbook, one the caller can see. Untrusted text. */
export interface PlaybookInUseParent {
	id: string
	name: string
	created_by?: string | null
	/** Whether the caller may change it (its creator or an admin). */
	can_edit: boolean
}

/** R20: the 409 from DELETE /library/{id} (or a scope-moving PUT) while saved playbooks still use it. */
export interface PlaybookInUseBody {
	success: false
	message: string
	code: "in_use"
	parents: PlaybookInUseParent[]
	/** Parents in customers the caller can't see: counted, never named. */
	hidden_parents: number
}

export interface PlaybookDetail extends PlaybookSummary {
	graph: PlaybookSavedGraph
	/** D22: a save's non-blocking validation warnings (e.g. a write block inside a for-each). */
	warnings?: PlaybookValidationIssue[]
}

export interface PlaybookLibraryResponse {
	success: boolean
	message: string
	playbooks: PlaybookSummary[]
	templates: PlaybookSummary[]
}

export interface PlaybookDetailResponse {
	success: boolean
	message: string
	playbook?: PlaybookDetail | null
}

export interface PlaybookSaveRequest {
	name: string
	description?: string
	graph: PlaybookSavedGraph
	tags?: string[]
	customer_code?: string | null
}

// --- Phase 7: run history ---

export interface RunHistoryItem {
	run_id: string
	status: string
	dry_run: boolean
	/** How the run executed ("live" | "simulated"), R11. */
	mode: string
	/** Whether a change action was actually faked (R11). */
	simulated: boolean
	/** The saved playbook's name the run was launched from, when the stored graph carried one (else null). */
	playbook_name?: string | null
	alert_id?: number | null
	customer_code?: string | null
	node_count: number
	ok_count: number
	created_by?: string | null
	created_at?: string | null
	completed_at?: string | null
	/** R18: the run is interrupted: it must be resumed (or its blocks settled) before anything on it runs again. */
	needs_resume?: boolean
}

// --- D18: playbook identity (name, source, unsaved-change issues) ---

/** Where the loaded graph came from, shown as the top bar's source chip. */
export type PlaybookSource = "new" | "template" | "saved" | "run"

/** One thing to fix before launch: a required input left empty, or a Decision with no True/False branch. */
export interface PlaybookIssue {
	nodeId: string
	name: string
	/** The two D18 checks, and CF-7's copies of the server's failure-branch and block-result checks. */
	kind:
		| "missing-input"
		| "no-branch"
		| "failure-not-allowed"
		| "failure-conflict"
		| "meta-path"
		| "meta-subplaybook"
		// CF-8: the client copies of the server's optional-binding checks (optionalBindings.ts)
		| "invalid-optional-flag"
		| "invalid-binding-default"
		| "default-without-optional"
		| "optional-on-change"
		| "optional-reaches-change"
	detail: string
	/** D22: the missing input's name (a missing-input issue only), so it dedupes against the server's. */
	input?: string
}

// --- D22: server validation issues on the canvas ---

/** One structural finding from the backend (`domain/validate.py:issue_as_dict`; `IssueOut`). Untrusted text. */
export interface PlaybookValidationIssue {
	/** The fixed issue code (`select_must_be_literal`, `data_cycle`, ...). */
	code: string
	/** The fixed message for the code; never carries a bound value. */
	message: string
	/** `error` refuses launch/save; `warning` does not. */
	severity: "error" | "warning"
	/** The block the issue is on (an `sp/inner` id for an expanded sub-playbook), or null for the graph. */
	node_id?: string | null
	/** The input the issue is on, or null. */
	input?: string | null
}

/** The item's name for the backend issue shape. */
export type Issue = PlaybookValidationIssue

/** `POST /playbooks/validate`: every structural issue in a graph, with no side effects. */
export interface PlaybookValidateResponse {
	success: boolean
	message: string
	/** True when no issue has error severity. */
	valid: boolean
	issues: PlaybookValidationIssue[]
}

/** One row of the merged issues list (client checks + live server issues), as the Issues panel shows it. */
export interface BuilderIssue {
	/** Unique per row (for v-for). */
	key: string
	/** The canvas block the row is about, or null for a graph-level issue. */
	nodeId: string | null
	/** The block's display name (else its id), or "Playbook" for a graph-level issue. */
	name: string
	/** Which check found it: a client check, or the server. */
	kind: PlaybookIssue["kind"] | "server"
	/** The client detail (input label / branch note) or the server's fixed message. */
	detail: string
	/** Error or warning; client rows are errors. */
	severity: "error" | "warning"
	/** The issue code (client rows carry the server's code for the same check). */
	code?: string
	/** The input name the issue is on, if any. */
	input?: string | null
	/** The input's label from the block's definition, when known. */
	inputLabel?: string | null
	/** The rest of an `sp/inner` id: the issue is inside this sub-playbook block. */
	inner?: string | null
	/** A server `node_id` that is not on the canvas. */
	unplaced?: string | null
	/** How many identical server issues this row stands for. */
	count?: number
}

/** A block's server-issue mark: the ring severity (error beats warning) and what each issue says. */
export interface NodeIssueMark {
	severity: "error" | "warning"
	items: { code: string; message: string; input: string | null; inputLabel: string | null; inner: string | null }[]
}

/** `GET /runs?scope=`: runs you launched, or runs with a change action you may decide (R13). */
export type PlaybookRunScope = "mine" | "decidable"

/** What an approve sends besides the run and node (R15): the self-approval, the re-typed host, the drift acknowledgement. */
export interface PlaybookApproveOptions {
	selfApprove?: boolean
	confirmHostname?: string
	/** Only together with the `drift_fingerprint` the refusal returned, so a stale acknowledgement can't approve an unseen diff. */
	acknowledgeDrift?: boolean
	driftFingerprint?: string
}

/**
 * The reason code of an approval refused by an approval-time guard (backend ApprovalRefusalOut.code). R15's guards,
 * plus three Shuffle refusals, each a retryable 409 that keeps the block awaiting approval (nothing ran, nothing was
 * spent; Deny and Withdraw still work): `shuffle_check_failed` (SH3: the action, workflow or datastore entry couldn't
 * be read to check it), `shuffle_org_shared` (SB-1: the customer's Shuffle organization is shared) and
 * `shuffle_runs_blocked` (SB-4: the organization's app runs are known used up).
 */
export type ApprovalRefusalCode =
	| "target_changed"
	| "already_in_state"
	| "mode_changed"
	| "drift"
	| "host_locked"
	| "lock_unavailable"
	| "rate_limited"
	| "shuffle_check_failed"
	| "shuffle_org_shared"
	| "shuffle_runs_blocked"

/** An approval refused by an R15 guard: CoPilot's `{success, message}` plus what the approval card needs. Untrusted. */
export interface PlaybookApprovalRefusal {
	success: false
	message: string
	code: ApprovalRefusalCode
	/** `{field: {queued, now}}` for each field of the target host that changed. */
	diff?: Record<string, { queued?: unknown; now?: unknown }> | null
	/** Only on `drift`: send it back with `acknowledge_drift=true`. */
	drift_fingerprint?: string | null
	/** The run holding the host's change lock (`host_locked`). */
	holder_run_id?: string | null
	/** When the approver may try again (`rate_limited`, and a Shuffle refusal when the server sends one). */
	retry_after_seconds?: number | null
}

/** D38 / R22: which approvals the queue lists: those the caller may decide, or those on runs the caller launched. */
export type PlaybookApprovalScope = "decidable" | "mine"

/**
 * D38 / R22: one change action awaiting approval, as `GET /playbooks/approvals` lists it. Every string is untrusted
 * (shown as text); `target_snapshot` is R15's host record or SH3's Shuffle record (`kind: shuffle_action|shuffle_workflow`).
 */
export interface PlaybookApprovalItem {
	/** RB-9: what the queue item is; prompts are listed apart (`PlaybookPromptItem`, kind 'prompt'). */
	kind?: "approval"
	run_id: string
	node_id: string
	node_type: string
	node_name: string | null
	playbook_name: string | null
	alert_id: number | null
	customer_code: string | null
	requested_by: string
	self_requested: boolean
	simulated: boolean
	awaiting_since: string
	expires_in_seconds: number | null
	approval_expires_at: string | null
	pending_inputs: Record<string, unknown> | null
	/** Input name → where it came from (an origin object `{block_id, block_name, block_type}`, or a block id). */
	untrusted_inputs: Record<string, unknown> | null
	target_snapshot: Record<string, unknown> | null
	can_decide: boolean
	can_withdraw: boolean
	/** R47: why an approval would be refused now (the run's endpoint mode differs from the switch), else null. */
	mode_changed?: string | null
}

export interface PlaybookApprovalsResponse {
	success: boolean
	message: string
	approvals: PlaybookApprovalItem[]
	/** Why the list is empty for this caller (the server's text), when it says. */
	empty_reason: string | null
	/** More approvals matched than are listed (the newest are). */
	truncated?: boolean
	/** RB-9: the open prompts (decidable: those the caller may answer; mine: those of runs the caller launched). */
	prompts?: PlaybookPromptItem[]
	/** RB-9: how many listed prompts the caller may answer, kept apart from the approvals' count. */
	prompt_count?: number
	/** RB-9: more prompts matched than are listed (the newest are). */
	prompts_truncated?: boolean
}

/**
 * RB-9: one open prompt (a Prompt block awaiting an analyst's answer), as `GET /playbooks/approvals` lists it beside the
 * approvals. Every string is untrusted and only ever shown as text; the question may echo fetched data, and
 * `untrusted_inputs` then names where it came from (`{question: {block_id, block_name, block_type} | block id}`).
 */
export interface PlaybookPromptItem {
	kind: "prompt"
	run_id: string
	node_id: string
	node_type: string
	node_name: string | null
	playbook_name: string | null
	alert_id: number | null
	customer_code: string | null
	requested_by: string
	self_requested: boolean
	simulated: boolean
	awaiting_since: string
	/** PB-5: when the prompt expires unanswered (ISO, UTC) and the seconds left by the server's clock; absent from an older server. */
	expires_at?: string | null
	expires_in_seconds?: number | null
	/** PB-5: past that time on an interrupted run (nothing on a frozen run expires; resuming it expires the prompt). */
	past_window?: boolean
	question: string
	options: string[]
	untrusted_inputs: Record<string, unknown> | null
	/** Whether the caller may answer it now (the respond route's own rule, on a run that isn't frozen). */
	can_answer: boolean
	/** The run is interrupted: it must be resumed before the prompt can be answered. */
	needs_resume: boolean
	/** RB-6: why an answer would be refused now (the run's endpoint mode changed since launch), else null. */
	mode_changed: string | null
}

export interface PlaybookRunHistoryResponse {
	success: boolean
	message: string
	runs: RunHistoryItem[]
	/**
	 * RB-18: pass as `before` (with the same scope) to read the next, older page; null when no older run exists. Opaque:
	 * sent back exactly as given.
	 */
	next_cursor?: string | null
	/** RB-18: older runs may exist past this page. A short, even empty, page with has_more true means keep paging. */
	has_more?: boolean
}

// --- Phase 1: alert context (pre-fill the builder from an alert) ---

export interface AlertContextEntity {
	type: string
	value: string
	/** Where this value came from, e.g. "asset", "ioc: IP", "correlation". */
	source: string
}

export interface AlertContextAsset {
	hostname: string
	agent_id?: string | null
	velociraptor_id?: string | null
	/** The enrolled host's OS, so the builder can default the collect/action catalogue filter. */
	os?: string | null
	/**
	 * PB-4 / PB-8: "collector" for the server that received or forwarded the event's log: the Wazuh manager (agent 000),
	 * or a syslog/network alert's log server (a Graylog node, an unenrolled asset of a non-endpoint source). Never the
	 * device the alert is about: such an asset is never a host entity.
	 */
	role?: "collector" | null
}

export interface AlertContext {
	alert_id: number
	alert_name: string
	source?: string | null
	customer_code: string
	status?: string | null
	created?: string | null
	entities: AlertContextEntity[]
	assets: AlertContextAsset[]
	/** PB-10: how many of the alert's IOCs were dropped as run inputs (a hidden character, too long, or misshapen). */
	dropped_iocs?: number
}

export interface AlertContextResponse {
	success: boolean
	message: string
	context?: AlertContext | null
}

// --- Phase 2: Velociraptor collect catalogue ---

export interface CatalogParam {
	name: string
	label: string
	type?: string | null
	default?: string | boolean | null
	description?: string | null
}

export interface CatalogArtifact {
	/** The real Velociraptor name — what actually executes. */
	name: string
	/** Friendly display name. */
	label: string
	category: string
	os: string
	description?: string | null
	parameters: CatalogParam[]
	/** On the analyst allowlist (an analyst may collect it); false: admin or responder only. */
	analyst_allowed?: boolean | null
}

export interface ArtifactCatalogResponse {
	success: boolean
	message: string
	artifacts: CatalogArtifact[]
	/** Where the list came from: Velociraptor itself, the analyst allowlist (unreachable), or simulation. */
	source?: "live" | "allowlist" | "simulated" | null
	/** Velociraptor is configured but could not be read: the list is the fallback. */
	degraded?: boolean | null
	degraded_reason?: string | null
}

// --- CoPilot Actions catalogue (remediation/response scripts for the copilot_action node) ---

export interface CopilotActionParam {
	name: string
	label: string
	type?: string | null
	required: boolean
	description?: string | null
	enum?: string[] | null
	default?: string | null
}

/**
 * One row of the block inspector's Parameters list: the chosen CoPilot Action's parameter (CopilotActionParam)
 * or the chosen Velociraptor artifact's (CatalogParam), read as the catalogue sent it. Both shapes are
 * assignable to it, so a field only one of them carries is optional: an artifact parameter has no `required`
 * and no `enum`, and its `default` may be a boolean.
 */
export interface PlaybookParamRow {
	name: string
	label: string
	type?: string | null
	required?: boolean
	description?: string | null
	enum?: string[] | null
	default?: string | boolean | null
}

export interface CopilotActionItem {
	/** The real action name — what actually executes. */
	name: string
	description: string
	technology?: string | null
	category?: string | null
	tags: string[]
	parameters: CopilotActionParam[]
	/** "Firewall IP block" for WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION (lossy: `name` stays the identity). */
	display_name?: string | null
	version?: string | null
	last_updated?: string | null
	script_name?: string | null
	repo_url?: string | null
}

export interface CopilotActionCatalogResponse {
	success: boolean
	message: string
	actions: CopilotActionItem[]
	/** ok, not_configured (no COPILOT_API_KEY) or unavailable (the inventory could not be read). */
	status?: "ok" | "not_configured" | "unavailable" | null
	/** Why: set for the failures, and for a stale-but-good inventory served with status ok. */
	status_reason?: string | null
	fetched_at?: string | null
	total?: number | null
}

// --- D14: pick lists for typed inputs (GET /playbooks/pickers) — mirror schema/playbooks.py ----------
/** Which list GET /pickers answers (`truncated` / `unavailable` name them). */
export type PickerList = "event_sources" | "assignees" | "tags"

export interface PickerEventSource {
	name: string
	enabled: boolean
}

export interface PickerAssignee {
	username: string
	role: "admin" | "analyst" | "responder"
}

/**
 * Pick lists for one customer. Names only: no field here carries an email, an index pattern, a URL or a
 * credential. `truncated` names a list cut at its cap; `unavailable` a list that could not be read.
 */
export interface PickersResponse {
	success: boolean
	message: string
	customer_code: string
	event_sources: PickerEventSource[]
	assignees: PickerAssignee[]
	tags: string[]
	truncated: PickerList[]
	unavailable: PickerList[]
}

// --- Shuffle (SH1/SH2): the customer's Shuffle apps, actions and workflows -------------------------------
// Everything here comes from the customer's Shuffle org through CoPilot: untrusted text, read defensively.

/** A Shuffle action's or workflow's risk, as CoPilot classifies it from Shuffle's safety hints. */
export type ShuffleRisk = "read" | "write" | "change"

/**
 * SB-3: what a check in Shuffle did: `ok` (Shuffle's record shows the run finished; the block is ok), `failed` (it failed
 * before any step succeeded; the block's failure path runs) or `unchanged` (Shuffle can't tell yet, or its record can't
 * settle this block).
 */
export type ShuffleOutcomeDecision = "ok" | "failed" | "unchanged"

/**
 * SB-3: `data.shuffle_run` on a Shuffle block, recorded the moment Shuffle confirmed its run started: the execution,
 * the block's kind and risk, when it started, and the action or workflow it names. Deliberately read without the org
 * reference and workflow id it also carries: neither is shown.
 */
export interface ShuffleRunStartRecord {
	execution_id: string
	started_at: string
	kind: "action" | "workflow"
	risk: ShuffleRisk
	app?: string
	action?: string
	workflow_name?: string
}

/** SB-3: `data.shuffle_outcome` on a block settled from Shuffle's record: who checked, when, what Shuffle said. */
export interface ShuffleOutcomeRecord {
	checked_by: string
	checked_at: string
	shuffle_status: string
	previous_status?: string
}

/**
 * SB-3: `data.shuffle_checked` on a block a check found final but only partly done in Shuffle: its status is unchanged
 * and it is no longer offered for a check. (`data.abort_requested: true` says CoPilot asked Shuffle to stop the run.)
 */
export interface ShuffleCheckedRecord {
	final: boolean
	shuffle_status: string
	checked_by: string
	checked_at: string
}

/** SB-7: a for-each Shuffle read block's item status (an item never reached is `not_sent`). */
export type ShuffleForeachRowStatus = "ok" | "empty" | "error" | "interrupted" | "cancelled" | "not_sent" | "stopped_at_input"

/**
 * SB-7: one row of a for-each Shuffle read block's `runs` (backend domain/shuffle.py foreach_item_row): every key always
 * there, null when it doesn't apply. `item` is the scrubbed item text, at most 500 characters (`item_truncated` when the
 * server had to cut it: what the item ran with is in the block's stored inputs); `result` only for an `ok` item, bounded
 * to 16 KB (`result_truncated`); `error` a fixed text for any other. Every string is untrusted.
 */
export interface ShuffleForeachRow {
	index: number
	item: string
	status: ShuffleForeachRowStatus
	execution_id: string | null
	result: Record<string, unknown> | null
	error: string | null
	item_truncated?: boolean
	result_truncated?: boolean
	/** SB-15: a `stopped_at_input` item whose run CoPilot asked Shuffle to stop. */
	abort_requested?: boolean
}

/** SB-7: present when the for-each list was longer than a Shuffle block runs over (it was cut). `note` is a server text. */
export interface ShuffleForeachItemCap {
	limit: number
	total: number
	note: string
}

/** SB-7: one item's start record (`data.shuffle_item_runs`): a start record plus its index in the list. Untrusted. */
export interface ShuffleItemStartRecord extends ShuffleRunStartRecord {
	item: number
}

/** SB-7: an earlier attempt's item start record (`data.previous_shuffle_item_runs`), oldest first. Untrusted. */
export interface ShufflePreviousItemRun extends ShuffleRunStartRecord {
	item: number
	attempt: number
}

/**
 * SB-7: a for-each Shuffle read block's data: the generic for-each keys plus its own (`runs`, `not_sent`, `item_cap`,
 * the item start records and those of earlier attempts). Every string is what Shuffle or the item held: untrusted.
 */
export interface ShuffleForeachData {
	count: number
	ok: number
	failed: number
	items: unknown[]
	results: unknown[]
	runs?: ShuffleForeachRow[]
	not_sent?: number
	/** SB-15: how many items stopped at a User Input step (never counted as failed); absent when none. */
	stopped_at_input?: number
	item_cap?: ShuffleForeachItemCap
	shuffle_item_runs?: ShuffleItemStartRecord[]
	previous_shuffle_item_runs?: ShufflePreviousItemRun[]
}

/** One property of an action's input JSON Schema. */
export interface ShuffleSchemaProperty {
	type?: string | string[] | null
	title?: string | null
	description?: string | null
	enum?: unknown[] | null
	default?: unknown
}

/** An action's input JSON Schema (an object of properties). */
export interface ShuffleInputSchema {
	type?: string | null
	properties?: Record<string, ShuffleSchemaProperty> | null
	required?: string[] | null
}

/** Shuffle's own safety hints for an action (its MCP annotations). */
export interface ShuffleActionHints {
	read_only?: boolean | null
	destructive?: boolean | null
	idempotent?: boolean | null
	open_world?: boolean | null
}

export interface ShuffleAction {
	name: string
	title?: string | null
	description?: string | null
	input_schema?: ShuffleInputSchema | null
	risk?: string | null
	hints?: ShuffleActionHints | null
	/** The block type the server says runs it (`shuffle_action_<risk>`); a stronger one may be placed, never a weaker. */
	block_type?: string | null
	/**
	 * RB-17: the inputs (names only) that say where a request goes or who receives it: a read or write block naming this
	 * action refuses fetched data bound to `arg.<name>` for them. Absent or null from an older backend.
	 */
	destination_inputs?: string[] | null
}

/** A credential saved in the customer's Shuffle org (its id and label only, never the secret). */
export interface ShuffleCredential {
	id: string
	label?: string | null
}

export interface ShuffleApp {
	app_id: string
	name: string
	version?: string | null
	categories?: string[] | null
	credential_required?: boolean | null
	credentials?: ShuffleCredential[] | null
	actions?: ShuffleAction[] | null
	/** The app's actions couldn't be read just now (its list is empty for that reason). */
	actions_error?: boolean | null
	/**
	 * SB-25: the app is listed, but CoPilot didn't read its actions (the organization has more apps, or larger ones, than
	 * one catalogue read reads actions for). Its list is empty for that reason: not a failure, and a block on it is refused.
	 */
	actions_unread?: boolean | null
	/** How many of the app's actions CoPilot doesn't offer (they run code, need a secret input, or can't be described). */
	excluded_actions?: number | null
	/** SH8: a link to the customer's Shuffle page where an admin adds this app's credential (untrusted; http(s) only is shown as a link). */
	credential_setup_url?: string | null
}

/**
 * SB-8: a saved credential as the re-check read it: its id, its label and `valid` exactly as Shuffle reports it (null:
 * not checked, or Shuffle doesn't say; never inferred). Never its fields.
 */
export interface ShuffleCredentialCheck {
	id: string
	label: string
	valid: boolean | null
}

/**
 * SB-8: one app of the customer's Shuffle after a credential re-check. `credential_required` and `ready` are null when
 * no catalogue was cached to say; `credential_setup_url` is Shuffle's page to add one, only while one is needed and none
 * is saved (untrusted: shown as a link only when it is a plain http(s) URL).
 */
export interface ShuffleCredentialApp {
	app_id: string
	name: string
	version: string
	credential_required: boolean | null
	credentials: ShuffleCredentialCheck[]
	ready: boolean | null
	credential_setup_url: string | null
}

/**
 * SB-8: POST /playbooks/shuffle/credentials/recheck. `message` is a fixed text; `cached` when the re-check made moments
 * ago was served again (Shuffle not asked); `next_recheck_in_seconds` until Shuffle may be asked again;
 * `catalogue_updated` when the backend's cached catalogue now carries these credentials (then every app that needs or
 * has a credential is listed). Refusals: 409 `shuffle_org_shared` (SB-1), 503 `shuffle_rate_limited` with
 * `retry_after_seconds` (and Retry-After).
 */
export interface ShuffleCredentialRecheckResponse {
	success: boolean
	message: string
	apps: ShuffleCredentialApp[]
	checked_at: string
	cached: boolean
	next_recheck_in_seconds: number
	catalogue_updated: boolean
	shared: boolean
}

/** GET /playbooks/shuffle/status: whether this customer's Shuffle can be used, and why not. */
export interface ShuffleStatusResponse {
	success: boolean
	message: string
	available: boolean
	/**
	 * Why it can't be used. SB-14: when it is the server's ORG_FAMILY_UNKNOWN (Shuffle couldn't confirm the org has no
	 * sub-organizations) it is retryable, a notice rather than a setup matter.
	 */
	reason?: string | null
	apps_count?: number | null
	/** SH3: Shuffle is refusing this customer's runs just now (placing blocks stays allowed), and why. */
	runs_blocked?: boolean | null
	runs_blocked_reason?: string | null
	/**
	 * SB-1: the customer's Shuffle organization is shared with another customer. `shared_reason` is a fixed text:
	 * why CoPilot won't use it for this customer, or (PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG) what it still does. SB-14: it
	 * may also be the sub-organization text (a parent org counts as shared) or, under the opt-in, the "couldn't confirm"
	 * text; always shown as sent.
	 */
	shared?: boolean | null
	shared_reason?: string | null
}

/**
 * SH7b: one of Shuffle's labels for a tool category, and the action of this customer's chosen app it resolves to now
 * (null: none; `ambiguous`: several, so a block naming it is refused). Untrusted text from Shuffle.
 */
export interface ShuffleCategoryLabel {
	label: string
	action?: string | null
	risk?: ShuffleRisk | string | null
	/** The Shuffle block type to place for it (from `risk`; a weaker one is refused); null with no action. */
	block_type?: string | null
	ambiguous?: boolean | null
	/** Not in Shuffle's vocabulary for the category: a label the chosen app's own actions carry. */
	extra?: boolean | null
}

/**
 * SH7b: a tool category ("Any EDR") and the app this customer's Shuffle chose for it (null: none chosen;
 * `app_installed` false: chosen, but the org doesn't have it). A block names it `category:<key>` + `label:<label>`.
 */
export interface ShuffleCategory {
	category: string
	key: string
	app_id?: string | null
	app_name?: string | null
	app_installed?: boolean | null
	/** The chosen app's actions couldn't be read: no label says what it resolves to (not "no such action"). */
	actions_unavailable?: boolean | null
	labels?: ShuffleCategoryLabel[] | null
}

/** GET /playbooks/shuffle/catalogue: the apps installed in the customer's Shuffle org, with their actions. */
export interface ShuffleCatalogueResponse {
	success: boolean
	message: string
	apps: ShuffleApp[]
	/** SH7b: each tool category and this customer's chosen app for it (absent from an older backend). */
	categories?: ShuffleCategory[] | null
	/** SH7b: Shuffle's per-category choices couldn't be read (the apps are still listed). */
	categories_unavailable?: boolean | null
	/** SB-25: the organization lists more apps than CoPilot keeps; `apps_left_out` says how many were left out. */
	truncated?: boolean | null
	apps_left_out?: number | null
	/** SB-25: how many listed apps carry `actions_unread` (a count, never Shuffle's text). */
	actions_unread_apps?: number | null
}

export interface ShuffleWorkflow {
	id: string
	name: string
	description?: string | null
	steps?: number | null
	apps?: string[] | null
	triggers?: string[] | null
	risk?: string | null
	/** The block type the server says runs it (`shuffle_workflow_<risk>`). */
	block_type?: string | null
	/** SH3: what each step does (its label, app, action and risk). */
	steps_detail?: ShuffleWorkflowStep[] | null
	/**
	 * SB-16: the key each step of `steps_detail` (same index) reads under in a workflow block's `step_results`
	 * (`step_results.<key>.result`); absent from an older backend. Labels are untrusted text.
	 */
	step_keys?: ShuffleWorkflowStepKey[] | null
	/**
	 * An app one of its steps uses couldn't be read, so `risk` is a guess (read as change; backend
	 * schema/playbooks.py). Listing its recent runs (SB-6) runs nothing, so it is still offered there.
	 */
	risk_unchecked?: boolean | null
	/** SB-15: why its risk needs approval, each line a server text (plain text, untrusted). */
	risk_reasons?: string[] | null
	/**
	 * SB-2: CoPilot's argument keys a step sends to a destination (an address, recipient, URL or header): key names
	 * only, sorted, at most 50; untrusted text.
	 */
	dest_keys?: string[] | null
	/** SB-2: a step sends the whole argument (or another step's output) to a destination: fetched data is refused anywhere in it. */
	whole_argument_to_destination?: boolean | null
}

/** SB-6: one step of a recent Shuffle run (backend domain/shuffle.py recent_run_row): every string untrusted. */
export interface ShuffleRecentRunStep {
	label: string
	app: string
	action: string
	status: string
}

/**
 * SB-6: one row of "Recent runs of a Shuffle workflow" (backend domain/shuffle.py recent_run_row), newest first. Every
 * string is Shuffle's, scrubbed by CoPilot: untrusted. Times are ISO 8601 UTC; `result` is at most 16 KB of JSON.
 */
export interface ShuffleRecentRun {
	execution_id: string | null
	status: string
	started_at: string | null
	completed_at: string | null
	duration_seconds: number | null
	step_count: number
	/** At most 25 steps (`steps_truncated` says there were more, `step_count` how many). */
	steps: ShuffleRecentRunStep[]
	steps_truncated: boolean
	/** False when Shuffle didn't list this run's steps. */
	steps_listed: boolean
	/** A step's app refused inside a run Shuffle reported as a success. */
	app_refused: boolean
	result: Record<string, unknown> | null
	result_truncated: boolean
}

/** SB-6: the data of "Recent runs of a Shuffle workflow" (backend services/shuffle_runs.py run_recent). */
export interface ShuffleRecentRunsOutput {
	workflow_id: string
	workflow_name: string
	runs: ShuffleRecentRun[]
	count: number
	limit: number
	/** Shuffle has more runs of this workflow than were listed. */
	more: boolean
	/** Entries of the listing left out (another workflow's or organization's, or repeated). */
	dropped?: number
	/** Shuffle's listing was cut before every entry was read. */
	listing_truncated?: boolean
}

/**
 * SB-16: the key a workflow step reads under in a run block's `step_results` (backend schema/playbooks.py
 * ShuffleWorkflowStepKey): `[A-Za-z][A-Za-z0-9_]{0,63}`, made from the label (repeated labels numbered `_2`, `_3`).
 */
export interface ShuffleWorkflowStepKey {
	key: string
	/** The step's label as it made the key (untrusted). */
	label: string
	/** Another step has the same label, so the keys are numbered in the workflow's order. */
	duplicate_label: boolean
}

/**
 * SB-16: one step's own result in a workflow block's `step_results` (backend domain/shuffle.py step_results). Every
 * string is Shuffle's, scrubbed by CoPilot: untrusted. `index` is the run-order position; the flags are present only
 * when true.
 */
export interface ShuffleStepResult {
	index: number
	label: string
	app: string
	action: string
	/** Shuffle's status, upper-cased (SUCCESS, FAILURE, ...). */
	status: string
	/** `{}` when the step returned nothing; null when it was left out (`result_omitted`). */
	result: Record<string, unknown> | null
	/** Cut at 16 KB (`{"text": <the first part>}`). */
	result_truncated?: true
	/** Not kept: too large, or the steps' results together passed the block's limit. */
	result_omitted?: true
	duplicate_label?: true
	/** Matched by its own label: its id names no step of the workflow's definition. */
	unmatched?: true
	/** The step ran more than once; the last run is kept. */
	repeated?: true
}

/** SB-16: where step results sit: a workflow block's ok data, or one row of its for-each `runs` (at most 16 KB in all). */
export interface ShuffleStepResultsCarrier {
	step_results?: Record<string, ShuffleStepResult> | null
	/** A step's result was cut or left out, or the run had more steps than are listed. */
	step_results_truncated?: boolean | null
}

/** SH3: one step of a Shuffle workflow, as CoPilot describes it (untrusted). */
export interface ShuffleWorkflowStep {
	label?: string | null
	app?: string | null
	action?: string | null
	risk?: string | null
}

/** SH3: one of the customer's Shuffle runners (environments). */
export interface ShuffleEnvironment {
	name: string
	type?: string | null
	online?: boolean | null
	default?: boolean | null
}

/** GET /playbooks/shuffle/environments: the customer's Shuffle runners (SH3). */
export interface ShuffleEnvironmentsResponse {
	success: boolean
	message: string
	environments: ShuffleEnvironment[]
	/** SB-1: the organization is shared with another customer, so only its Shuffle Cloud runners are listed. */
	shared?: boolean | null
}

/** SH3: what a queued Shuffle action change runs, as the run recorded it for the approver (untrusted). */
export interface ShuffleActionSnapshot {
	kind: "shuffle_action"
	app_name?: string | null
	app_version?: string | null
	action?: string | null
	/** SH3 (backend domain/shuffle.py:action_snapshot) writes flat keys: `action_title`, `hint_*`, `credential`. */
	action_title?: string | null
	risk?: string | null
	hint_read_only?: boolean | null
	hint_destructive?: boolean | null
	hint_idempotent?: boolean | null
	hint_open_world?: boolean | null
	/** A digest of the action's inputs (compared, never shown). */
	input_schema?: string | null
	credential_id?: string | null
	credential?: string | null
	environment?: string | null
	/** false when the server picked the runner (the block left it on Automatic). */
	environment_chosen?: boolean | null
	/** The older contract's names, still read. */
	title?: string | null
	hints?: ShuffleActionHints | null
	credential_label?: string | null
}

/** SH3: what a queued Shuffle workflow change runs, as the run recorded it for the approver (untrusted). */
export interface ShuffleWorkflowSnapshot {
	kind: "shuffle_workflow"
	/** SH3 (backend domain/shuffle.py:workflow_snapshot): at most 50 steps listed; `step_count` is the whole count. */
	workflow_name?: string | null
	workflow_steps?: ShuffleWorkflowStep[] | null
	step_count?: number | null
	/** A digest of what the workflow runs (compared, never shown). */
	workflow_definition?: string | null
	/**
	 * SB-2: where the workflow's steps send CoPilot's argument, as route lines such as
	 * "argument ip → url (step Get case)" (key and input names, never a value), sorted; at most 50, then
	 * "more routes not shown". [] when CoPilot found none; absent on a snapshot queued before SB-2.
	 */
	dest_keys?: string[] | null
	/** Shuffle's own edited stamp: a whole number of seconds or milliseconds, else its text. Shown, never compared. */
	workflow_edited?: number | string | null
	/** The older contract's names, still read. */
	name?: string | null
	steps?: ShuffleWorkflowStep[] | null
}

/** GET /playbooks/shuffle/workflows: the customer's existing Shuffle workflows. */
export interface ShuffleWorkflowsResponse {
	success: boolean
	message: string
	workflows: ShuffleWorkflow[]
	/** SB-1: the organization is shared with another customer, so none of its workflows is listed (`message` says so). */
	shared?: boolean | null
}

/** SH8: one app of Shuffle's whole public library (untrusted text from Shuffle). */
export interface ShuffleLibraryApp {
	library_id: string
	name: string
	description?: string | null
	categories?: string[] | null
	/** SH9: the action labels the app carries (e.g. "Isolate host"). */
	labels?: string[] | null
	image_url?: string | null
	verified?: boolean | null
	/** Already in this customer's Shuffle org. */
	installed?: boolean | null
	/** The app's id in the customer's org, when installed. */
	app_id?: string | null
	actions_count?: number | null
	credential_required?: boolean | null
}

/** GET /playbooks/shuffle/library: one page of Shuffle's public app library, searched (SH8). */
export interface ShuffleLibraryResponse {
	success: boolean
	message: string
	apps: ShuffleLibraryApp[]
	total?: number | null
	page?: number | null
	has_more?: boolean | null
	/** SH9: how many matching apps carry each category and action label. */
	facets?: ShuffleLibraryFacets | null
	/** SH9: the customer's Shuffle couldn't list its apps, so every `installed` is unknown (false). */
	installed_unknown?: boolean | null
	installed_note?: string | null
	/**
	 * SH11: how many apps the public library has, and whether CoPilot's copy holds fewer (a read the library cut short,
	 * e.g. rate-limited: the rest is read on the next refresh, about every 15 minutes until whole). Search covers the copy.
	 */
	library_total?: number | null
	library_partial?: boolean | null
}

/** SH9: the library's own counts per category and action label (names are untrusted text). */
export interface ShuffleLibraryFacets {
	categories?: Record<string, number> | null
	labels?: Record<string, number> | null
}

/** POST /playbooks/shuffle/library/{library_id}/activate|deactivate: the app added to (or removed from) the customer's Shuffle org (SH8/SH9, admin only). */
export interface ShuffleLibraryActivateResponse {
	success: boolean
	message: string
	app_id?: string | null
	name?: string | null
	library_id?: string | null
	/** SH9: saved playbooks that use the app (a removal made with force). */
	playbooks?: string[] | null
}

/** SH9: a 409 of the library's add / remove routes: CoPilot's {success, message} plus which conflict it is. */
export interface ShuffleLibraryConflictBody {
	success: false
	message: string
	code: "in_use" | "already_installed" | "not_installed" | "name_ambiguous" | "no_shuffle" | "shuffle_org_shared"
	playbooks?: string[]
	app_id?: string | null
}

/**
 * SB-1: the 409 of the Shuffle catalogue, workflows, runners, library preview and add / remove routes when the
 * customer's Shuffle organization is shared with another customer: `message` is a fixed text, nothing of the org.
 */
export interface ShuffleSharedRefusalBody {
	success: false
	message: string
	code: "shuffle_org_shared"
}

/** SH9: one input of a library action: its name and whether it is required (never a value). */
export interface ShuffleLibraryParam {
	name: string
	required?: boolean | null
}

/** SH9: one action of a library app's preview (untrusted text from Shuffle). */
export interface ShuffleLibraryAction {
	name: string
	label?: string | null
	description?: string | null
	parameters?: ShuffleLibraryParam[] | null
	parameters_truncated?: boolean | null
	/** CoPilot will never offer it; `excluded_reason` says why ("runs code", "needs a secret input", …). */
	excluded?: boolean | null
	excluded_reason?: string | null
	destination_inputs?: string[] | null
	/** Unknown (null) until the app is in the customer's Shuffle. */
	risk?: ShuffleRisk | null
}

/** SH9: a library app's preview, read through the customer's Shuffle. */
export interface ShuffleLibraryAppDetail {
	library_id: string
	name: string
	description?: string | null
	categories?: string[] | null
	installed?: boolean | null
	app_id?: string | null
	credential_required?: boolean | null
	actions?: ShuffleLibraryAction[] | null
	actions_truncated?: boolean | null
	risk_note?: string | null
}

/** GET /playbooks/shuffle/library/{library_id}: one library app's actions (SH9). */
export interface ShuffleLibraryPreviewResponse {
	success: boolean
	message: string
	app: ShuffleLibraryAppDetail
}

/** One step of a Shuffle run, as a Shuffle block's output reports it. SB-15: `status` may be "WAITING" (a User Input step). */
export interface ShuffleRunStep {
	label?: string | null
	status?: string | null
}

/** A Shuffle block's output data: `{status, execution_id, result, steps}` (untrusted). */
export interface ShuffleRunData {
	status?: string | null
	execution_id?: string | null
	result?: unknown
	steps?: ShuffleRunStep[] | null
	/** The run may have had its effect (a write or change that didn't settle). */
	may_have_run?: boolean
	/** CoPilot asked Shuffle to stop the run. */
	abort_requested?: boolean
	/** SB-15: a write or change parked at a User Input step nobody answered in Shuffle (an `interrupted` block). */
	shuffle_waiting?: boolean
	/** SB-15: a read that reached a User Input step and was asked to stop (an `error` block). */
	shuffle_stopped_at_input?: boolean
}

// --- SB-17: a read-only browse of the customer's Shuffle datastore (every string is Shuffle's: untrusted text) --------

/** The kind of value a datastore key holds (SB-17's `value_kind`). */
export type ShuffleDatastoreValueKind = "json_object" | "json_array" | "text" | "empty"

/** One datastore category of the customer's Shuffle org (`default`: keys with no category). */
export interface ShuffleDatastoreCategory {
	name: string
	/** How many of the newest keys read hold it; null (never 0) when none was seen. */
	keys_seen: number | null
	writable: boolean
	deletable: boolean
	values_hidden: boolean
	uncategorised: boolean
}

/** GET /playbooks/shuffle/datastore/categories (SB-17). */
export interface ShuffleDatastoreCategoriesResponse {
	success: boolean
	message: string
	categories: ShuffleDatastoreCategory[]
	scanned: number
	scan_full: boolean
	counts_available: boolean
	counts_note: string
	truncated: boolean
	hidden_categories: number
	listed_by_shuffle: number
	default_category: string
	checked_at: string
	shared: boolean
}

/** One key of a category: its name, edited time, size and kind, and a preview of at most 500 characters. */
export interface ShuffleDatastoreKey {
	key: string
	key_truncated: boolean
	/** Epoch seconds; null when Shuffle gave none. */
	edited: number | null
	value_bytes: number
	preview: string
	preview_truncated: boolean
	value_kind: ShuffleDatastoreValueKind | null
	value_redacted: boolean
	value_redacted_reason: string | null
	readable: boolean
	read_problem: string | null
	deletable: boolean
	delete_problem: string | null
}

/** GET /playbooks/shuffle/datastore/keys (SB-17): one page, newest first. */
export interface ShuffleDatastoreKeysResponse {
	success: boolean
	message: string
	category: string
	keys: ShuffleDatastoreKey[]
	count: number
	skipped: number
	/** CoPilot's opaque token for the next page (never read by the browser). */
	next_cursor: string | null
	more: boolean
	depth_limited: boolean
	depth_note: string | null
	order_note: string
	category_note: string | null
	end_uncertain: boolean
	end_note: string | null
	page_shortened: boolean
	page_note: string | null
	shared: boolean
}

/** A browse route's refusal (every status but 2xx): `{success: false, message, code}`, plus a rate limit's wait. */
export interface ShuffleDatastoreBrowseRefusal {
	success: false
	message: string
	code: string
	retry_after_seconds?: number
}

// --- SB-28: the customer org's Shuffle notifications, read only (every string is Shuffle's, scrubbed: untrusted text) -

/** A notification's severity as the server lowers it; anything else is null (no severity). */
export type ShuffleNotificationSeverity = "critical" | "high" | "medium" | "low" | "info"

/** One notification of the customer's Shuffle organization (a failed run, an app error, ...), copied field by field. */
export interface ShuffleNotification {
	id: string | null
	title: string
	/** At most 1,000 characters (`truncated` when cut by the server). */
	description: string
	severity: ShuffleNotificationSeverity | null
	/** ISO 8601 UTC times. */
	created_at: string | null
	updated_at: string | null
	read: boolean
	/** How many times Shuffle recorded it. */
	amount: number
	workflow_id: string | null
	/** From CoPilot's cached workflow list only (null when not cached: show the id). */
	workflow_name: string | null
	/** The item's own, else read from the link Shuffle's own failure notifications carry. */
	execution_id: string | null
	/** The failed step's id (Shuffle's `node_id`, else the link's `node`). */
	node_id: string | null
	app_name: string | null
	action_name: string | null
	node_label: string | null
	failure_reason: string
	/** On Shuffle's UI, keeping only the run's checked `execution_id`, `view=executions` and `node`; null otherwise. */
	reference_url: string | null
	/** A text of this notification was longer than CoPilot shows and was cut by the server. */
	truncated: boolean
}

/** GET /playbooks/shuffle/notifications (SB-28): the newest first, read only (never marked read or cleared). */
export interface ShuffleNotificationsResponse {
	success: boolean
	message: string
	notifications: ShuffleNotification[]
	count: number
	limit: number
	/** This organization's notifications Shuffle listed (the page holds at most `limit`, newest first). */
	listed: number
	more: boolean
	/** Items not shown: another organization's (or naming none), and personal ones (`dropped_personal` of them). */
	dropped: number
	dropped_personal: number
	/** This organization's unread notifications among those listed. */
	unread_count: number
	/** Shuffle's whole list was too large, so only its unread notifications were read (`note` says so). */
	unread_only: boolean
	note: string
	checked_at: string
}

// --- SB-26: the customer org's Shuffle files (GET /playbooks/shuffle/files), read only ----------------------------------

/** A Shuffle file's status: only an `active` file's content can be read. */
export type ShuffleFileStatus = "active" | "deleted" | "uploading" | "created" | "unknown"

/** One of the org's Shuffle files, copied field by field and scrubbed by the server (every string is untrusted text). */
export interface ShuffleFile {
	id: string
	filename: string
	/** The Shuffle namespace (folder); `default` for none. */
	namespace: string
	status: ShuffleFileStatus | string
	content_type: string | null
	/** Bytes, as Shuffle records it. */
	size: number | null
	/** ISO 8601 UTC times. */
	created_at: string | null
	updated_at: string | null
	workflow_id: string | null
	/** From CoPilot's cached workflow list only. */
	workflow_name: string | null
	description: string
	tags: string[]
	shuffle_md5: string | null
	shuffle_sha256: string | null
	/** Its content can be read (the file is `active`). */
	readable: boolean
	/** A text of this file was longer than CoPilot shows and was cut by the server. */
	truncated: boolean
}

export interface ShuffleFilesResponse {
	success: boolean
	message: string
	files: ShuffleFile[]
	count: number
	limit: number
	/** The namespace the list was narrowed to (null: every namespace). */
	namespace: string | null
	/** The namespaces of this organization's files, each one sendable back as is. */
	namespaces: string[]
	/** This organization's files the filter kept (the page holds at most `limit` of them, newest first). */
	listed: number
	more: boolean
	/** Items Shuffle answered that were not shown: another organization's (or naming none), malformed or repeated. */
	dropped: number
	/** This organization's deleted files, left out. */
	inactive: number
	note: string
	checked_at: string
}

// --- SB-27: Shuffle's use-cases offered as starter templates (GET /playbooks/shuffle/usecases) ------------------------

/**
 * A Shuffle use-case a use-case template covers. Every string is Shuffle's (untrusted text, scrubbed and bounded by the
 *  server); each `*_cut` says CoPilot cut that field at its `text_limits` length.
 */
export interface ShuffleUsecaseRef {
	name: string
	group: string
	description: string
	/** The tool category the use-case starts from / ends in (Shuffle's `type` / `last`, lower case when known). */
	type: string | null
	last: string | null
	name_cut: boolean
	group_cut: boolean
	description_cut: boolean
	type_cut: boolean
	last_cut: boolean
}

/**
 * A CoPilot template offered for Shuffle's use-cases, one per recipe. Its `graph` is inline: its id
 * (`shuffle-usecase:<recipe>`) is never a /library id. `name` and `description` are CoPilot's fixed recipe texts.
 */
export interface ShuffleUsecaseTemplate extends PlaybookDetail {
	source: "shuffle_usecase"
	/** The starter template this one copies (`template:<slug>`), or null for CoPilot's own case recipe. */
	based_on: string | null
	usecases: ShuffleUsecaseRef[]
}

/** A Shuffle use-case CoPilot doesn't offer: Shuffle's text (untrusted), a code and CoPilot's fixed reason. */
export interface ShuffleUsecaseNotOffered {
	name: string
	group: string
	type: string | null
	last: string | null
	name_cut: boolean
	group_cut: boolean
	type_cut: boolean
	last_cut: boolean
	code: string
	reason: string
	/** The starter template that does the action with approval (`template:<slug>`, a /library id), else null. */
	suggested_template: string | null
}

export interface ShuffleUsecasesResponse {
	success: boolean
	message: string
	templates: ShuffleUsecaseTemplate[]
	not_offered: ShuffleUsecaseNotOffered[]
	/** How many use-cases Shuffle listed. */
	listed: number
	/** Malformed use-cases skipped. */
	dropped: number
	/** Repeated use-cases counted once. */
	duplicates: number
	/** Shuffle listed more than CoPilot reads. */
	truncated: boolean
	/** Read from CoPilot's 5-minute cache. */
	cached: boolean
	/** A fixed note, shown verbatim. */
	note: string
	checked_at: string | null
	/** The field -> the most characters CoPilot keeps of it: where a field flagged `*_cut` was cut. */
	text_limits: Record<string, number>
}

/** #1473: a playbook exported as a template file (`backend/app/playbooks/services/template_files.py`). */
export interface PlaybookTemplateFile {
	schema_version: number
	slug: string
	name: string
	description: string
	tags: string[]
	graph: Record<string, unknown>
}

/** #1473: one value the export removed or replaced: never the value itself. */
export interface TemplateExportChange {
	node_id: string | null
	input: string
	reason: string
}

export interface TemplateExportResponse {
	success: boolean
	message: string
	template: PlaybookTemplateFile
	changes: TemplateExportChange[]
}

/** #1473: one template repo at its last read. */
export interface TemplateSourceStatus {
	key: string
	kind: "socfortress" | "customer"
	repo: string
	branch: string
	customer_code: string | null
	ok: boolean
	error: string | null
	fetched_at: string | null
	template_count: number
	skipped: { path: string; reason: string }[]
	truncated: boolean
}

export interface TemplateSourcesResponse {
	success: boolean
	message: string
	sources: TemplateSourceStatus[]
	loading?: boolean
	socfortress_repo?: string | null
	builtin_count?: number
}

/** #1473: a customer's template repo, as an admin sees it (never the token). */
export interface TemplateRepoPointer {
	customer_code: string
	repo: string
	branch: string
	enabled: boolean
	has_token: boolean
}

export interface TemplateRepoTestResponse {
	success: boolean
	message: string
	template_count: number
	templates?: { slug: string; name: string; path: string }[]
	skipped: { path: string; reason: string }[]
	truncated?: boolean
}
