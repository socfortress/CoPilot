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
