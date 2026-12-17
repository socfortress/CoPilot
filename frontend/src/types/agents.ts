export interface Agent {
	id?: number
	agent_id: string
	ip_address: string
	os: string
	hostname: string
	label: string
	/** Always criticality === "Critical": kept for talon-analyst and older clients (#1410). */
	critical_asset: boolean
	/** Null until someone assesses the asset (Not set), never read as Low (#1410). */
	criticality?: AssetCriticality | null
	wazuh_last_seen: string
	velociraptor_id: string
	velociraptor_last_seen: string
	wazuh_agent_version: string
	wazuh_agent_status: AgentStatus
	velociraptor_agent_version: string
	/** Set when the id was entered by hand: the agent sync then never re-matches it by hostname. */
	velociraptor_id_pinned?: boolean
	customer_code: null | string
	vulnerabilities?: AgentVulnerabilities[]
	online?: boolean
	quarantined?: boolean
}

export enum AgentStatus {
	Active = "active",
	Disconnected = "disconnected",
	NotFound = "not found"
}

export interface AgentVulnerabilities {
	id?: string
	architecture: string
	condition: string
	cve: string
	cvss2_score: number
	cvss3_score: number
	detection_time: string
	external_references: string[]
	name: string
	published: string
	severity: VulnerabilitySeverity
	status: string
	title: string
	type: string
	updated: string
	version: string
}

export enum VulnerabilitySeverity {
	Critical = "Critical",
	High = "High",
	Low = "Low",
	Medium = "Medium",
	Untriaged = "Untriaged"
}

export type OutdatedWazuhAgents = Agent[]

export type OutdatedVelociraptorAgents = Agent[]

export interface AgentSca {
	// only policy_id is guaranteed — Wazuh omits the rest on some policies
	policy_id: string
	description: string | null
	fail: number
	start_scan: Date | null
	references: string | null
	name: string | null
	pass: number
	score: number
	end_scan: Date | null
	total_checks: number
	hash_file: string | null
	invalid: number
}

export interface ScaPolicyResult {
	description: string
	id: number
	reason: string
	command: string
	rationale: string
	condition: "all" | "any" | "none"
	title: string
	result: "failed" | "not applicable" | "passed"
	policy_id: string
	remediation: string
	compliance: ScaPolicyResultCompliance[]
	rules: ScaPolicyResultRule[]
}

export interface ScaPolicyResultCompliance {
	value: string
	key: string
}

export interface ScaPolicyResultRule {
	type: "command" | "directory" | "file" | "numeric" | string
	rule: string
}

export interface AgentArtifactData {
	id: number
	agent_id: string
	velociraptor_id: string
	customer_code: string | null
	artifact_name: string
	flow_id: string
	bucket_name: string
	object_key: string
	file_name: string
	content_type: string
	file_size: number
	file_hash: string
	collection_time: string
	uploaded_by: number | null
	notes: string | null
	status: string
}

// Bulk Delete Types
export type BulkDeleteAgentStatus = "disconnected" | "never_connected" | "active"

/**
 * One agent, as a request names it. An agent id is unique per Wazuh manager only (#1414): the customer,
 * and within one customer the host name, say which agent when several carry the id.
 */
export interface AgentRef {
	agent_id: string
	customer_code?: string | null
	hostname?: string
}

export interface BulkDeleteAgentRequest {
	/** An id more than one of the caller's agents carries is refused: name those in `agents`. */
	agent_ids?: string[]
	agents?: AgentRef[]
}

export interface BulkDeleteFilterRequest {
	customer_code?: string
	status?: BulkDeleteAgentStatus
	disconnected_days?: number
}

export interface BulkDeleteAgentResult {
	agent_id: string
	success: boolean
	message: string
	/** The agent's, once found; else what the request named. */
	customer_code?: string | null
	hostname?: string | null
}

export interface BulkDeleteAgentsResponse {
	total_requested: number
	successful_deletions: number
	failed_deletions: number
	results: BulkDeleteAgentResult[]
}

/** An agent's criticality, least to most critical (#1410). Null is Not set: nobody has assessed it. */
export type AssetCriticality = "Low" | "Medium" | "High" | "Critical"

/** A tag on an agent: a plain label (`value` is "") or a key and a value. */
export interface AssetTag {
	key: string
	value: string
}

export interface AssetTagOut extends AssetTag {
	id: number
	created_at: string | null
	created_by: string | null
}

/** A tag CoPilot added for software it found on the agent (#1434). Nobody edits these. */
export interface AutomaticTag extends AssetTag {
	/** What it's based on, as a sentence. Names in it come from the endpoint: text, never markup. */
	evidence: string
	found_at: string | null
	/** Days the agent has reported without the software; the tag goes after 7. */
	missing_days: number
}

/** How far Wazuh's inventory let CoPilot check an agent for automatic tags. */
export type InventoryState = "full" | "no_services" | "none" | "ambiguous" | "unchecked"

/** A Customer Knowledge `asset_role` fact recorded for the agent's host (read-only beside the context). */
export interface AssetKnowledgeRole {
	id: number
	/** Customer Knowledge's value, e.g. `domain_controller`. */
	role: string
	crown_jewel: boolean
	owner: string | null
	note: string | null
}

/** What the SOC records about one agent (`GET /agents/{agent_id}/asset-context`). */
export interface AssetContext {
	agent_id: string
	hostname: string
	customer_code: string | null
	criticality: AssetCriticality | null
	critical_asset: boolean
	/** The rule that gave it its criticality (#1434); null when it was set by hand. */
	criticality_rule: string | null
	role: string | null
	services: string[]
	owner: string | null
	business_unit: string | null
	notes: string | null
	tags: AssetTagOut[]
	/** 0 while nothing has been recorded; an edit sends the version it was made from. */
	version: number
	updated_at: string | null
	updated_by: string | null
	knowledge_roles: AssetKnowledgeRole[]
	automatic_tags: AutomaticTag[]
	/** Null for an agent without a customer, which gets no automatic tags. */
	inventory: InventoryState | null
	inventory_checked_at: string | null
}

/** Replaces the role, services, owner, business unit and notes (a field left empty is cleared). */
export interface AssetContextPayload {
	role: string | null
	services: string[]
	owner: string | null
	business_unit: string | null
	notes: string | null
	expected_version: number
}

/** An agent's context as the agent list shows it: no notes. */
export interface AssetContextSummary {
	agent_id: string
	hostname: string
	customer_code: string | null
	criticality: AssetCriticality | null
	role: string | null
	services: string[]
	owner: string | null
	business_unit: string | null
	tags: AssetTag[]
	automatic_tags: AutomaticTag[]
	/** Why the agent couldn't be fully checked for automatic tags; null when it was. */
	inventory: Exclude<InventoryState, "full"> | null
}

/** What one edit changes on every agent it names (#1430). A key left out isn't touched; null clears it. */
export interface AssetChanges {
	criticality?: AssetCriticality | null
	role?: string | null
	owner?: string | null
	business_unit?: string | null
	services?: { add: string[]; remove: string[] }
	tags?: { add: AssetTag[]; remove: AssetTag[] }
}

export interface BulkEditRequest {
	agents: AgentRef[]
	changes: AssetChanges
	/** Keep the criticality, role, owner and business unit an agent already has. */
	only_missing: boolean
}

/** What setting (or with a null value, clearing) one field does; the counts add up to the review's agents. */
export interface BulkFieldReview {
	field: "criticality" | "role" | "owner" | "business_unit"
	value: string | null
	filled: number
	replaced: number
	unchanged: number
	kept: number
	/** Agents whose criticality a rule gave: set to that level it becomes set by hand, cleared it stays (#1434). */
	by_rule: number
	replaced_values: { value: string; agents: number }[]
}

/** What adding or removing one service or tag (`key` or `key=value`) does. */
export interface BulkItemReview {
	field: "services" | "tags"
	action: "add" | "remove"
	value: string
	changed: number
	unchanged: number
}

export interface BulkLeftOutAgent {
	agent_id: string
	hostname: string | null
	customer_code: string | null
	reason: "not_found" | "ambiguous" | "no_customer" | "too_many_services" | "too_many_tags"
	message: string
}

export interface BulkEditReview {
	agents: number
	changing: number
	customers: { customer_code: string | null; agents: number }[]
	fields: BulkFieldReview[]
	items: BulkItemReview[]
	/** Agents that leave Critical or High for a lower level, the rules' part included: the first 50. */
	lowered: { agent_id: string; hostname: string; customer_code: string | null; criticality: AssetCriticality }[]
	lowered_total: number
	/** What the criticality rules do right after the edit (#1434): the level they give, or null for Not set. */
	rules: { criticality: AssetCriticality | null; rule: string | null; agents: number }[]
	left_out: BulkLeftOutAgent[]
	/** Sent back to apply exactly this. */
	review: string
}

export interface BulkEditResult {
	updated: number
	left_out: BulkLeftOutAgent[]
	edit_id: string | null
}

/** What one column of an imported asset list does (#1430), on the agents whose row fills it. */
export interface AssetImportFieldReview {
	field: BulkFieldReview["field"]
	filled: number
	replaced: number
	/** Already read as their row does, a level a rule gave included: it stays the rule's. */
	unchanged: number
	/** Kept their own value (only_missing). */
	kept: number
	/** A rule gave their level and the row asks another: it becomes theirs, set by hand (#1434). */
	from_rule: number
	/** The values the rows set, the most common first. */
	values: { value: string; agents: number }[]
	replaced_values: { value: string; agents: number }[]
}

/** A row the import leaves out, and why. */
export interface AssetImportProblem {
	/** In the file, the column names being line 1. */
	line: number
	hostname: string | null
	reason:
		| "no_hostname"
		| "bad_value"
		| "extra_cells"
		| "not_found"
		| "ambiguous"
		| "duplicate"
		| "too_many_services"
		| "too_many_tags"
	message: string
}

export interface AssetImportReview {
	customer_code: string
	/** The rows read, blank lines aside: those that set nothing, the agents', and the ones left out. */
	rows: number
	empty_rows: number
	agents: number
	changing: number
	columns: string[]
	/** What the first line names that isn't a column: left alone. */
	ignored_columns: string[]
	fields: AssetImportFieldReview[]
	/** The services and tags added, the most common first: the first 50 of `items_total`. */
	items: BulkItemReview[]
	items_total: number
	lowered: BulkEditReview["lowered"]
	lowered_total: number
	rules: BulkEditReview["rules"]
	/** The first 500 of `problems_total`, by line. */
	problems: AssetImportProblem[]
	problems_total: number
	/** Sent back with the same file to import exactly this. */
	review: string
}

export interface AssetImportResult {
	updated: number
	problems: AssetImportProblem[]
	problems_total: number
	edit_id: string | null
}

export interface AssetTagOption {
	key: string
	/** The values in use with this key; a plain label has none. */
	values: string[]
}

/** What is in use across the agents the caller can see, for pickers and filters. */
export interface AssetContextOptions {
	roles: string[]
	services: string[]
	owners: string[]
	business_units: string[]
	/** The tags people added. */
	tags: AssetTagOption[]
	automatic_tags: AssetTagOption[]
}

/** The criticality an agent has now, and the rule that gave it (#1434); null when it was set by hand. */
export type CriticalityResult = Pick<AssetContext, "agent_id" | "criticality" | "critical_asset" | "criticality_rule">

/** How an alert's asset was matched to an agent, among the alert's own customer's agents only. */
export type AssetMatch = "agent_id" | "hostname" | "velociraptor_id" | "none" | "ambiguous"

/** One of an alert's assets with its agent's context (`GET …/alert/{id}/asset-context`). */
export interface AlertAssetContext {
	asset_id: number
	asset_name: string
	match: AssetMatch
	/** Not matched yet: the agent shown comes from a lookup now, which the alert's priority doesn't count (#1412). */
	match_pending?: boolean
	/** This asset's agent is the one whose criticality the alert's priority went by. */
	decides_priority?: boolean
	agent_id: string | null
	hostname: string | null
	/** The agent's customer, which with its id and host name says which agent. */
	customer_code: string | null
	criticality: AssetCriticality | null
	role: string | null
	services: string[]
	owner: string | null
	business_unit: string | null
	notes: string | null
	tags: AssetTag[]
	automatic_tags: AutomaticTag[]
	knowledge_roles: AssetKnowledgeRole[]
}
