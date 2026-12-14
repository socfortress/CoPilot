// The SOCFortress Wazuh rule packs (#1447): backend/app/wazuh_rule_packs/schema/packs.py.

export type SyncOutcome =
	| "stored"
	| "up_to_date"
	| "older"
	| "conflict"
	| "off"
	| "not_configured"
	| "invalid_url"
	| "not_published"
	| "http_error"
	| "unreachable"
	| "too_large"
	| "redirect_refused"
	| "verification_failed"
	| "storage_error"

export interface StoredRelease {
	sequence: number
	commit: string
	created_at: string
	key_id: string
	bundle_sha256: string
	manifest_sha256: string
	stored_at: string
	source: "github" | "upload"
	uploaded_by: string | null
	etag: string | null
	previous_sequence: number | null
	changed_packs: string[]
}

export interface SyncCheck {
	checked_at: string
	outcome: SyncOutcome
	message: string
	sequence: number | null
	trigger: "scheduled" | "manual" | "startup" | "upload"
}

export interface SyncStatus {
	enabled: boolean
	url: string
	trusted_key_ids: string[]
	running: boolean
	release: StoredRelease | null
	last_check: SyncCheck | null
}

export type FileState = "new" | "current" | "outdated" | "changed_here" | "renamed" | "owned_elsewhere" | "unknown"
export type PackState =
	"not_installed" | "up_to_date" | "update_available" | "partly_installed" | "changed_here" | "unknown"

export interface PackFile {
	name: string
	dir: string
	state: FileState
	reason: "edited" | "rules_disabled" | "unreadable" | null
	installed_as: string | null
	leftovers: string[]
	rule_count: number
	disabled_rules: number[]
}

export interface PackPrerequisite {
	kind: string
	text: string
	rules: string[] | null
	snippet: string | null
}

export interface PackStatus {
	id: string
	title: string
	summary: string
	folder: string
	ranges: string[]
	state: PackState
	changed_in: number
	changed_since_previous: boolean
	ignored: boolean
	rule_count: number
	files: PackFile[]
	prerequisites: PackPrerequisite[]
	review_by: { group: string; date: string }[]
	readme: string | null
	warnings: string[]
}

export interface PackCounts {
	packs: number
	up_to_date: number
	update_available: number
	not_installed: number
	changed_here: number
	partly_installed: number
	unknown: number
	ignored: number
	retired_installed: number
}

export interface PacksOverview {
	release: StoredRelease | null
	wazuh_tested: string[]
	manager: {
		reachable: boolean
		error: string | null
		version: string | null
		cluster_enabled: boolean | null
		read_at: string | null
	}
	counts: PackCounts
	packs: PackStatus[]
	retired: { name: string; dir: string; released_content: boolean }[]
	local_files: { name: string; dir: string }[]
}

export interface FileDiff {
	name: string
	dir: string
	state: FileState
	installed_as: string | null
	diff: string | null
	truncated: boolean
	release_content: string | null
}

// Deploying packs to the manager, and rolling a deployment back (PR D): backend/app/wazuh_rule_packs/schema/deploy.py.

export interface DeploySelection {
	packs: string[]
	files: string[]
}

export interface DeployRequest extends DeploySelection {
	review_token: string
}

export type FileAction = "add" | "update" | "rename" | "skip"
export type SkipReason = "current" | "changed_here" | "owned_elsewhere" | "unreadable"

export interface OldName {
	name: string
	delete: boolean
	reason: string | null
}

export interface FilePlan {
	name: string
	dir: string
	pack: string
	state: FileState
	reason: "edited" | "rules_disabled" | "unreadable" | null
	disabled_rules: number[]
	action: FileAction
	skip_reason: SkipReason | null
	installed_as: string | null
	old_names: OldName[]
	before_sha256: string | null
	after_sha256: string | null
	rule_count: number
	diff: string | null
	diff_truncated: boolean
}

export interface RuleConflict {
	rule_id: number
	file: string
	other_file: string
	other_is_stock: boolean
	kept: string
	dropped: string
}

export interface ParentProblem {
	rule_id: number
	file: string
	owner: "deployed" | "manager"
	kind: "if_sid" | "if_matched_sid" | "if_group" | "if_matched_group"
	missing: string[]
	code: number
	blocks: boolean
	provided_by: string[]
}

export interface Silence {
	rule_id: number
	file: string
	kind: "level0" | "override"
	level: number
	description: string
	target_file: string | null
	target_level: number | null
	target_description: string | null
	new: boolean
}

export interface HighLevelRule {
	rule_id: number
	file: string
	level: number
	description: string
}

export interface ListCheck {
	path: string
	declared: boolean | null
	present: boolean | null
	rules: number[]
}

export interface PreviewPack {
	id: string
	title: string
	state: PackState
	prerequisites: PackPrerequisite[]
}

export interface Compatibility {
	version: string | null
	tested: string[]
	tested_here: boolean | null
	supported: boolean
	note: string
}

export interface DeployPreview {
	release_sequence: number
	bundle_sha256: string
	selection: DeploySelection
	packs: PreviewPack[]
	files: FilePlan[]
	writes: number
	deletes: number
	conflicts: RuleConflict[]
	parents: ParentProblem[]
	silences: Silence[]
	high_level: HighLevelRule[]
	level_counts: Record<string, number>
	lists: ListCheck[]
	compatibility: Compatibility
	clustered: boolean
	nodes: string[]
	blockers: string[]
	warnings: string[]
	can_deploy: boolean
	review_token: string
	read_at: string
}

export type DeploymentState = "running" | "succeeded" | "failed" | "rolled_back" | "rollback_failed" | "interrupted"

export interface DeploymentStep {
	name: string
	status: "running" | "done" | "failed" | "skipped"
	detail: string
	at: string
}

export interface DeploymentFile {
	dir: string
	name: string
	action: "write" | "delete"
	pack: string | null
	before_sha256: string | null
	after_sha256: string | null
}

export interface RollbackOutcome {
	ok: boolean
	detail: string
	restarted: boolean
	on_disk: { path: string; sha256: string | null; as_it_was: boolean }[]
}

export interface Deployment {
	id: string
	kind: "deploy" | "rollback"
	rollback_of: string | null
	state: DeploymentState
	message: string
	requested_by: string | null
	requested_by_id: number | null
	started_at: string
	finished_at: string | null
	heartbeat_at: string | null
	release_sequence: number | null
	release_commit: string | null
	bundle_sha256: string | null
	packs: string[]
	files: DeploymentFile[]
	steps: DeploymentStep[]
	nodes: string[]
	clustered: boolean
	load_messages: string[]
	/** logtest's warnings before the write (null: it couldn't run); a rollback of this deployment may bring them back */
	messages_before?: string[] | null
	log_warnings: string[]
	rollback: RollbackOutcome | null
	rolled_back_by: string | null
	can_roll_back: boolean
}

export interface DeploymentSummary {
	id: string
	kind: "deploy" | "rollback"
	rollback_of: string | null
	state: DeploymentState
	message: string
	requested_by: string | null
	started_at: string
	finished_at: string | null
	release_sequence: number | null
	packs: string[]
	writes: number
	deletes: number
	rolled_back_by: string | null
	can_roll_back: boolean
}

export interface DeployStarted {
	deployment_id: string
	message: string
}
