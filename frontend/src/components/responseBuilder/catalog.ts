import type { Badge, BlockCategory, EgressView } from "./blockView"
import type { ShuffleField, ShuffleRunnerView, ShuffleStepKeyView, ShuffleStepView } from "./shuffle"
import type { CategoryLabelView, CategoryResolutionState, CategoryView } from "./shuffleCategories"
import type {
	ArtifactCatalogResponse,
	CatalogArtifact,
	CopilotActionCatalogResponse,
	CopilotActionItem,
	PlaybookApp,
	PlaybookBinding,
	PlaybookLibraryResponse,
	PlaybookNodeInputDef,
	PlaybookNodeType,
	PlaybookNodeTypesResponse,
	PlaybookOutputField,
	PlaybookSummary,
	ShuffleAction,
	ShuffleApp,
	ShuffleCatalogueResponse,
	ShuffleEnvironmentsResponse,
	ShuffleRisk,
	ShuffleStatusResponse,
	ShuffleWorkflow,
	ShuffleWorkflowsResponse
} from "@/types/playbooks.d"
import { categoryOf, egressOf, egressText, own, taintOf, VISIBLE_TO_CUSTOMER_TYPES } from "./blockView"
import { rbIcon } from "./icons"
import {
	blockTypeFor,
	encodeArguments,
	fieldDefaults,
	isOrgUnconfirmed,
	isOrgWithSuborgs,
	isShuffleAction,
	isShuffleDatastoreType,
	isShuffleType,
	isShuffleWorkflow,
	ORG_FAMILY_UNKNOWN,
	riskOfShuffleType,
	runnerViews,
	schemaFields,
	SHARED_ORG_STATUS,
	SHARED_ORG_SUBORGS,
	SHARED_ORG_TEXT,
	SHUFFLE_APP_ID,
	SHUFFLE_DATASTORE_TYPE,
	SHUFFLE_EGRESS_VIA,
	SHUFFLE_RISK_BADGE,
	shuffleCategoryEntryKey,
	shuffleEntryKey,
	shuffleRisk,
	shuffleRunsBlocked,
	shuffleWorkflowKey,
	stepsRisk,
	stepTotal,
	workflowStepKeys,
	workflowSteps,
	worstRisk
} from "./shuffle"
// The Apps & Actions catalogue (SOAR_BUILDER_DESIGN.md sections 4.1-4.4), as pure functions: no Vue, no
// I/O. It turns the four answers the builder loads (node types with their apps, the Velociraptor
// artifacts, the CoPilot Actions and the playbook library) into apps, groups and one entry per thing an
// analyst can add: every CoPilot Action, every artifact, each shell and quarantine action, every
// playbook and every other block. It also searches them, counts facets and lays out the browser's rows.
//
// Everything here returns full text: names and identifiers are never cut.
import {
	ACTIONS_NOT_LOADED,
	ANY_TOOL_CATEGORIES,
	categoryActionText,
	categoryAppId,
	categoryName,
	categoryRefBindings,
	categoryViews,
	isCategoryAppId,
	labelResolution,
	parseCategoryRef,
	parseLabelRef,
	unresolvedWording
} from "./shuffleCategories"
import { DATASTORE_GROUP } from "./shuffleDatastore"
import { FILES_GROUP, isShuffleFileType } from "./shuffleFiles"
import { rememberShuffleLabels, rememberShuffleWorkflowName } from "./shuffleLabels"
import { SINGUL_APP_ID, SINGUL_EXPLANATION } from "./shuffleLibrary"
import { isShuffleRunsType, RISK_UNCHECKED_TAG, RUNS_GROUP } from "./shuffleRuns"
import { hasHiddenChars, stripHidden } from "./untrustedText"

/** The drag payload's type: the entry key, nothing else. */
export const ENTRY_MIME = "application/x-copilot-rb-entry"
/** Above this many rows the browser switches to a virtual list. */
export const VIRTUAL_ROWS = 150
/** Node types whose app the frontend doesn't know land here, so nothing disappears. */
export const OTHER_APP_ID = "other"
/** Apps with this many entries or fewer start open. */
export const SMALL_APP = 3
/** Tokens this long also match at edit distance 1, at half weight. */
export const FUZZY_MIN = 5

export type CatalogRisk = "read" | "write" | "change" | "prompt" | "playbook"
export type CatalogOs = "Windows" | "Linux" | "macOS" | "Any"
export type SourceKey = "nodeTypes" | "artifacts" | "actions" | "library" | "shuffle"
/** The four answers loaded for everyone at once; Shuffle is per customer and loaded on demand (SH2). */
export type CoreSourceKey = Exclude<SourceKey, "shuffle">
/** `idle`: a source loaded on demand (Shuffle) that nothing has asked for yet. */
export type AppStatus = "ready" | "not_configured" | "simulated" | "unknown" | "degraded" | "loading" | "error" | "idle"

export const OS_ORDER: readonly CatalogOs[] = ["Windows", "Linux", "macOS", "Any"]
export const RISK_ORDER: readonly CatalogRisk[] = ["read", "write", "change", "prompt", "playbook"]

export const RISK_WORD: Readonly<Record<CatalogRisk, string>> = {
	read: "Read-only",
	write: "Writes to CoPilot",
	change: "Needs approval",
	prompt: "Asks analyst",
	playbook: "Runs a playbook"
}

/**
 * A risk's word in the context of one app: a Shuffle action writes to the customer's tools through Shuffle,
 * never to CoPilot, so "Writes to CoPilot" would misstate it there.
 */
export function riskWordFor(risk: CatalogRisk, appId?: string | null): string {
	if (risk === "write" && (appId === "shuffle" || isCategoryAppId(appId))) return "Writes via Shuffle"
	return RISK_WORD[risk]
}

/** The Respond rows' names, by the option they preset. */
export const RESPOND_NAMES: Readonly<Record<string, string>> = {
	"Windows.System.PowerShell": "Run PowerShell",
	"Windows.System.CmdShell": "Run cmd",
	"Linux.Sys.BashShell": "Run Bash",
	quarantine: "Quarantine host",
	remove_quarantine: "Release host"
}

/** The input an expanded block's entries preset, by block type. */
const RESPOND_INPUT: Readonly<Record<string, { input: string; group: string }>> = {
	velociraptor_command: { input: "shell", group: "Commands" },
	velociraptor_quarantine: { input: "action", group: "Isolation" }
}

/** Which answer an app's entries come from (an app without one of these reads node types only). */
const SOURCE_OF_TYPE: Readonly<Record<string, CoreSourceKey>> = {
	copilot_action: "actions",
	velociraptor_collect: "artifacts",
	subplaybook: "library"
}

// interim: until every backend sends `app` on node types and `apps[]` (D03); the backend's values win.
export const APP_OF_TYPE: Readonly<Record<string, string>> = {
	copilot_action: "copilot_actions",
	velociraptor_collect: "velociraptor",
	velociraptor_command: "velociraptor",
	velociraptor_quarantine: "velociraptor",
	virustotal_ioc: "virustotal",
	opencti_ioc: "opencti",
	socfortress_intel: "socfortress_ti",
	epss_cve: "epss",
	agent_vulnerabilities: "wazuh",
	agent_sca: "wazuh",
	agent_packages: "wazuh",
	event_search: "copilot",
	agent_info: "copilot",
	alert_details: "copilot",
	alert_comments: "copilot",
	host_cases: "copilot",
	alert_comment: "copilot",
	alert_status: "copilot",
	alert_tag: "copilot",
	case_from_alert: "copilot",
	alert_assign: "copilot",
	case_comment: "copilot",
	case_status: "copilot",
	alert_add_ioc: "copilot",
	subplaybook: "playbooks",
	// SB-26: "Read a Shuffle file" is the Shuffle app's (its own Files group: filesEntries)
	shuffle_file_read: "shuffle",
	decision: "utilities",
	extract: "utilities",
	format: "utilities",
	filter: "utilities",
	prompt: "utilities",
	join: "utilities",
	merge: "utilities",
	// SH2: the customer's Shuffle actions and workflows
	shuffle_action_read: "shuffle",
	shuffle_action_write: "shuffle",
	shuffle_action_change: "shuffle",
	shuffle_workflow: "shuffle",
	shuffle_workflow_read: "shuffle",
	shuffle_workflow_write: "shuffle",
	shuffle_workflow_change: "shuffle",
	// SB-5: the customer's Shuffle datastore
	shuffle_datastore_read: "shuffle",
	shuffle_datastore_write: "shuffle",
	shuffle_datastore_delete: "shuffle",
	// SB-6: the recent runs of one of the customer's Shuffle workflows
	shuffle_workflow_runs: "shuffle"
}

// interim: the apps an older backend (no `apps[]`) is shown with; their status is not known.
const INTERIM_APPS: readonly PlaybookApp[] = [
	["copilot_actions", "CoPilot Actions", "carbon:play-filled-alt"],
	["velociraptor", "Velociraptor", "carbon:data-collection"],
	["virustotal", "VirusTotal", "carbon:scan-alt"],
	["opencti", "OpenCTI", "carbon:network-3"],
	["socfortress_ti", "SOCFortress Threat Intel", "carbon:security"],
	["epss", "FIRST EPSS", "carbon:meter"],
	["wazuh", "Wazuh", "carbon:web-services-cluster"],
	["copilot", "CoPilot", "carbon:catalog"],
	["playbooks", "Playbooks", "carbon:flow"],
	["utilities", "Utilities", "carbon:function"]
].map(([id, label, icon]) => ({ id, label, icon, description: "", status: "unknown" as const }))

/** The Shuffle app's row when the backend's apps[] doesn't send one (SH2); the backend's row wins. */
export const SHUFFLE_APP: PlaybookApp = {
	id: SHUFFLE_APP_ID,
	label: "Shuffle",
	icon: "carbon:flow-connection",
	description: "Your customer's Shuffle apps and workflows, run through CoPilot's approval gate.",
	status: "ready"
}

const OTHER_APP: PlaybookApp = {
	id: OTHER_APP_ID,
	label: "Other",
	icon: "carbon:function",
	description: "Blocks this version of the builder doesn't group under an app yet.",
	status: "ready"
}

const ACTION_GROUP: Readonly<Record<string, string>> = { investigate: "Investigate", write: "Write back" }

/** How the groups of an app are ordered; anything not listed comes after, A to Z. */
const SEGMENT_RANK: Readonly<Record<string, number>> = {
	Collect: 0,
	Respond: 1,
	Investigate: 0,
	"Write back": 1,
	"Starter templates": 0,
	"Saved playbooks": 1,
	Windows: 0,
	Linux: 1,
	macOS: 2,
	Any: 3,
	Commands: 0,
	Isolation: 1,
	// Shuffle: the customer's workflows, their recent runs (SB-6), then its datastore (SB-5), before its apps' actions
	Workflows: 0,
	[RUNS_GROUP]: 0.5,
	[DATASTORE_GROUP]: 1,
	// SB-26: its files, after the datastore
	[FILES_GROUP]: 1.5
}

// --- types ------------------------------------------------------------------------------------------

export interface SourceState<T> {
	data: T | null
	loading: boolean
	/** The API's own message when the last read failed. */
	error: string | null
}

/** One customer's Shuffle answers (SH2): the status, then the catalogue and workflows when it is available. */
export interface ShuffleData {
	customer: string
	status: ShuffleStatusResponse
	catalogue: ShuffleCatalogueResponse | null
	workflows: ShuffleWorkflowsResponse | null
	/** The API's message when the catalogue (or the workflows) failed while the status answered. */
	catalogueError: string | null
	workflowsError: string | null
	/** SH4: the customer's Shuffle runners (absent from an older answer), and why they couldn't be listed. */
	environments?: ShuffleEnvironmentsResponse | null
	environmentsError?: string | null
}

export interface ShuffleSourceState extends SourceState<ShuffleData> {
	/** The customer whose Shuffle the playbook uses; null when none is known. */
	customer: string | null
	/** Whether this customer's Shuffle was asked for (an idle source is loaded when the app is opened). */
	requested: boolean
	/** Said on the app when the customer listed isn't the one a launch sends (resolveShuffleScope); null when it is. */
	note?: string | null
}

export interface CatalogSources {
	nodeTypes: SourceState<PlaybookNodeTypesResponse>
	artifacts: SourceState<ArtifactCatalogResponse>
	actions: SourceState<CopilotActionCatalogResponse>
	library: SourceState<PlaybookLibraryResponse>
	/** Per customer and on demand; absent reads as "no customer". */
	shuffle?: ShuffleSourceState
}

export interface CatalogParamView {
	name: string
	label: string
	required: boolean
	type: string | null
	default: string | null
	description: string | null
	enum: string[] | null
}

/** A Shuffle entry's own facts (SH2), every string as Shuffle sent it (untrusted). */
export interface ShuffleMeta {
	customer: string
	appId: string
	appName: string
	version: string | null
	categories: string[]
	credentialRequired: boolean
	credentials: { id: string; label: string }[]
	/** SH8: the customer's Shuffle page where an admin adds the app's credential, as Shuffle sent it (validated where shown). */
	credentialSetupUrl?: string | null
	/** The risk of the block it places (an action's own, or stronger when only a stronger type is offered). */
	risk: ShuffleRisk
	fields: ShuffleField[]
	steps?: number | null
	apps?: string[]
	triggers?: string[]
	/** SH4: a workflow's steps, each with its app, action and risk; [] when Shuffle didn't describe them. */
	stepsDetail?: ShuffleStepView[]
	/**
	 * SB-16: the key each step reads under in a run block's `step_results`, aligned by index with stepsDetail (null
	 * where the listing gave no usable key); [] from an older backend.
	 */
	stepKeys?: (ShuffleStepKeyView | null)[]
	/** SB-6: a workflow whose risk is a guess (an app of one of its steps couldn't be read: `risk_unchecked`). */
	riskUnchecked?: boolean
	/** SB-15: why the workflow's risk needs approval, each line the server's text (plain text, untrusted). */
	riskReasons?: string[]
	/** SBD-4: CoPilot's argument keys a workflow's steps send to an address, recipient, URL or header (`dest_keys`; untrusted). */
	destKeys?: string[]
	/** SBD-4: a step sends the whole argument to such a destination (`whole_argument_to_destination`). */
	wholeArgumentToDestination?: boolean
	/**
	 * RB-17D: an action's inputs that say where a request goes or who receives it (`destination_inputs`, names only): a
	 * read or write block refuses fetched data bound to `arg.<name>` for them. Absent on workflows and categories.
	 */
	destinationInputs?: string[]
}

/** SH10: an "any tool" action's facts: its category, its label and what it resolves to for the customer now. */
export interface ShuffleCategoryMeta {
	key: string
	display: string
	/** "Any EDR". */
	name: string
	label: string
	norm: string
	/** A label the chosen app's own actions carry, not one of Shuffle's for the category. */
	extra: boolean
	state: CategoryResolutionState
	/** "Resolves now to CrowdStrike › contain_host", or why it doesn't. */
	resolution: string
	/** "CrowdStrike › contain_host" (what follows "Resolves to"); null unless resolved. */
	target: string | null
	/** The chosen app's name; null when none is chosen. */
	appName: string | null
	/** The action it resolves to now; null unless resolved. */
	action: string | null
}

export interface EntryMeta {
	kind: "action" | "artifact" | "respond" | "playbook" | "block" | "shuffle" | "shuffle_workflow" | "shuffle_category"
	analystAllowed?: boolean | null
	version?: string | null
	lastUpdated?: string | null
	scriptName?: string | null
	repoUrl?: string | null
	tags?: string[]
	blockCount?: number
	author?: string | null
	isTemplate?: boolean
	suggested?: boolean
	/** The option a Respond row presets, as the backend labels it. */
	optionLabel?: string | null
	/** Sorts before the name within a group: the backend's own option order for Respond rows. */
	rank?: number
	/** An artifact's own category (System, Network…), as Velociraptor files it; null when it has none. */
	category?: string | null
	/** A Shuffle action's or workflow's facts (SH2). */
	shuffle?: ShuffleMeta
	/** SH10: an "any tool" action's category, label and resolution. */
	shuffleCategory?: ShuffleCategoryMeta
}

/** One output datapath of an entry's block: the typed row (D13), or a bare `output_fields` path. */
export interface CatalogOutput {
	path: string
	/** string, number, boolean, object or list; null when the backend sent only the path. */
	type: string | null
	contains: string[]
	description: string
	/** A list's item fields (one item's field is `<list>.<n>.<field>`). */
	itemFields: string[]
	optional: boolean
	/** Whether this row comes from the typed table (`outputs`) rather than the bare `output_fields`. */
	declared: boolean
}

export interface EntryPreset {
	bindings: Record<string, PlaybookBinding>
	params: Record<string, string>
}

/** Normalised (NFKC, hidden characters removed, lower case) text the search reads. */
export interface SearchIndex {
	title: string
	titleWords: string[]
	ident: string
	identSegs: string[]
	appWords: string[]
	paramWords: string[]
	tags: string[]
	descWords: string[]
}

export interface CatalogEntry {
	/** Stable: `copilot-actions:<name>`, `velociraptor:collect:<artifact>`, `playbooks:<id>`, `node:<type>`. */
	key: string
	appId: string
	groupPath: string[]
	displayName: string
	/** What really runs: the action or artifact name, the shell, the playbook id or the block type. */
	identifier: string
	description: string
	risk: CatalogRisk
	os: CatalogOs
	untrusted: boolean
	visibleToCustomer: boolean
	requiredRole: "analyst" | "admin_or_responder"
	/** The scopes the backend names for the block (`required_scopes`), as sent. */
	requiredScopes: string[]
	/** The output's taint: untrusted, propagate, trusted, or "other" when the backend doesn't say. */
	taint: string
	params: CatalogParamView[]
	inputs: PlaybookNodeInputDef[]
	outputs: CatalogOutput[]
	nodeType: string
	category: BlockCategory
	icon: string
	available: boolean
	unavailableReason: string | null
	/** What leaves CoPilot when the block runs (R08), or null when nothing does. */
	egress: EgressView | null
	hiddenChars: boolean
	meta: EntryMeta
	preset: EntryPreset
	index: SearchIndex
	/** Position in the catalogue (app order, then group, then name): the search's tie-break. */
	order: number
}

export interface CatalogApp {
	id: string
	label: string
	icon: string
	description: string
	status: AppStatus
	/** "Ready", "Not configured: <reason>", "Degraded: <reason>", "Couldn't load: <message>". */
	statusText: string
	/** Said beside the status: a stale inventory's reason, a failed refresh over good data. */
	notes: string[]
	/** The source a Retry reloads, when one failed. */
	retry: SourceKey | null
	/** SH4: a warning that stays beside the app while it holds (Shuffle refusing runs); placing still works. */
	warning?: string | null
	/** SH11: the status names no customer yet: the editor can offer to open Start · run inputs, where one is set. */
	needsCustomer?: boolean
	/**
	 * SB-1: this customer's Shuffle organization is shared with another customer and CoPilot won't use it: the server's
	 * fixed text (the Shuffle and "any tool" apps only). Said once, plainly; never a Retry asking for the same answer.
	 */
	sharedReason?: string | null
	entries: CatalogEntry[]
	/**
	 * SB-25D (the Shuffle app only): the apps the customer's Shuffle lists whose actions CoPilot didn't read
	 * (`actions_unread`), each said once in the app's list as "Actions not loaded"; never an empty or failed list.
	 */
	unreadApps?: { appId: string; label: string }[]
	/** How many built-in templates have a block of this app; absent when the server doesn't say. */
	templateCount?: number
	/** Top-level groups with their counts, and their sub-groups'. */
	breakdown: { label: string; count: number; parts: { label: string; count: number }[] }[]
}

export interface CatalogModel {
	apps: CatalogApp[]
	entries: CatalogEntry[]
	byKey: Map<string, CatalogEntry>
}

export interface SearchHit {
	entry: CatalogEntry
	score: number
}

// --- small helpers ----------------------------------------------------------------------------------

const ACRONYMS = new Set(["IP", "DNS", "RDP", "SMB", "USB", "WMI", "LSASS", "MFT", "AV", "EDR", "URL", "SSH", "MFA", "UFW"])
const CAMEL = /(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])/g
const OS_PREFIX = /^(?:windows|linux|macos)[-_\s]+/i
const ACTION_SUFFIX = /[-_\s]+copilot[-_\s]+action$/i

/** An action name without its OS prefix and `-COPILOT-ACTION` suffix (each kept when removing it leaves nothing). */
export function actionCore(name: string): string {
	let core = name || ""
	let stripped = core.replace(OS_PREFIX, "")
	if (stripped.replace(/[\s\-_]/g, "")) core = stripped
	stripped = core.replace(ACTION_SUFFIX, "")
	if (stripped.replace(/[\s\-_]/g, "")) core = stripped
	return core
}

/**
 * `WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION` → "Firewall IP block": a copy of the backend's rule
 * (copilot_action_catalog.display_name), used only when the backend sends no `display_name`.
 */
export function actionDisplayName(name: string): string {
	const words = actionCore(name)
		.replace(CAMEL, " ")
		.split(/[-_\s]+/)
		.filter(Boolean)
	if (!words.length) return name
	return words
		.map((w, i) => {
			if (ACRONYMS.has(w.toUpperCase())) return w.toUpperCase()
			if (i === 0) return w.charAt(0).toUpperCase() + w.substring(1).toLowerCase()
			return w.toLowerCase()
		})
		.join(" ")
}

// --- auto-name slugs (section 3.5; D09 moves these to blockNames.ts unchanged) --------------------

/** A slug's longest form: block_names.py's BLOCK_NAME_MAX (50) minus the `_1` index. */
export const SLUG_MAX = 48

/** The slug of a block type whose name is not its own, by type (section 3.5). */
export const SLUG_OF_TYPE: Readonly<Record<string, string>> = {
	virustotal_ioc: "virustotal_reputation",
	opencti_ioc: "opencti_lookup",
	socfortress_intel: "socfortress_intel",
	epss_cve: "epss_score",
	agent_info: "host_details",
	agent_vulnerabilities: "host_vulnerabilities",
	agent_sca: "host_sca_posture",
	agent_packages: "host_software",
	alert_details: "alert_details",
	alert_comments: "read_alert_comments",
	host_cases: "host_case_history",
	event_search: "event_search",
	extract: "extract_indicator",
	merge: "merge_lists",
	decision: "decision",
	filter: "filter",
	format: "format",
	join: "join",
	prompt: "prompt",
	alert_comment: "comment_on_alert",
	alert_status: "set_alert_status",
	alert_tag: "tag_alert",
	alert_assign: "assign_alert",
	alert_add_ioc: "add_ioc",
	case_from_alert: "create_case",
	case_comment: "comment_on_case",
	case_status: "set_case_status"
}

/** The slug of a shell or quarantine option, by the option it presets. */
export const SLUG_OF_OPTION: Readonly<Record<string, string>> = {
	"Windows.System.PowerShell": "run_powershell",
	"Windows.System.CmdShell": "run_cmd",
	"Linux.Sys.BashShell": "run_bash",
	quarantine: "quarantine_host",
	remove_quarantine: "release_host"
}

/** Text as an ASCII snake_case slug: accents folded, camelCase split, anything else an underscore. */
export function snakeCase(v: unknown): string {
	return stripHidden(text(v))
		.normalize("NFKD")
		.replace(/[^\x20-\x7E]/g, "")
		.replace(CAMEL, "_")
		.replace(/[^A-Z0-9]+/gi, "_")
		.replace(/_+/g, "_")
		.replace(/^_|_$/g, "")
		.toLowerCase()
}

/** A block's auto-name slug for an entry (its first block is `<slug>_1`), at most SLUG_MAX characters. */
export function autoNameSlug(entry: Pick<CatalogEntry, "nodeType" | "identifier" | "displayName">): string {
	const typeSlug = own(SLUG_OF_TYPE, entry.nodeType) || snakeCase(entry.nodeType)
	let slug = ""
	if (entry.nodeType === "copilot_action") {
		slug = snakeCase(actionCore(entry.identifier))
	} else if (entry.nodeType === "velociraptor_collect") {
		const last = snakeCase(entry.identifier.split(".").pop() || "")
		slug = last ? `collect_${last}` : ""
	} else if (entry.nodeType === "velociraptor_command" || entry.nodeType === "velociraptor_quarantine") {
		slug = own(SLUG_OF_OPTION, entry.identifier) || ""
	} else if (entry.nodeType === "subplaybook") {
		const name = snakeCase(entry.displayName)
		slug = name ? `playbook_${name}` : ""
	} else if (isShuffleAction(entry.nodeType)) {
		// SH10: an "any tool" action is named after its label (`label:Isolate host` → isolate_host)
		slug = snakeCase(entry.identifier.replace(/^label:/, ""))
	} else if (isShuffleWorkflow(entry.nodeType)) {
		// named after the workflow, so two workflow blocks say which each runs
		const name = snakeCase(entry.displayName)
		slug = name ? `workflow_${name}` : "shuffle_workflow"
	} else {
		slug = typeSlug
	}
	if (!slug) slug = typeSlug || "block"
	return slug.substring(0, SLUG_MAX).replace(/_+$/, "") || "block" // rb-allow-slice: block names are at most 50 characters (domain/block_names.py)
}

/** A datapath as an analyst binds it: `<auto-name>_1:<path>`. */
export function exampleDatapath(entry: Pick<CatalogEntry, "nodeType" | "identifier" | "displayName">, path: string): string {
	return `${autoNameSlug(entry)}_1:${path}`
}

/** The interim apps' and Other's labels by id, for the block subtitle's "App" half (section 3.5). */
const APP_LABEL = new Map<string, string>([...INTERIM_APPS, SHUFFLE_APP, OTHER_APP].map(a => [a.id, a.label]))

/** A block's app label from its `app` id, else the app its type maps to, else "Other" (block subtitle). */
export function appLabelOf(def: Pick<PlaybookNodeType, "type"> & { app?: string | null }): string {
	const id = def.app || own(APP_OF_TYPE, def.type) || OTHER_APP_ID
	return APP_LABEL.get(id) ?? id
}

export function normalizeOs(v: unknown): CatalogOs {
	const s = typeof v === "string" ? v.toLowerCase() : ""
	if (s.startsWith("windows")) return "Windows"
	if (s.startsWith("linux")) return "Linux"
	if (s.startsWith("mac") || s.startsWith("darwin")) return "macOS"
	return "Any"
}

/** A new block's bindings: typed entities bound to the run input, a select's 24h or first option, else empty. */
export function defaultBindings(def: Pick<PlaybookNodeType, "inputs">): Record<string, PlaybookBinding> {
	const bindings: Record<string, PlaybookBinding> = {}
	for (const inp of def.inputs || []) {
		// An entity input with a fixed type pre-binds to that entity; a free one (decision value, comment
		// body) starts as a literal so the analyst can bind it to a node output or type a value.
		if (inp.kind === "entity") bindings[inp.name] = inp.entity_type ? { entity: inp.entity_type } : ""
		else if (inp.kind === "select") bindings[inp.name] = inp.options?.includes("24h") ? "24h" : (inp.options?.[0] ?? "")
		else bindings[inp.name] = ""
	}
	return bindings
}

function filled(params: Record<string, string>): [string, string][] {
	return Object.entries(params).filter(([, v]) => typeof v === "string" && v.trim() !== "")
}

/** A CoPilot Action's `parameters`: the flat JSON of the values set, or "" when none is. */
export function actionParamsJson(params: Record<string, string>): string {
	const set = filled(params)
	return set.length ? JSON.stringify(Object.fromEntries(set)) : ""
}

/** A Velociraptor collection's `parameters`: `{env: [{key, value}]}` of the values set, or "". */
export function veloParamsJson(params: Record<string, string>): string {
	const set = filled(params)
	return set.length ? JSON.stringify({ env: set.map(([key, value]) => ({ key, value })) }) : ""
}

/** A deep copy of an entry's preset: blocks never share binding objects. */
export function applyPreset(entry: Pick<CatalogEntry, "preset">): EntryPreset {
	return JSON.parse(JSON.stringify(entry.preset)) as EntryPreset
}

function text(v: unknown): string {
	return typeof v === "string" ? v : v === null || v === undefined ? "" : String(v)
}

/** Text as the search compares it: hidden characters removed, NFKC, lower case. */
export function normalizeText(v: unknown): string {
	return stripHidden(text(v)).normalize("NFKC").toLowerCase()
}

function words(v: unknown): string[] {
	return normalizeText(v)
		.split(/[^\p{L}\p{N}]+/u)
		.filter(Boolean)
}

/** An identifier's pieces: split at its separators and at camelCase, plus each separator-free piece whole. */
function identifierSegments(v: string): string[] {
	const raw = stripHidden(v)
	const pieces = raw.split(/[\s._\-/:\\]+/).filter(Boolean)
	const out = new Set<string>()
	for (const p of pieces) {
		out.add(normalizeText(p))
		for (const part of p.replace(CAMEL, " ").split(" ")) {
			if (part) out.add(normalizeText(part))
		}
	}
	return [...out]
}

function riskOf(def: PlaybookNodeType): CatalogRisk {
	const cat = categoryOf(def)
	if (cat === "change" || cat === "write" || cat === "prompt" || cat === "playbook") return cat
	return "read"
}

function compareSegments(a: string[], b: string[]): number {
	for (let i = 0; i < Math.max(a.length, b.length); i++) {
		const x = a[i]
		const y = b[i]
		if (x === y) continue
		if (x === undefined) return -1
		if (y === undefined) return 1
		const rx = own(SEGMENT_RANK, x) ?? 10
		const ry = own(SEGMENT_RANK, y) ?? 10
		if (rx !== ry) return rx - ry
		const c = x.localeCompare(y, undefined, { numeric: true, sensitivity: "base" })
		if (c) return c
	}
	return 0
}

function compareEntries(a: CatalogEntry, b: CatalogEntry): number {
	return (
		compareSegments(a.groupPath, b.groupPath) ||
		(a.meta.rank ?? 0) - (b.meta.rank ?? 0) ||
		a.displayName.localeCompare(b.displayName, undefined, { numeric: true, sensitivity: "base" }) ||
		a.identifier.localeCompare(b.identifier, undefined, { numeric: true }) ||
		(a.key < b.key ? -1 : a.key > b.key ? 1 : 0)
	)
}

// --- building the catalogue ---------------------------------------------------------------------------

interface EntryParts {
	key: string
	groupPath: string[]
	displayName: string
	identifier: string
	description: string
	os: CatalogOs
	params?: CatalogParamView[]
	meta: EntryMeta
	preset: EntryPreset
}

function stringList(v: unknown): string[] {
	return Array.isArray(v) ? v.map(String) : []
}

/**
 * A block's output datapaths: its typed table (`outputs`, D13) when the backend sends one, else the bare
 * `output_fields` paths (untyped). A block that outputs nothing to bind (join) has none.
 */
export function entryOutputs(def: Pick<PlaybookNodeType, "outputs" | "output_fields">): CatalogOutput[] {
	const typed = Array.isArray(def.outputs) ? def.outputs : []
	const rows = typed.filter((o): o is PlaybookOutputField => !!o && typeof o.path === "string" && o.path !== "")
	if (rows.length) {
		return rows.map(o => ({
			path: o.path,
			type: typeof o.type === "string" && o.type ? o.type : null,
			contains: stringList(o.contains),
			description: text(o.description),
			itemFields: stringList(o.item_fields),
			optional: o.optional === true,
			declared: true
		}))
	}
	return stringList(def.output_fields)
		.filter(Boolean)
		.map(path => ({ path, type: null, contains: [], description: "", itemFields: [], optional: false, declared: false }))
}

function makeEntry(def: PlaybookNodeType, appId: string, appLabel: string, parts: EntryParts): CatalogEntry {
	const params = parts.params ?? []
	const tags = parts.meta.tags ?? []
	const egress = egressOf(def)
	return {
		key: parts.key,
		appId,
		groupPath: parts.groupPath,
		displayName: parts.displayName,
		identifier: parts.identifier,
		description: parts.description,
		risk: riskOf(def),
		os: parts.os,
		untrusted: taintOf(def) === "untrusted",
		visibleToCustomer: VISIBLE_TO_CUSTOMER_TYPES.has(def.type),
		requiredRole: (def.required_scopes || []).includes("analyst") ? "analyst" : "admin_or_responder",
		requiredScopes: (def.required_scopes || []).map(String),
		taint: taintOf(def),
		params,
		inputs: def.inputs || [],
		outputs: entryOutputs(def),
		nodeType: def.type,
		category: categoryOf(def),
		icon: rbIcon(def.icon),
		available: def.available !== false,
		unavailableReason: def.available === false ? def.unavailable_reason || "Not available on this deployment" : null,
		egress,
		hiddenChars:
			hasHiddenChars(parts.displayName) ||
			hasHiddenChars(parts.identifier) ||
			hasHiddenChars(parts.description) ||
			(egress?.to ?? []).some(d => hasHiddenChars(d)),
		meta: parts.meta,
		preset: parts.preset,
		index: {
			title: normalizeText(parts.displayName),
			titleWords: words(parts.displayName),
			ident: normalizeText(parts.identifier),
			identSegs: identifierSegments(parts.identifier),
			appWords: words(appLabel),
			paramWords: [
				...new Set(params.flatMap(p => [normalizeText(p.name), ...identifierSegments(p.name), ...words(p.label)]))
			].filter(Boolean),
			tags: tags.map(normalizeText).filter(Boolean),
			descWords: words(parts.description)
		},
		order: 0
	}
}

function actionParamViews(a: Pick<CopilotActionItem, "parameters">): CatalogParamView[] {
	return (a.parameters || []).map(p => ({
		name: text(p.name),
		label: text(p.label) || text(p.name),
		required: !!p.required,
		type: p.type ?? null,
		default: p.default === null || p.default === undefined ? null : String(p.default),
		description: p.description ?? null,
		enum: Array.isArray(p.enum) ? p.enum.map(String) : null
	}))
}

/**
 * A CoPilot Action's parameter defaults (each non-empty `default`, as text): what a new block for it starts
 * with, from Apps & Actions or the inspector's picker alike.
 */
export function actionDefaultParams(a: Pick<CopilotActionItem, "parameters"> | null | undefined): Record<string, string> {
	const defaults: Record<string, string> = {}
	if (!a) return defaults
	for (const p of actionParamViews(a)) {
		if (p.name && p.default !== null && p.default !== "") defaults[p.name] = p.default
	}
	return defaults
}

function actionEntry(def: PlaybookNodeType, appId: string, appLabel: string, a: CopilotActionItem): CatalogEntry {
	const os = normalizeOs(a.technology)
	const params = actionParamViews(a)
	const defaults = actionDefaultParams(a)
	const bindings = defaultBindings(def)
	bindings.action_name = a.name
	bindings.parameters = actionParamsJson(defaults)
	return makeEntry(def, appId, appLabel, {
		key: `copilot-actions:${a.name}`,
		groupPath: [os === "Any" ? text(a.technology) || "Other" : os],
		displayName: (a.display_name || "").trim() ? text(a.display_name) : actionDisplayName(a.name),
		identifier: a.name,
		description: text(a.description),
		os,
		params,
		meta: {
			kind: "action",
			version: a.version ?? null,
			lastUpdated: a.last_updated ?? null,
			scriptName: a.script_name ?? null,
			repoUrl: a.repo_url ?? null,
			tags: (a.tags || []).map(String)
		},
		preset: { bindings, params: defaults }
	})
}

function artifactEntry(def: PlaybookNodeType, appId: string, appLabel: string, a: CatalogArtifact): CatalogEntry {
	const os = normalizeOs(a.os)
	const params: CatalogParamView[] = (a.parameters || []).map(p => ({
		name: text(p.name),
		label: text(p.label) || text(p.name),
		required: false,
		type: p.type ?? null,
		default: p.default === null || p.default === undefined ? null : String(p.default),
		description: p.description ?? null,
		enum: null
	}))
	const bindings = defaultBindings(def)
	bindings.artifact_name = a.name
	return makeEntry(def, appId, appLabel, {
		key: `velociraptor:collect:${a.name}`,
		groupPath: ["Collect", os, text(a.category) || "Other"],
		displayName: text(a.label) || a.name,
		identifier: a.name,
		description: text(a.description),
		os,
		params,
		meta: { kind: "artifact", analystAllowed: a.analyst_allowed ?? null, category: text(a.category) || null },
		preset: { bindings, params: {} }
	})
}

function genericEntry(def: PlaybookNodeType, appId: string, appLabel: string, groupPath: string[]): CatalogEntry {
	return makeEntry(def, appId, appLabel, {
		key: `node:${def.type}`,
		groupPath,
		displayName: text(def.label) || def.type,
		identifier: def.type,
		description: text(def.description),
		os: "Any",
		meta: { kind: "block" },
		preset: { bindings: defaultBindings(def), params: {} }
	})
}

function respondEntries(def: PlaybookNodeType, appId: string, appLabel: string): CatalogEntry[] {
	const spec = own(RESPOND_INPUT, def.type)
	const inp = spec && (def.inputs || []).find(i => i.name === spec.input)
	const options = inp?.options || []
	if (!spec || !inp || !options.length) return [genericEntry(def, appId, appLabel, ["Respond"])]
	return options.map((option, rank) => {
		const label = own(inp.option_labels || {}, option) || null
		const bindings = defaultBindings(def)
		bindings[spec.input] = option
		return makeEntry(def, appId, appLabel, {
			key: `velociraptor:${def.type === "velociraptor_command" ? "command" : "quarantine"}:${option}`,
			groupPath: ["Respond", spec.group],
			displayName: own(RESPOND_NAMES, option) || (label ? `Run ${label}` : option),
			identifier: option,
			description: label ? `${label}. ${def.description}` : def.description,
			os: def.type === "velociraptor_command" ? normalizeOs(option) : "Any",
			meta: { kind: "respond", optionLabel: label, rank },
			preset: { bindings, params: {} }
		})
	})
}

function playbookEntry(def: PlaybookNodeType, appId: string, appLabel: string, p: PlaybookSummary): CatalogEntry {
	const bindings = defaultBindings(def)
	bindings.playbook = p.id
	return makeEntry(def, appId, appLabel, {
		key: `playbooks:${p.id}`,
		groupPath: [p.is_template ? "Starter templates" : "Saved playbooks"],
		displayName: text(p.name) || p.id,
		identifier: p.id,
		description: text(p.description),
		os: "Any",
		meta: {
			kind: "playbook",
			tags: (p.tags || []).map(String),
			blockCount: p.node_count,
			author: p.created_by ?? null,
			isTemplate: !!p.is_template,
			suggested: !!p.suggested
		},
		preset: { bindings, params: {} }
	})
}

// --- Shuffle (SH2): the customer's apps' actions and workflows as entries ----------------------------

const SHUFFLE_CATEGORY: Readonly<Record<ShuffleRisk, BlockCategory>> = { read: "investigate", write: "write", change: "change" }

function hasInput(def: PlaybookNodeType, name: string): boolean {
	return (def.inputs || []).some(i => i.name === name)
}

/** Sets a preset binding only for an input the block type declares (the server refuses an unknown input). */
function presetInput(def: PlaybookNodeType, bindings: Record<string, PlaybookBinding>, name: string, value: PlaybookBinding): void {
	if (hasInput(def, name)) bindings[name] = value
}

function textList(v: unknown): string[] {
	return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string" && x.trim() !== "") : []
}

/**
 * The fields every Shuffle entry overrides on makeEntry's: risk, family, the egress via Shuffle, untrusted output.
 * `to` null: the data goes to Shuffle itself (a workflow naming no app), so there is no "via".
 */
function shuffleOverrides(entry: CatalogEntry, def: PlaybookNodeType, risk: ShuffleRisk, to: string | null, extraText: string[]): CatalogEntry {
	entry.risk = risk
	entry.category = SHUFFLE_CATEGORY[risk]
	// what a Shuffle action or workflow answers is the third party's own data: untrusted, whatever the type says
	entry.untrusted = true
	entry.taint = "untrusted"
	entry.egress = to === null ? { what: "data", to: [SHUFFLE_EGRESS_VIA] } : { what: "data", to: [to.trim() ? to : "an unnamed service"], via: SHUFFLE_EGRESS_VIA }
	entry.available = def.available !== false
	entry.hiddenChars = entry.hiddenChars || [to ?? "", ...extraText].some(t => hasHiddenChars(t))
	return entry
}

/** The risk of the block a type places: its own, or for the generic workflow type the workflow's. */
function placedRisk(type: string, risk: ShuffleRisk): ShuffleRisk {
	return riskOfShuffleType(type) ?? risk
}

function shuffleActionEntry(
	defs: ReadonlyMap<string, PlaybookNodeType>,
	app: ShuffleApp,
	action: ShuffleAction,
	customer: string
): CatalogEntry | null {
	const name = text(action.name)
	const appId = text(app.app_id)
	if (!name || !appId) return null
	const ownRisk = shuffleRisk(action.risk, action.hints)
	const type = blockTypeFor("action", ownRisk, new Set(defs.keys()), action.block_type)
	const def = type ? defs.get(type) : undefined
	if (!type || !def) return null
	const risk = placedRisk(type, ownRisk)
	const appName = text(app.name) || appId
	const fields = schemaFields(action.input_schema)
	const defaults = fieldDefaults(fields)
	const credentials = (Array.isArray(app.credentials) ? app.credentials : [])
		.filter(c => !!c && typeof c.id === "string" && c.id !== "")
		.map(c => ({ id: c.id, label: text(c.label) || c.id }))
	rememberShuffleLabels(customer, appId, appName, credentials)
	const categories = textList(app.categories)
	const version = text(app.version) || null
	const bindings = defaultBindings(def)
	presetInput(def, bindings, "app_id", appId)
	presetInput(def, bindings, "action", name)
	presetInput(def, bindings, "credential_id", credentials.length === 1 ? credentials[0].id : "")
	presetInput(def, bindings, "arguments", encodeArguments(defaults, fields))
	const entry = makeEntry(def, SHUFFLE_APP_ID, `${appName} Shuffle`, {
		key: shuffleEntryKey(customer, appId, name),
		groupPath: [appName],
		displayName: text(action.title).trim() ? text(action.title) : name,
		identifier: name,
		description: text(action.description),
		os: "Any",
		params: fields.map(f => ({
			name: f.name,
			label: f.label,
			required: f.required,
			type: f.type,
			default: f.default,
			description: f.description,
			enum: f.enum
		})),
		meta: {
			kind: "shuffle",
			version,
			tags: categories,
			shuffle: {
				customer,
				appId,
				appName,
				version,
				categories,
				credentialRequired: app.credential_required === true,
				credentials,
				credentialSetupUrl: text(app.credential_setup_url) || null,
				risk,
				fields,
				destinationInputs: textList(action.destination_inputs)
			}
		},
		preset: { bindings, params: defaults }
	})
	return shuffleOverrides(entry, def, risk, appName, [appName, ...categories])
}

function shuffleWorkflowEntry(defs: ReadonlyMap<string, PlaybookNodeType>, wf: ShuffleWorkflow, customer: string): CatalogEntry | null {
	const id = text(wf.id)
	if (!id) return null
	// SB-6: a "Recent runs" block's card names the workflow it lists, whatever block type the workflow itself needs
	rememberShuffleWorkflowName(customer, id, text(wf.name))
	// SH4: the workflow's risk is never weaker than its worst listed step (fail closed: a missing or stale `risk`
	// can't badge, or place, a read block next to a step that changes data)
	const stepsDetail = workflowSteps(wf.steps_detail)
	const ownRisk = worstRisk(shuffleRisk(wf.risk), stepsRisk(stepsDetail))
	const type = blockTypeFor("workflow", ownRisk, new Set(defs.keys()), wf.block_type)
	const def = type ? defs.get(type) : undefined
	if (!type || !def) return null
	const risk = placedRisk(type, ownRisk)
	const apps = textList(wf.apps)
	const triggers = textList(wf.triggers)
	const steps = stepTotal(wf.steps) ?? (stepsDetail.length ? stepsDetail.length : null)
	const bindings = defaultBindings(def)
	presetInput(def, bindings, "workflow_id", id)
	presetInput(def, bindings, "execution_argument", "")
	const entry = makeEntry(def, SHUFFLE_APP_ID, "Shuffle workflow", {
		key: shuffleWorkflowKey(customer, id),
		groupPath: ["Workflows"],
		displayName: text(wf.name).trim() ? text(wf.name) : id,
		identifier: id,
		description: text(wf.description),
		os: "Any",
		meta: {
			kind: "shuffle_workflow",
			tags: [...apps, ...triggers],
			shuffle: {
				customer,
				appId: SHUFFLE_APP_ID,
				appName: "Shuffle",
				version: null,
				categories: [],
				credentialRequired: false,
				credentials: [],
				risk,
				fields: [],
				steps,
				apps,
				triggers,
				stepsDetail,
				stepKeys: workflowStepKeys(wf.step_keys),
				riskUnchecked: wf.risk_unchecked === true,
				riskReasons: textList(wf.risk_reasons),
				destKeys: textList(wf.dest_keys),
				wholeArgumentToDestination: wf.whole_argument_to_destination === true
			}
		},
		preset: { bindings, params: {} }
	})
	const stepText = stepsDetail.flatMap(s => [s.label, s.app ?? "", s.action ?? ""])
	return shuffleOverrides(entry, def, risk, apps.length ? apps.join(", ") : null, [...apps, ...triggers, ...stepText])
}

/** Every entry the customer's Shuffle gives, for the block types the registry offers; [] until it has answered. */
export function shuffleEntries(defs: readonly PlaybookNodeType[], state: ShuffleSourceState | undefined): CatalogEntry[] {
	const data = state?.data
	if (!state?.customer || !data || data.customer !== state.customer || data.status?.available !== true) return []
	const byType = new Map(defs.filter(d => isShuffleType(d.type)).map(d => [d.type, d]))
	const out: CatalogEntry[] = []
	const apps: unknown[] = Array.isArray(data.catalogue?.apps) ? data.catalogue.apps : []
	for (const app of apps) {
		if (!app || typeof app !== "object") continue
		const a = app as ShuffleApp
		// SB-25D: an app whose actions weren't read has no entry, but a block placed on it still shows the app's name
		if (a.actions_unread === true && text(a.app_id)) {
			const credentials = (Array.isArray(a.credentials) ? a.credentials : [])
				.filter(c => !!c && typeof c.id === "string" && c.id !== "")
				.map(c => ({ id: c.id, label: text(c.label) || c.id }))
			rememberShuffleLabels(data.customer, text(a.app_id), text(a.name) || text(a.app_id), credentials)
		}
		const actions: unknown[] = Array.isArray(a.actions) ? a.actions : []
		for (const action of actions) {
			if (!action || typeof action !== "object") continue
			const e = shuffleActionEntry(byType, a, action as ShuffleAction, data.customer)
			if (e) out.push(e)
		}
	}
	const workflows: unknown[] = Array.isArray(data.workflows?.workflows) ? data.workflows.workflows : []
	for (const wf of workflows) {
		if (!wf || typeof wf !== "object") continue
		const e = shuffleWorkflowEntry(byType, wf as ShuffleWorkflow, data.customer)
		if (e) out.push(e)
	}
	return out
}

/** SB-5: the datastore blocks in the order their group lists them: read, write, delete. */
const DATASTORE_ORDER: readonly string[] = [SHUFFLE_DATASTORE_TYPE.read, SHUFFLE_DATASTORE_TYPE.write, SHUFFLE_DATASTORE_TYPE.delete]
/** SB-5: what the datastore entries are also found by ("key value" matches both words). */
const DATASTORE_TAGS: readonly string[] = ["datastore", "cache", "key", "value"]

/**
 * SB-5: the Shuffle datastore blocks as entries of the Shuffle app, in a Datastore group of their own (read, write,
 * delete). Plain blocks (no Shuffle action or workflow behind them), so never part of shuffleEntries. When this
 * customer's Shuffle answered, they follow it: a shared organization refuses them (the datastore is the org's own
 * data, so even one CoPilot still uses for apps), and an unavailable Shuffle says why; with no customer, or while it
 * loads, they stay available (the server rings the block at Validate and launch).
 */
/**
 * SB-14D: why a shared organization's datastore blocks aren't offered, as the server's Validate refuses them. A refused
 * org says the server's text; a usable one (PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG) says SHARED_ORG_TEXT, except SB-14's two
 * cases: an org only treated as shared because Shuffle couldn't confirm it has no sub-organizations is refused with
 * ORG_FAMILY_UNKNOWN (retryable), and an org with sub-organizations with SHARED_ORG_SUBORGS (its own remedy: map the
 * customer to a sub-organization).
 */
function datastoreSharedText(shared: ShuffleSharedView): string {
	if (!shared.usable) return shared.text
	if (isOrgUnconfirmed(shared.text)) return ORG_FAMILY_UNKNOWN
	return isOrgWithSuborgs(shared.text) ? SHARED_ORG_SUBORGS : SHARED_ORG_TEXT
}

export function datastoreEntries(defs: readonly PlaybookNodeType[], state: ShuffleSourceState | undefined): CatalogEntry[] {
	let unavailable: string | null = null
	const data = state?.data
	if (state?.customer && data && data.customer === state.customer) {
		const shared = shuffleShared(state)
		if (shared) unavailable = datastoreSharedText(shared)
		else if (data.status?.available !== true) unavailable = text(data.status?.reason).trim() || "Shuffle can't be used for this customer"
	}
	return defs
		.filter(d => isShuffleDatastoreType(d.type))
		.sort((a, b) => DATASTORE_ORDER.indexOf(a.type) - DATASTORE_ORDER.indexOf(b.type))
		.map(def => {
			const entry = makeEntry(def, SHUFFLE_APP_ID, "Shuffle", {
				key: `node:${def.type}`,
				groupPath: [DATASTORE_GROUP],
				displayName: text(def.label) || def.type,
				identifier: def.type,
				description: text(def.description),
				os: "Any",
				meta: { kind: "block", rank: DATASTORE_ORDER.indexOf(def.type), tags: [...DATASTORE_TAGS] },
				preset: { bindings: defaultBindings(def), params: {} }
			})
			if (unavailable && entry.available) {
				entry.available = false
				entry.unavailableReason = unavailable
			}
			return entry
		})
}

/** SB-6: what the "Recent runs" entry is also found by. */
const RUNS_TAGS: readonly string[] = ["runs", "executions", "history", "recent", "workflow"]

/**
 * SB-6: "Recent runs of a Shuffle workflow" as an entry of the Shuffle app, in a Run history group of its own. A plain
 * block (it runs nothing and uses no app run), so never part of shuffleEntries; read-only, and no data leaves CoPilot.
 * Its workflow is picked in Configure (any of the customer's, whatever its risk); `limit` starts empty (5 runs), never
 * at its first option. When this customer's Shuffle answered, it follows it: a shared organization's workflows are
 * never listed or read (the server's text, whether CoPilot still uses the org for apps or not), and an unavailable
 * Shuffle says why; with no customer, or while it loads, it stays available (the server rings it at Validate).
 */
export function runsEntries(defs: readonly PlaybookNodeType[], state: ShuffleSourceState | undefined): CatalogEntry[] {
	let unavailable: string | null = null
	const data = state?.data
	if (state?.customer && data && data.customer === state.customer) {
		const shared = shuffleShared(state)
		if (shared) unavailable = shuffleWorkflowsShared(state) ?? (shared.usable ? SHARED_ORG_TEXT : shared.text)
		else if (data.status?.available !== true) unavailable = text(data.status?.reason).trim() || "Shuffle can't be used for this customer"
	}
	return defs
		.filter(d => isShuffleRunsType(d.type))
		.map(def => {
			const bindings = defaultBindings(def)
			// a select would start at its first option ("1"): empty is the server's default of 5 runs
			presetInput(def, bindings, "limit", "")
			presetInput(def, bindings, "workflow_id", "")
			const entry = makeEntry(def, SHUFFLE_APP_ID, "Shuffle", {
				key: `node:${def.type}`,
				groupPath: [RUNS_GROUP],
				displayName: text(def.label) || def.type,
				identifier: def.type,
				description: text(def.description),
				os: "Any",
				meta: { kind: "block", tags: [...RUNS_TAGS] },
				preset: { bindings, params: {} }
			})
			if (unavailable && entry.available) {
				entry.available = false
				entry.unavailableReason = unavailable
			}
			return entry
		})
}

/** SB-26: what the "Read a Shuffle file" entry is also found by. */
const FILES_TAGS: readonly string[] = ["file", "files", "report", "export", "download"]

/**
 * SB-26: "Read a Shuffle file" as an entry of the Shuffle app, in a Files group of its own. A plain block (it runs no
 * app in Shuffle), read only, its output untrusted, and nothing leaves CoPilot (no egress). Its file is picked in
 * Configure (the files browser) or typed; `file_id` starts empty. When this customer's Shuffle answered, it follows it
 * as the datastore blocks do: the server refuses a shared organization's files whatever PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG
 * says (datastoreSharedText's wording), and an unavailable Shuffle says why; with no customer, or while it loads, it
 * stays available (the server rings it at Validate).
 */
export function filesEntries(defs: readonly PlaybookNodeType[], state: ShuffleSourceState | undefined): CatalogEntry[] {
	let unavailable: string | null = null
	const data = state?.data
	if (state?.customer && data && data.customer === state.customer) {
		const shared = shuffleShared(state)
		if (shared) unavailable = datastoreSharedText(shared)
		else if (data.status?.available !== true) unavailable = text(data.status?.reason).trim() || "Shuffle can't be used for this customer"
	}
	return defs
		.filter(d => isShuffleFileType(d.type))
		.map(def => {
			const bindings = defaultBindings(def)
			presetInput(def, bindings, "file_id", "")
			const entry = makeEntry(def, SHUFFLE_APP_ID, "Shuffle", {
				key: `node:${def.type}`,
				groupPath: [FILES_GROUP],
				displayName: text(def.label) || def.type,
				identifier: def.type,
				description: text(def.description),
				os: "Any",
				meta: { kind: "block", tags: [...FILES_TAGS] },
				preset: { bindings, params: {} }
			})
			if (unavailable && entry.available) {
				entry.available = false
				entry.unavailableReason = unavailable
			}
			return entry
		})
}

/**
 * SH4: the current customer's Shuffle runners for the Runner picker (never another customer's), whether they were
 * listed, and why not.
 */
export function shuffleRunners(state: ShuffleSourceState | undefined): { views: ShuffleRunnerView[]; error: string | null; loaded: boolean } {
	const data = state?.data
	if (!state?.customer || !data || data.customer !== state.customer || data.status?.available !== true) {
		return { views: [], error: null, loaded: false }
	}
	const error = typeof data.environmentsError === "string" && data.environmentsError.trim() ? data.environmentsError : null
	const list = data.environments && typeof data.environments === "object" ? data.environments.environments : null
	return { views: runnerViews(list), error, loaded: Array.isArray(list) }
}

/**
 * SH6: the customer's Shuffle apps whose display name is exactly `name` (a `name:<App>` block's match; the same
 * name shuffleActionEntry shows: the app's name, else its id), their ids in catalogue order, and whether the catalogue
 * was read at all: an unloaded catalogue, another customer's or an unavailable Shuffle never reads as "missing".
 * Read from the answer itself, so an app offering no action this registry can place still counts as present.
 */
export function shuffleAppsNamed(state: ShuffleSourceState | undefined, name: string): { loaded: boolean; appIds: string[] } {
	const data = state?.data
	if (!state?.customer || !data || data.customer !== state.customer || data.status?.available !== true) {
		return { loaded: false, appIds: [] }
	}
	const apps: unknown[] | null = Array.isArray(data.catalogue?.apps) ? data.catalogue.apps : null
	if (!apps) return { loaded: false, appIds: [] }
	const appIds: string[] = []
	for (const app of apps) {
		if (!app || typeof app !== "object") continue
		const a = app as ShuffleApp
		const appId = text(a.app_id)
		if (!appId || appIds.includes(appId)) continue
		if ((text(a.name) || appId) === name) appIds.push(appId)
	}
	return { loaded: true, appIds }
}

/**
 * An app version as numbers, as the backend's `domain.shuffle.version_key` reads it (so "1.10.0" is newer than
 * "1.9.0"; no number at all sorts first): the digit runs of its first 64 characters, at most 8, each from its first 12
 * digits.
 */
export function shuffleVersionKey(version: unknown): number[] {
	const str = String(version ?? "").slice(0, 64) // rb-allow-slice: compared, never shown (the backend's bound)
	return (str.match(/\d+/g) ?? []).slice(0, 8).map(d => Number.parseInt(d.slice(0, 12), 10)) // rb-allow-slice: compared, never shown
}

/** Compares two version keys as Python compares tuples (a shorter key that is a prefix of the other is older). */
export function compareShuffleVersions(a: readonly number[], b: readonly number[]): number {
	for (let i = 0; i < Math.min(a.length, b.length); i++) {
		if (a[i] !== b[i]) return a[i] < b[i] ? -1 : 1
	}
	return a.length === b.length ? 0 : a.length < b.length ? -1 : 1
}

/**
 * The app a `name:<App>` reference resolves to, as the backend's `resolve_app_ref` decides it: the newest version among
 * the customer's apps of that exact name. Null when the catalogue isn't loaded, no app has the name, or two share the
 * newest version (the backend refuses that as ambiguous, never guessing).
 */
export function shuffleNewestNamed(state: ShuffleSourceState | undefined, name: string): string | null {
	const named = shuffleAppsNamed(state, name)
	if (!named.loaded || !named.appIds.length) return null
	const apps: unknown[] = Array.isArray(state?.data?.catalogue?.apps) ? state.data.catalogue.apps : []
	const versions = new Map<string, number[]>()
	for (const app of apps) {
		if (!app || typeof app !== "object") continue
		const a = app as ShuffleApp
		const id = text(a.app_id)
		if (id && named.appIds.includes(id) && !versions.has(id)) versions.set(id, shuffleVersionKey(a.version))
	}
	const ranked = named.appIds.map(id => ({ id, key: versions.get(id) ?? [] })).sort((x, y) => compareShuffleVersions(y.key, x.key))
	if (ranked.length > 1 && compareShuffleVersions(ranked[0].key, ranked[1].key) === 0) return null
	return ranked[0].id
}

/**
 * SB-25D: the customer's Shuffle apps whose actions CoPilot didn't read (`actions_unread`), each once by id, labelled
 * with the name shuffleActionEntry would show (its id when it has none, its version beside it only when another listed
 * app has the same name), sorted by label. [] for another customer's answer, an unavailable Shuffle or none read.
 */
export function shuffleUnreadApps(state: ShuffleSourceState | undefined): { appId: string; label: string }[] {
	const apps = availableShuffle(state)?.catalogue?.apps
	if (!Array.isArray(apps)) return []
	// how many different apps (by id) carry each display name: the same app listed twice is still one app
	const names = new Map<string, Set<string>>()
	const listed: ShuffleApp[] = []
	for (const app of apps) {
		if (!app || typeof app !== "object") continue
		const a = app as ShuffleApp
		const name = text(a.name) || text(a.app_id)
		if (!name) continue
		const ids = names.get(name) ?? new Set<string>()
		ids.add(text(a.app_id))
		names.set(name, ids)
		listed.push(a)
	}
	const out: { appId: string; label: string }[] = []
	for (const a of listed) {
		const appId = text(a.app_id)
		if (a.actions_unread !== true || !appId || out.some(u => u.appId === appId)) continue
		const name = text(a.name) || appId
		const version = text(a.version).trim()
		out.push({ appId, label: (names.get(name)?.size ?? 0) > 1 && version ? `${name} ${version}` : name })
	}
	return out.sort((x, y) => x.label.localeCompare(y.label, undefined, { numeric: true, sensitivity: "base" }))
}

/**
 * SH6: whether the current customer's workflow list was read (so an empty one really means "no workflows"), and the
 * API's message when it failed while the status answered. Never another customer's answer, never an unavailable one.
 */
export function shuffleWorkflowsListing(state: ShuffleSourceState | undefined): { loaded: boolean; error: string | null } {
	const data = state?.data
	if (!state?.customer || !data || data.customer !== state.customer || data.status?.available !== true) {
		return { loaded: false, error: null }
	}
	const error = typeof data.workflowsError === "string" && data.workflowsError.trim() ? data.workflowsError : null
	return { loaded: !error && Array.isArray(data.workflows?.workflows), error }
}

/** SH6: the customer's Shuffle workflow entries, in catalogue order; [] for no customer. */
export function shuffleWorkflowEntries(model: Pick<CatalogModel, "entries">, customer: string | null): CatalogEntry[] {
	if (!customer) return []
	return model.entries.filter(e => e.meta.kind === "shuffle_workflow" && e.meta.shuffle?.customer === customer)
}

/** SH11: where the customer whose Shuffle is read comes from. */
export const SHUFFLE_CUSTOMER_WHERE =
	"it comes from the customer code in Start · run inputs, or from a single customer chosen in the sidebar's customer filter"
/** SH11: the Shuffle app's status (and every "any tool" app's) while no customer is known, and where to set one. */
export const NO_SHUFFLE_CUSTOMER = `Pick a customer to see its Shuffle apps: ${SHUFFLE_CUSTOMER_WHERE}`

/** SB-1: what this customer's status says of a shared organization (fixed text only, never the org). */
export interface ShuffleSharedView {
	/** The server's fixed text (or the frontend's copy of it when the answer carries none). */
	text: string
	/**
	 * Whether CoPilot still uses the org (PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG: its apps run on Shuffle Cloud, its
	 * workflows are never listed); false when it is refused for this customer.
	 */
	usable: boolean
}

/**
 * SB-1: whether this customer's Shuffle organization is shared with another customer, as its status answer says
 * (`shared: true`); null for no customer, another customer's answer or an unshared org. The org is refused when the
 * status isn't available and its reason is the shared one (a shared org allowed by the server but failing for another
 * reason stays a plain failure). Pure.
 */
export function shuffleShared(state: ShuffleSourceState | undefined): ShuffleSharedView | null {
	const data = state?.data
	if (!state?.customer || !data || data.customer !== state.customer || data.status?.shared !== true) return null
	const sharedReason = text(data.status.shared_reason).trim()
	const reason = text(data.status.reason).trim()
	const refused = data.status.available !== true && (!sharedReason || !reason || reason === sharedReason)
	if (refused) return { text: sharedReason || reason || SHARED_ORG_TEXT, usable: false }
	return { text: sharedReason, usable: true }
}

/** The Shuffle app's status line: no customer, idle, loading, failed, unavailable (the server's reason), ready. */
export function shuffleAppState(
	state: ShuffleSourceState | undefined
): Pick<CatalogApp, "status" | "statusText" | "notes" | "retry" | "warning" | "needsCustomer" | "sharedReason"> {
	const notes: string[] = []
	let warning: string | null = null
	const done = (status: AppStatus, statusText: string, retry: SourceKey | null = null) => ({ status, statusText, notes, retry, warning })
	if (!state?.customer) return { ...done("not_configured", NO_SHUFFLE_CUSTOMER), needsCustomer: true }
	if (typeof state.note === "string" && state.note.trim()) notes.push(state.note)
	const data = state.data && state.data.customer === state.customer ? state.data : null
	if (!data) {
		if (state.loading) return done("loading", "Loading")
		if (state.error) return done("error", `Couldn't load: ${state.error}`, "shuffle")
		if (!state.requested) return done("idle", `Open to load ${state.customer}'s Shuffle apps`)
		return done("loading", "Loading")
	}
	if (state.error) notes.push(`Couldn't refresh: ${state.error}`)
	const retry: SourceKey | null = state.error ? "shuffle" : null
	// SB-1: a shared org is a setup matter, said once in the server's words; asking again gives the same answer
	const shared = shuffleShared(state)
	if (shared && !shared.usable) {
		notes.push(shared.text)
		return { ...done("not_configured", SHARED_ORG_STATUS, retry), sharedReason: shared.text }
	}
	if (data.status?.available !== true) {
		const reason =
			typeof data.status?.reason === "string" && data.status.reason.trim() ? data.status.reason : "Shuffle can't be used for this customer"
		// SB-14D: Shuffle couldn't say whether the org has sub-organizations: a retryable notice in the server's words,
		// never a setup matter
		if (isOrgUnconfirmed(reason)) return done("unknown", reason.trim(), "shuffle")
		// often passing (Shuffle unreachable, timed out, an org mapped since): always offer to ask again
		return done("not_configured", `Not available: ${reason}`, "shuffle")
	}
	notes.push(`Customer: ${state.customer}`)
	// SB-1 (PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG): what CoPilot still does with a shared org
	if (shared?.text) notes.push(shared.text)
	// SH4: Shuffle refusing runs is said as a warning; the runners failing to list is said only in the Runner picker
	warning = shuffleRunsBlocked(data.status)
	// what the catalogue left out, said rather than silently missing
	for (const app of Array.isArray(data.catalogue?.apps) ? data.catalogue.apps : []) {
		if (!app || typeof app !== "object") continue
		const name = text(app.name) || text(app.app_id)
		// SH8: Singul's actions run on whichever tool the customer has for their category: said once, on the app
		if (text(app.app_id) === SINGUL_APP_ID) notes.push(`${name}: ${SINGUL_EXPLANATION}`)
		if (app.actions_error === true) notes.push(`${name}: its actions couldn't be read just now`)
		const excluded = typeof app.excluded_actions === "number" && app.excluded_actions > 0 ? app.excluded_actions : 0
		if (excluded) {
			notes.push(`${name}: ${plural(excluded, "action", "actions")} not offered (they run code or need a secret input)`)
		}
	}
	// SB-25D: what the catalogue didn't read or list, as counts (each unread app says so in the app's own list)
	const cat = data.catalogue
	const flagged = (Array.isArray(cat?.apps) ? cat.apps : []).filter(a => !!a && typeof a === "object" && a.actions_unread === true).length
	const unread = typeof cat?.actions_unread_apps === "number" && cat.actions_unread_apps > 0 ? cat.actions_unread_apps : flagged
	if (unread > 0) {
		notes.push(`Actions not loaded for ${plural(unread, "app", "apps")}: this organization has more apps than CoPilot reads actions for`)
	}
	const left = typeof cat?.apps_left_out === "number" && cat.apps_left_out > 0 ? cat.apps_left_out : 0
	if (left > 0) notes.push(`${plural(left, "more app", "more apps")} not listed: this organization has more apps than CoPilot lists`)
	else if (cat?.truncated === true) notes.push("Some of this organization's apps aren't listed: it has more than CoPilot lists")
	const failed: string[] = []
	if (data.catalogueError) failed.push(`the apps couldn't be read: ${data.catalogueError}`)
	if (data.workflowsError) failed.push(`the workflows couldn't be read: ${data.workflowsError}`)
	if (failed.length) return done("degraded", `Degraded: ${failed.join("; ")}`, "shuffle")
	return done("ready", "Ready", retry)
}

// --- SH10: "any tool" category apps (SH7b): one app per tool category, one action per label -------------

/** The "Any tool" section's notice before this customer's Shuffle has been read. */
export function anyToolIdleText(customer: string | null): string {
	return `Each category's tool comes from ${customer ? `${customer}'s` : "the customer's"} Shuffle, which hasn't been read yet`
}

/** Said when this customer's per-category tool choices couldn't be read from Shuffle (or an older backend sent none). */
export const CATEGORIES_UNREAD = "The tool chosen for each category couldn't be read from Shuffle just now"

/** The customer's Shuffle answer, only when it is this customer's and Shuffle is available. */
function availableShuffle(state: ShuffleSourceState | undefined): ShuffleData | null {
	const data = state?.data
	if (!state?.customer || !data || data.customer !== state.customer || data.status?.available !== true) return null
	return data
}

/**
 * SB-1 (PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG): the server's text when this customer's workflows aren't listed because
 * the org is shared (an empty list that must never read as "no workflows"); null otherwise.
 */
export function shuffleWorkflowsShared(state: ShuffleSourceState | undefined): string | null {
	const workflows = availableShuffle(state)?.workflows
	if (!workflows || workflows.shared !== true) return null
	return text(workflows.message).trim() || shuffleShared(state)?.text || SHARED_ORG_TEXT
}

/** This customer's category views, or null when they can't be read (not loaded, failed, unavailable, older backend). */
export function shuffleCategoryViews(state: ShuffleSourceState | undefined): CategoryView[] | null {
	const cat = availableShuffle(state)?.catalogue
	if (!cat || cat.categories_unavailable === true || !Array.isArray(cat.categories)) return null
	const apps = Array.isArray(cat.apps) ? cat.apps : []
	// SB-25D: a chosen app whose actions weren't read because the org has too many apps is its own state (no Retry)
	return categoryViews(cat.categories).map(v => {
		if (!v.actionsUnavailable || !v.appId) return v
		const app = apps.find(a => !!a && typeof a === "object" && a.app_id === v.appId)
		return app?.actions_unread === true ? { ...v, actionsUnread: true } : v
	})
}

/**
 * A category app's status line: the Shuffle app's own while it isn't usable (no customer, idle, loading, failed,
 * unavailable); then whether this customer's Shuffle chose a tool for the category, activated it, and could list its
 * actions.
 */
export function categoryAppState(
	state: ShuffleSourceState | undefined,
	key: string
): Pick<CatalogApp, "status" | "statusText" | "notes" | "retry" | "warning" | "needsCustomer" | "sharedReason"> {
	const base = shuffleAppState(state)
	if (base.status !== "ready" && base.status !== "degraded") return base
	const notes: string[] = []
	if (typeof state?.note === "string" && state.note.trim()) notes.push(state.note)
	if (state?.error) notes.push(`Couldn't refresh: ${state.error}`)
	if (state?.customer) notes.push(`Customer: ${state.customer}`)
	const refresh: SourceKey | null = state?.error ? "shuffle" : null
	const done = (status: AppStatus, statusText: string, retry: SourceKey | null) => ({ status, statusText, notes, retry, warning: base.warning })
	const views = shuffleCategoryViews(state)
	if (!views) return done("unknown", `Status unknown: ${CATEGORIES_UNREAD}`, "shuffle")
	const view = views.find(v => v.key === key)
	if (!view) return done("unknown", "Status unknown: this customer's Shuffle doesn't list this category", refresh)
	const res = labelResolution(view, null)
	if (res.state === "unset" || res.state === "not_installed") return done("not_configured", res.text, refresh)
	if (res.state === "actions_unavailable") return done("degraded", `Degraded: ${res.text}`, "shuffle")
	// SB-25D: reading again gives the same answer, so no Retry
	if (res.state === "actions_unread") return done("not_configured", res.text, refresh)
	return done("ready", "Ready", refresh)
}

function categoryCredentials(app: ShuffleApp | undefined): { id: string; label: string }[] {
	return (Array.isArray(app?.credentials) ? app.credentials : [])
		.filter(c => !!c && typeof c.id === "string" && c.id !== "")
		.map(c => ({ id: c.id, label: text(c.label) || c.id }))
}

/** One label of a category as an action: placed with the category and label references, never a vendor's ids. */
function shuffleCategoryEntry(
	defs: ReadonlyMap<string, PlaybookNodeType>,
	view: CategoryView,
	l: CategoryLabelView,
	customer: string,
	appsById: ReadonlyMap<string, ShuffleApp>
): CatalogEntry | null {
	const res = labelResolution(view, l)
	const resolved = res.state === "resolved"
	// fail closed: a label that resolves to nothing (or to an action of unknown risk) places a block that needs approval
	const ownRisk: ShuffleRisk = resolved && l.risk ? shuffleRisk(l.risk) : "change"
	const type = blockTypeFor("action", ownRisk, new Set(defs.keys()), resolved ? l.blockType : null)
	const def = type ? defs.get(type) : undefined
	if (!type || !def) return null
	const risk = placedRisk(type, ownRisk)
	const chosen = view.appId && view.appInstalled ? appsById.get(view.appId) : undefined
	const credentials = categoryCredentials(chosen)
	const refs = categoryRefBindings(view.key, l.label)
	const bindings = defaultBindings(def)
	if (refs) {
		presetInput(def, bindings, "app_id", refs.app_id)
		presetInput(def, bindings, "action", refs.action)
	}
	// the backend picks the resolved app's only saved credential at launch: a picked one would tie the block to one tool
	presetInput(def, bindings, "credential_id", "")
	presetInput(def, bindings, "arguments", "{}")
	const appName = res.appName
	// the resolution and the unresolved note have lines of their own on the row and facts in the documentation
	const description = l.extra ? "Only this tool carries this label: another customer's tool may not." : ""
	const entry = makeEntry(def, categoryAppId(view.key), `${view.name} Shuffle`, {
		key: shuffleCategoryEntryKey(customer, view.key, l.norm),
		groupPath: [l.extra ? `${appName ?? "The chosen tool"}'s own labels` : "Shuffle labels"],
		displayName: categoryActionText(view.display, l.label),
		identifier: `label:${l.label}`,
		description,
		os: "Any",
		meta: {
			kind: "shuffle_category",
			// the chosen tool's name too, so a search for it finds its labels (the description no longer repeats it)
			tags: [view.display, l.label, ...(appName ? [appName] : [])],
			shuffleCategory: {
				key: view.key,
				display: view.display,
				name: view.name,
				label: l.label,
				norm: l.norm,
				extra: l.extra,
				state: res.state,
				resolution: res.text,
				target: res.target,
				appName,
				action: res.action
			},
			shuffle: {
				customer,
				appId: categoryAppId(view.key),
				appName: resolved && appName ? appName : view.name,
				version: null,
				categories: [view.display],
				credentialRequired: chosen?.credential_required === true,
				credentials,
				credentialSetupUrl: text(chosen?.credential_setup_url) || null,
				risk,
				fields: []
			}
		},
		preset: { bindings, params: {} }
	})
	// the bound value always goes on through Shuffle to the customer's tool, even while it isn't known which
	const to = resolved && appName ? appName : `this customer's ${view.display} tool`
	const out = shuffleOverrides(entry, def, risk, to, [appName ?? "", l.label, view.display])
	if (!refs) {
		out.available = false
		out.unavailableReason = "This label can't be named in a block"
	}
	return out
}

/**
 * The "any tool" apps, one per category CoPilot accepts (plus any other valid key the server lists), each with one
 * entry per label once this customer's Shuffle has answered; [] when the registry offers no Shuffle action type.
 */
export function categoryApps(shuffleDefs: readonly PlaybookNodeType[], state: ShuffleSourceState | undefined): CatalogApp[] {
	const byType = new Map(shuffleDefs.filter(d => isShuffleAction(d.type)).map(d => [d.type, d]))
	if (!byType.size) return []
	const views = shuffleCategoryViews(state)
	const data = availableShuffle(state)
	const appsById = new Map<string, ShuffleApp>()
	for (const a of Array.isArray(data?.catalogue?.apps) ? data.catalogue.apps : []) {
		if (a && typeof a === "object" && typeof a.app_id === "string" && a.app_id && !appsById.has(a.app_id)) appsById.set(a.app_id, a)
	}
	const rows: { key: string; display: string; icon: string }[] = [...ANY_TOOL_CATEGORIES]
	for (const v of views ?? []) {
		if (!rows.some(r => r.key === v.key)) rows.push({ key: v.key, display: v.display, icon: "carbon:function" })
	}
	return rows.map(r => {
		const view = views?.find(v => v.key === r.key) ?? null
		const usable = view && view.appId && view.appInstalled ? (view.appName ?? view.appId) : null
		const entries: CatalogEntry[] = []
		if (view && data) {
			for (const l of view.labels) {
				const e = shuffleCategoryEntry(byType, view, l, data.customer, appsById)
				if (e) entries.push(e)
			}
		}
		entries.sort(compareEntries)
		return {
			id: categoryAppId(r.key),
			label: categoryName(r.display),
			icon: rbIcon(r.icon),
			description: `Runs on the tool this customer's Shuffle chose for ${r.display}${usable ? `: ${usable}` : ""}`,
			...categoryAppState(state, r.key),
			entries,
			breakdown: breakdownOf(entries)
		}
	})
}

/**
 * The "any tool" entry a block's `category:` + `label:` references name for this customer; null when they don't parse
 * or the customer's catalogue lists no such label.
 */
export function categoryEntryFor(
	model: Pick<CatalogModel, "byKey">,
	customer: string | null,
	appValue: unknown,
	actionValue: unknown
): CatalogEntry | null {
	const key = parseCategoryRef(appValue)?.key
	const label = parseLabelRef(actionValue)
	if (!customer || !key || !label) return null
	const e = model.byKey.get(shuffleCategoryEntryKey(customer, key, label.norm))
	return e?.meta.kind === "shuffle_category" ? e : null
}

function actionTypeOf(def: PlaybookNodeType): string {
	if (def.action_type) return def.action_type
	const risk = riskOf(def)
	if (risk === "write") return "write"
	if (risk === "read" && (def.category === "enrichment" || def.category === "endpoint")) return "investigate"
	return def.category
}

/** Every entry one block type gives: one per action, artifact, option or playbook, else the block itself. */
function expand(def: PlaybookNodeType, appId: string, appLabel: string, src: CatalogSources, mixed: boolean): CatalogEntry[] {
	if (def.type === "copilot_action") {
		return (src.actions.data?.actions || []).map(a => actionEntry(def, appId, appLabel, a))
	}
	if (def.type === "velociraptor_collect") {
		return (src.artifacts.data?.artifacts || []).map(a => artifactEntry(def, appId, appLabel, a))
	}
	if (Object.hasOwn(RESPOND_INPUT, def.type)) return respondEntries(def, appId, appLabel)
	if (def.type === "subplaybook") {
		const lib = src.library.data
		return [...(lib?.templates || []), ...(lib?.playbooks || [])].map(p => playbookEntry(def, appId, appLabel, p))
	}
	const group = mixed ? own(ACTION_GROUP, actionTypeOf(def)) : undefined
	return [genericEntry(def, appId, appLabel, group ? [group] : [])]
}

/** An app's status line, from its `apps[]` row and the answer its entries come from (section 4.4). */
export function appState(
	app: PlaybookApp,
	source: CoreSourceKey,
	src: CatalogSources
): Pick<CatalogApp, "status" | "statusText" | "notes" | "retry"> {
	const notes: string[] = []
	const s = src[source]
	if (s.error && s.data) notes.push(`Couldn't refresh: ${s.error}`)
	const actions = source === "actions" ? src.actions.data : null
	if (actions?.status === "ok" && actions.status_reason) notes.push(actions.status_reason)
	// a failed refresh over good data still offers its Retry
	const done = (status: AppStatus, statusText: string, retry: SourceKey | null = s.error ? source : null) => ({
		status,
		statusText,
		notes,
		retry
	})

	// The answer the entries come from speaks first (loading, failed, inventory not configured, degraded,
	// simulated): an apps[] "unknown" (a connector check that threw) only stands in for "Ready".
	if (app.status === "not_configured") return done("not_configured", app.reason ? `Not configured: ${app.reason}` : "Not configured")
	if (!s.data && s.loading) return done("loading", "Loading")
	if (!s.data && s.error) return done("error", `Couldn't load: ${s.error}`, source)
	if (actions?.status === "not_configured") {
		return done("not_configured", actions.status_reason ? `Not configured: ${actions.status_reason}` : "Not configured")
	}
	if (actions?.status === "unavailable") {
		return done("error", `Couldn't load: ${actions.status_reason || "the CoPilot Actions inventory could not be read"}`, "actions")
	}
	const artifacts = source === "artifacts" ? src.artifacts.data : null
	if (artifacts?.degraded) return done("degraded", artifacts.degraded_reason ? `Degraded: ${artifacts.degraded_reason}` : "Degraded")
	if (artifacts?.source === "simulated") return done("simulated", "Simulated")
	if (app.status === "simulated") return done("simulated", "Simulated")
	if (app.status === "unknown") return done("unknown", app.reason ? `Status unknown: ${app.reason}` : "Status unknown")
	return done("ready", "Ready")
}

function breakdownOf(entries: CatalogEntry[]): CatalogApp["breakdown"] {
	const out: CatalogApp["breakdown"] = []
	for (const e of entries) {
		const top = e.groupPath[0]
		if (top === undefined) continue
		let row = out.find(r => r.label === top)
		if (!row) {
			row = { label: top, count: 0, parts: [] }
			out.push(row)
		}
		row.count++
		const sub = e.groupPath[1]
		if (sub === undefined) continue
		let part = row.parts.find(p => p.label === sub)
		if (!part) {
			part = { label: sub, count: 0 }
			row.parts.push(part)
		}
		part.count++
	}
	return out
}

/** "Collect 111 (Windows 75 · Linux 24 · macOS 12) · Respond 5 (Commands 3 · Isolation 2)". */
export function breakdownText(app: Pick<CatalogApp, "breakdown">): string {
	return app.breakdown
		.map(r => {
			const head = `${r.label} ${r.count.toLocaleString()}`
			return r.parts.length ? `${head} (${r.parts.map(p => `${p.label} ${p.count.toLocaleString()}`).join(" · ")})` : head
		})
		.join(" · ")
}

/** The whole catalogue from the four answers (any of them may still be loading or have failed). */
export function buildCatalog(src: CatalogSources): CatalogModel {
	const nt = src.nodeTypes.data
	if (!nt) return { apps: [], entries: [], byKey: new Map() }
	const allDefs = nt.node_types || []
	// SH2: Shuffle's block types are listed once per action and workflow of the customer's Shuffle, never as
	// plain blocks; the Shuffle app is shown only when the registry offers them.
	const shuffleDefs = allDefs.filter(d => isShuffleType(d.type))
	// SB-5: the datastore blocks are listed in the Shuffle app's own Datastore group, never as plain blocks grouped by
	// what they do (and never through the action / workflow builder above: isShuffleType leaves them out)
	const datastoreDefs = allDefs.filter(d => isShuffleDatastoreType(d.type))
	// SB-6: "Recent runs" is listed in the Shuffle app's own Run history group, like the datastore blocks
	const runsDefs = allDefs.filter(d => isShuffleRunsType(d.type))
	// SB-26: "Read a Shuffle file" in the Shuffle app's own Files group, like the datastore blocks
	const fileDefs = allDefs.filter(d => isShuffleFileType(d.type))
	const defs = allDefs.filter(
		d => !isShuffleType(d.type) && !isShuffleDatastoreType(d.type) && !isShuffleRunsType(d.type) && !isShuffleFileType(d.type)
	)
	const baseRows = nt.apps && nt.apps.length ? nt.apps : INTERIM_APPS
	let appRows: readonly PlaybookApp[] = baseRows
	if (!shuffleDefs.length && !datastoreDefs.length && !runsDefs.length && !fileDefs.length) appRows = baseRows.filter(a => a.id !== SHUFFLE_APP_ID)
	else if (!baseRows.some(a => a.id === SHUFFLE_APP_ID)) appRows = [...baseRows, SHUFFLE_APP]
	const known = new Set(appRows.map(a => a.id))
	const appOf = (def: PlaybookNodeType): string => {
		const id = def.app || own(APP_OF_TYPE, def.type)
		return id && known.has(id) ? id : OTHER_APP_ID
	}
	const label = new Map<string, string>([...appRows, OTHER_APP].map(a => [a.id, a.label]))

	// An app whose plain blocks both investigate and write back (CoPilot) groups them that way.
	const kinds = new Map<string, Set<string>>()
	for (const def of defs) {
		if (Object.hasOwn(SOURCE_OF_TYPE, def.type) || Object.hasOwn(RESPOND_INPUT, def.type)) continue
		const t = actionTypeOf(def)
		if (!own(ACTION_GROUP, t)) continue
		const appId = appOf(def)
		if (!kinds.has(appId)) kinds.set(appId, new Set())
		kinds.get(appId)?.add(t)
	}

	const perApp = new Map<string, CatalogEntry[]>()
	const sourceOf = new Map<string, CoreSourceKey>()
	for (const def of defs) {
		const appId = appOf(def)
		const appLabel = label.get(appId) ?? appId
		const list = perApp.get(appId) ?? []
		list.push(...expand(def, appId, appLabel, src, (kinds.get(appId)?.size ?? 0) > 1))
		perApp.set(appId, list)
		const sk = own(SOURCE_OF_TYPE, def.type)
		if (sk && !sourceOf.has(appId)) sourceOf.set(appId, sk)
	}
	if (shuffleDefs.length) perApp.set(SHUFFLE_APP_ID, [...(perApp.get(SHUFFLE_APP_ID) ?? []), ...shuffleEntries(shuffleDefs, src.shuffle)])
	if (datastoreDefs.length) perApp.set(SHUFFLE_APP_ID, [...(perApp.get(SHUFFLE_APP_ID) ?? []), ...datastoreEntries(datastoreDefs, src.shuffle)])
	if (runsDefs.length) perApp.set(SHUFFLE_APP_ID, [...(perApp.get(SHUFFLE_APP_ID) ?? []), ...runsEntries(runsDefs, src.shuffle)])
	if (fileDefs.length) perApp.set(SHUFFLE_APP_ID, [...(perApp.get(SHUFFLE_APP_ID) ?? []), ...filesEntries(fileDefs, src.shuffle)])

	const rows = perApp.has(OTHER_APP_ID) ? [...appRows, OTHER_APP] : [...appRows]
	const apps: CatalogApp[] = rows.map(a => {
		const entries = (perApp.get(a.id) ?? []).sort(compareEntries)
		return {
			id: a.id,
			label: a.label,
			icon: rbIcon(a.icon),
			description: a.description || "",
			...(a.id === SHUFFLE_APP_ID ? shuffleAppState(src.shuffle) : appState(a, sourceOf.get(a.id) ?? "nodeTypes", src)),
			...(a.id === SHUFFLE_APP_ID ? { unreadApps: shuffleUnreadApps(src.shuffle) } : {}),
			templateCount: a.template_count,
			entries,
			breakdown: breakdownOf(entries)
		}
	})
	// SH10: the "any tool" apps, right after the Shuffle app (whose customer and status they share)
	if (shuffleDefs.length) {
		const anyTool = categoryApps(shuffleDefs, src.shuffle).filter(c => !apps.some(a => a.id === c.id))
		const at = apps.findIndex(a => a.id === SHUFFLE_APP_ID)
		apps.splice(at >= 0 ? at + 1 : apps.length, 0, ...anyTool)
	}

	const entries: CatalogEntry[] = []
	const byKey = new Map<string, CatalogEntry>()
	for (const app of apps) {
		for (const e of app.entries) {
			let key = e.key
			for (let n = 2; byKey.has(key); n++) key = `${e.key}#${n}`
			e.key = key
			e.order = entries.length
			entries.push(e)
			byKey.set(key, e)
		}
	}
	return { apps, entries, byKey }
}

// --- search -----------------------------------------------------------------------------------------

/** The query's tokens: normalised, split on whitespace, each once. */
export function queryTokens(q: string): string[] {
	return [...new Set(normalizeText(q).split(/\s+/).filter(Boolean))]
}

/** Whether two strings are at most one insertion, deletion or substitution apart (linear time). */
export function withinOne(a: string, b: string): boolean {
	if (a === b) return true
	const la = a.length
	const lb = b.length
	if (Math.abs(la - lb) > 1) return false
	let i = 0
	while (i < la && i < lb && a[i] === b[i]) i++
	if (la === lb) return a.substring(i + 1) === b.substring(i + 1)
	if (la > lb) return a.substring(i + 1) === b.substring(i)
	return a.substring(i) === b.substring(i + 1)
}

/** A word within one edit of the token, whole or as a prefix of the token's length (or one longer). */
function fuzzyWord(t: string, w: string): boolean {
	if (withinOne(t, w)) return true
	if (w.length > t.length && withinOne(t, w.substring(0, t.length))) return true // rb-allow-slice: prefix compare
	return w.length > t.length + 1 && withinOne(t, w.substring(0, t.length + 1)) // rb-allow-slice: prefix compare
}

/** One token's best score over an entry's fields (section 4.3); 0 when it matches nothing. */
export function tokenScore(t: string, ix: SearchIndex): number {
	const starts = (list: string[]) => list.some(w => w.startsWith(t))
	if (ix.title.startsWith(t)) return 10
	if (starts(ix.titleWords)) return 8
	if (ix.ident.includes(t) || starts(ix.identSegs)) return 6
	if (starts(ix.appWords)) return 4
	if (starts(ix.paramWords) || starts(ix.tags)) return 3
	if (starts(ix.descWords)) return 2
	if (t.length < FUZZY_MIN) return 0
	const near = (list: string[]) => list.some(w => fuzzyWord(t, w))
	if (ix.titleWords.length && fuzzyWord(t, ix.titleWords[0])) return 5
	if (near(ix.titleWords)) return 4
	if (near(ix.identSegs)) return 3
	if (near(ix.appWords)) return 2
	if (near(ix.paramWords) || near(ix.tags)) return 1.5
	if (near(ix.descWords)) return 1
	return 0
}

/** Entries matching every token, best first (ties keep catalogue order); a blank query returns them all. */
export function searchCatalog(entries: readonly CatalogEntry[], q: string): SearchHit[] {
	const tokens = queryTokens(q)
	if (!tokens.length) return entries.map(entry => ({ entry, score: 0 }))
	const hits: SearchHit[] = []
	for (const entry of entries) {
		let score = 0
		let all = true
		for (const t of tokens) {
			const s = tokenScore(t, entry.index)
			if (!s) {
				all = false
				break
			}
			score += s
		}
		if (all) hits.push({ entry, score })
	}
	return hits.sort((a, b) => b.score - a.score || a.entry.order - b.entry.order)
}

// --- badges -----------------------------------------------------------------------------------------

function plural(n: number, one: string, many: string): string {
	return `${n.toLocaleString()} ${n === 1 ? one : many}`
}

/** A row's badges, each an icon and a word, in a fixed order (the OS badge is shown on its own). */
export function entryBadges(entry: CatalogEntry): Badge[] {
	const out: Badge[] = []
	const sh = entry.meta.shuffle
	if (sh) {
		out.push({ ...SHUFFLE_RISK_BADGE[sh.risk] })
		// SBD-4: a workflow whose risk is only a guess says so beside it (SB-6D's tag)
		if (entry.meta.kind === "shuffle_workflow" && sh.riskUnchecked) {
			out.push({ key: "risk-unchecked", icon: "carbon:warning-alt", word: RISK_UNCHECKED_TAG, tone: "warning" })
		}
	} else if (entry.risk === "change") {
		out.push({
			key: "approval",
			icon: "carbon:locked",
			word: entry.requiredRole === "analyst" ? "Needs approval" : "Needs approval · admin or responder",
			tone: "error"
		})
	} else if (entry.risk === "write") {
		// SB-5: a datastore write lands in the customer's Shuffle, never in CoPilot
		out.push({ key: "write", icon: "carbon:edit", word: riskWordFor("write", entry.appId), tone: "primary" })
	} else if (entry.risk === "prompt") {
		out.push({ key: "prompt", icon: "carbon:help", word: "Asks analyst", tone: "warning" })
	} else if (entry.risk === "playbook") {
		out.push({ key: "playbook", icon: "carbon:flow", word: "Runs its blocks · approvals still apply", tone: "muted" })
	} else {
		out.push({ key: "read", icon: "carbon:view", word: "Read-only", tone: "success" })
	}
	if (entry.visibleToCustomer) out.push({ key: "customer", icon: "carbon:view", word: "Visible to customer", tone: "warning" })
	if (entry.untrusted) out.push({ key: "untrusted", icon: "carbon:warning-alt", word: "Untrusted output", tone: "muted" })
	if (entry.egress) out.push({ key: "egress", icon: "carbon:data-share", word: egressText(entry.egress), tone: "warning" })
	if (entry.params.length) {
		const required = entry.params.filter(p => p.required).length
		const word = required
			? `${plural(entry.params.length, "parameter", "parameters")} (${required.toLocaleString()} required)`
			: plural(entry.params.length, "parameter", "parameters")
		out.push({ key: "params", icon: "carbon:settings-adjust", word, tone: "muted" })
	}
	if (entry.meta.kind === "artifact" && entry.meta.analystAllowed === true) {
		out.push({ key: "allowlist", icon: "carbon:checkmark", word: "Analyst allowlist", tone: "success" })
	} else if (entry.meta.kind === "artifact" && entry.meta.analystAllowed === false) {
		out.push({ key: "allowlist", icon: "carbon:locked", word: "Admin/responder only", tone: "warning" })
	}
	if (sh?.credentialRequired) {
		out.push(
			sh.credentials.length
				? { key: "credential", icon: "carbon:password", word: "Uses a saved credential", tone: "muted" }
				: { key: "credential", icon: "carbon:warning-alt", word: "Needs a saved credential", tone: "warning" }
		)
	}
	if (entry.meta.kind === "shuffle_workflow" && typeof sh?.steps === "number") {
		out.push({ key: "steps", icon: "carbon:flow", word: plural(sh.steps, "step", "steps"), tone: "muted" })
	}
	if (entry.meta.kind === "playbook") {
		if (typeof entry.meta.blockCount === "number") {
			out.push({ key: "blocks", icon: "carbon:flow", word: plural(entry.meta.blockCount, "block", "blocks"), tone: "muted" })
		}
		out.push({ key: "kind", icon: "carbon:catalog", word: entry.meta.isTemplate ? "Template" : "Saved", tone: "muted" })
		if (entry.meta.suggested) out.push({ key: "suggested", icon: "carbon:idea", word: "Suggested", tone: "success" })
	}
	// SH10: an "any tool" action that doesn't resolve for this customer can be placed, and says so
	const sc = entry.meta.shuffleCategory
	const unresolved = entry.meta.kind === "shuffle_category" && sc ? unresolvedWording(sc.state, sc.appName, sc.display) : null
	if (unresolved) out.push({ key: "unresolved", icon: "carbon:warning-alt", word: unresolved.badge, tone: "warning" })
	if (entry.hiddenChars) out.push({ key: "hidden", icon: "carbon:warning-alt-filled", word: "Hidden characters", tone: "warning" })
	return out
}

// --- facets -----------------------------------------------------------------------------------------

export interface FacetSelection {
	os: CatalogOs[]
	risk: CatalogRisk[]
	favouritesOnly: boolean
	availableOnly: boolean
}

export const NO_FACETS: FacetSelection = { os: [], risk: [], favouritesOnly: false, availableOnly: false }

export interface FacetCounts {
	os: Record<CatalogOs, number>
	risk: Record<CatalogRisk, number>
	favourites: number
	available: number
	unavailable: number
}

type FacetGroup = "os" | "risk" | "fav" | "avail"

function passes(e: CatalogEntry, sel: FacetSelection, favs: ReadonlySet<string>, skip: FacetGroup | null): boolean {
	if (skip !== "os" && sel.os.length && !sel.os.includes(e.os)) return false
	if (skip !== "risk" && sel.risk.length && !sel.risk.includes(e.risk)) return false
	if (skip !== "fav" && sel.favouritesOnly && !favs.has(e.key)) return false
	if (skip !== "avail" && sel.availableOnly && !e.available) return false
	return true
}

export function facetsActive(sel: FacetSelection): boolean {
	return !!(sel.os.length || sel.risk.length || sel.favouritesOnly || sel.availableOnly)
}

/** OR within a group, AND across groups. The OS facet is strict: Windows means Windows, never Any. */
export function applyFacets<T extends { entry: CatalogEntry }>(hits: readonly T[], sel: FacetSelection, favs: Iterable<string>): T[] {
	const set = new Set(favs)
	return hits.filter(h => passes(h.entry, sel, set, null))
}

/** Each group's counts with the other groups' filters applied, not its own (disjunctive facets). */
export function facetCounts(hits: readonly { entry: CatalogEntry }[], sel: FacetSelection, favs: Iterable<string>): FacetCounts {
	const set = new Set(favs)
	const counts: FacetCounts = {
		os: { Windows: 0, Linux: 0, macOS: 0, Any: 0 },
		risk: { read: 0, write: 0, change: 0, prompt: 0, playbook: 0 },
		favourites: 0,
		available: 0,
		unavailable: 0
	}
	for (const { entry: e } of hits) {
		if (passes(e, sel, set, "os")) counts.os[e.os]++
		if (passes(e, sel, set, "risk")) counts.risk[e.risk]++
		if (passes(e, sel, set, "fav") && set.has(e.key)) counts.favourites++
		if (passes(e, sel, set, "avail")) {
			if (e.available) counts.available++
			else counts.unavailable++
		}
	}
	return counts
}

// --- the browser's rows -----------------------------------------------------------------------------

export type BrowserRow =
	| { kind: "pin"; key: string; label: string; icon: string; count: number }
	| { kind: "app"; key: string; app: CatalogApp; shown: number; total: number; open: boolean }
	/** `note` (SB-25D): said in place of the count, for an app whose actions weren't read ("Actions not loaded"). */
	| { kind: "section"; key: string; appId: string; label: string; count: number; note?: string }
	/** An app's state when it can't simply be used; `named` (By action) says which app it is. */
	| { kind: "status"; key: string; app: CatalogApp; named?: boolean }
	| { kind: "entry"; key: string; entry: CatalogEntry; appId: string; pinned: boolean }

export interface RowOptions {
	mode: "app" | "action"
	/** A search or a facet narrows the list: pins and section rows are left out. */
	filtering: boolean
	isOpen: (app: CatalogApp, shown: number) => boolean
	favourites: readonly string[]
	recents: readonly string[]
	byKey: ReadonlyMap<string, CatalogEntry>
	/**
	 * One app's list (the Apps page): no pins and no app headers, its sections by the usual rule, and a
	 * status row when it has nothing to list; By action, status rows only for the apps passed in.
	 */
	scoped?: boolean
	/**
	 * SB-25D: the search's tokens (queryTokens). While filtering, an app whose actions weren't read is still listed when
	 * its name matches every token, so searching for it never reads as "not installed".
	 */
	query?: readonly string[]
}

/**
 * SB-25D: the apps of a Shuffle app's list whose actions weren't read that the list shows: every one while nothing
 * narrows it, else only those whose name holds every search token (none while only a chip narrows the list: an unread
 * app has no risk or platform to match).
 */
export function unreadMatches(app: Pick<CatalogApp, "unreadApps">, filtering: boolean, query: readonly string[] | undefined): { appId: string; label: string }[] {
	const all = app.unreadApps ?? []
	if (!filtering) return [...all]
	const tokens = query ?? []
	if (!tokens.length) return []
	return all.filter(u => {
		const label = normalizeText(u.label)
		return tokens.every(t => label.includes(t))
	})
}

/**
 * Whether an app is open: by hand, else (searching) when it has hits, else when it is small. An app still
 * loading isn't judged small: it would open empty and close itself when its list arrived, moving every
 * row below it while the analyst works with the others.
 */
export function appOpen(app: CatalogApp, shown: number, overrides: Readonly<Record<string, boolean>>, filtering: boolean): boolean {
	if (Object.hasOwn(overrides, app.id)) return !!overrides[app.id]
	if (filtering) return shown > 0
	return app.status !== "loading" && app.status !== "idle" && app.entries.length <= SMALL_APP
}

/** Whether an app's count means anything yet: not while its list is loading or failed to load. */
export function appCountKnown(app: Pick<CatalogApp, "status" | "entries">): boolean {
	return !(app.entries.length === 0 && (app.status === "loading" || app.status === "error" || app.status === "idle"))
}

// --- the Apps page and the documentation's lookups -------------------------------------------------

/**
 * The entry an `?app=&action=` pair names: its key, else its exact identifier (first in catalogue order),
 * else its identifier in any case; null when the app has nothing by that name.
 */
export function findEntry(model: Pick<CatalogModel, "apps" | "byKey">, appId: string | null, action: string | null): CatalogEntry | null {
	if (!appId || !action) return null
	const byKey = model.byKey.get(action)
	if (byKey && byKey.appId === appId) return byKey
	const app = model.apps.find(a => a.id === appId)
	if (!app) return null
	const exact = app.entries.find(e => e.identifier === action)
	if (exact) return exact
	const lower = action.toLowerCase()
	return app.entries.find(e => e.identifier.toLowerCase() === lower) ?? null
}

/** How the URL names an entry: its identifier when no other entry of the app shares it, else its key. */
export function entryRef(app: Pick<CatalogApp, "entries">, entry: CatalogEntry): string {
	const shared = app.entries.filter(e => e.identifier === entry.identifier).length
	return shared === 1 ? entry.identifier : entry.key
}

export type AppBucket = "ready" | "needs_setup"

/**
 * The Apps page tab an app is counted under (SH11: each app in exactly one, so Ready + Needs setup = All): ready (or
 * simulated) is Ready; anything else (not configured, degraded, unknown, not read yet, loading, failed) is Needs
 * setup, whose card still says which.
 */
export function appBucket(app: Pick<CatalogApp, "status">): AppBucket {
	return app.status === "ready" || app.status === "simulated" ? "ready" : "needs_setup"
}

export function appTabCounts(apps: readonly Pick<CatalogApp, "status">[]): { all: number; ready: number; needs_setup: number } {
	const out = { all: apps.length, ready: 0, needs_setup: 0 }
	for (const a of apps) out[appBucket(a)]++
	return out
}

/** SH10: an app card's count of "any tool" actions whose risk isn't known for this customer yet. */
export const RISK_UNKNOWN_WORD = "Risk unknown"

/** SH11: the one badge of an "any tool" row that doesn't resolve for this customer. */
export const UNRESOLVED_RISK_BADGE: Badge = { key: "approval", icon: "carbon:locked", word: `${RISK_UNKNOWN_WORD} · needs approval`, tone: "error" }

/**
 * SH11: a list row's badges. An "any tool" action that doesn't resolve for this customer shows only its risk (and the
 * hidden-characters warning, a security indicator); why it doesn't resolve is its status line, and its credential,
 * untrusted-output and sends-data facts are in its documentation (entryBadges, unchanged). Any other row: entryBadges.
 */
export function rowBadges(entry: CatalogEntry): Badge[] {
	const sc = entry.meta.shuffleCategory
	if (entry.meta.kind === "shuffle_category" && sc && unresolvedWording(sc.state, sc.appName, sc.display)) {
		return [{ ...UNRESOLVED_RISK_BADGE }, ...entryBadges(entry).filter(b => b.key === "hidden")]
	}
	return entryBadges(entry)
}

/**
 * An app card's risk counts: riskCounts, except that an "any tool" action that doesn't resolve for this customer is
 * counted as risk unknown (it is placed as a change block, but the server made no claim about its risk).
 */
export function cardRiskCounts(
	entries: readonly Pick<CatalogEntry, "risk" | "meta">[]
): { risk: CatalogRisk | "unknown"; count: number }[] {
	const unknown = entries.filter(e => e.meta.kind === "shuffle_category" && e.meta.shuffleCategory?.state !== "resolved")
	const known = entries.filter(e => !unknown.includes(e))
	const out: { risk: CatalogRisk | "unknown"; count: number }[] = riskCounts(known)
	if (unknown.length) out.push({ risk: "unknown", count: unknown.length })
	return out
}

/** How many of the entries carry each risk, in RISK_ORDER, risks with none left out. */
export function riskCounts(entries: readonly Pick<CatalogEntry, "risk">[]): { risk: CatalogRisk; count: number }[] {
	return RISK_ORDER.map(risk => ({ risk, count: entries.filter(e => e.risk === risk).length })).filter(r => r.count > 0)
}

function sectionLabel(e: CatalogEntry): string {
	return e.groupPath.join(" › ")
}

function compareByName(a: CatalogEntry, b: CatalogEntry): number {
	return (
		a.displayName.localeCompare(b.displayName, undefined, { numeric: true, sensitivity: "base" }) ||
		a.identifier.localeCompare(b.identifier, undefined, { numeric: true }) ||
		a.order - b.order
	)
}

/** The rows the browser renders, in order, each with a unique key. */
export function browserRows(apps: readonly CatalogApp[], hits: readonly SearchHit[], opts: RowOptions): BrowserRow[] {
	if (opts.mode === "action") {
		// No app headers here, so every app that can't simply be used says so first: loading, failed with
		// its Retry, not configured, degraded, simulated or of unknown status.
		const status: BrowserRow[] = apps
			.filter(a => a.status !== "ready")
			.map(app => ({ kind: "status", key: `status:${app.id}`, app, named: true }))
		const list = opts.filtering && hits.some(h => h.score > 0) ? [...hits] : [...hits].sort((a, b) => compareByName(a.entry, b.entry))
		// SB-25D: an app whose actions weren't read has no action to list here; a search naming it still finds it
		const unread: BrowserRow[] = opts.filtering
			? apps.flatMap(app =>
					unreadMatches(app, true, opts.query).map(u => ({
						kind: "section" as const,
						key: `unread:${app.id}:${u.appId}`,
						appId: app.id,
						label: u.label,
						count: 0,
						note: ACTIONS_NOT_LOADED
					}))
				)
			: []
		return [...status, ...unread, ...list.map(h => ({ kind: "entry" as const, key: h.entry.key, entry: h.entry, appId: h.entry.appId, pinned: false }))]
	}
	const rows: BrowserRow[] = []
	// SB-25D: an app whose actions weren't read is said once in its list; while a search narrows it, when its name matches
	const unreadRows = (app: CatalogApp) => {
		for (const u of unreadMatches(app, opts.filtering, opts.query)) {
			rows.push({ kind: "section", key: `unread:${app.id}:${u.appId}`, appId: app.id, label: u.label, count: 0, note: ACTIONS_NOT_LOADED })
		}
	}
	if (opts.scoped) {
		for (const app of apps) {
			if (!app.entries.length) {
				rows.push({ kind: "status", key: `status:${app.id}`, app })
				unreadRows(app)
				continue
			}
			const shown = hits.filter(h => h.entry.appId === app.id).map(h => h.entry)
			const counts = new Map<string, number>()
			for (const e of app.entries) counts.set(sectionLabel(e), (counts.get(sectionLabel(e)) ?? 0) + 1)
			const sections = !opts.filtering && counts.size > 1
			let last: string | null = null
			for (const e of shown) {
				const label = sectionLabel(e)
				if (sections && label !== last) {
					rows.push({ kind: "section", key: `sec:${app.id}:${label}`, appId: app.id, label, count: counts.get(label) ?? 0 })
					last = label
				}
				rows.push({ kind: "entry", key: e.key, entry: e, appId: app.id, pinned: false })
			}
			unreadRows(app)
		}
		return rows
	}
	if (!opts.filtering) {
		const pins: [string, string, string, readonly string[]][] = [
			["fav", "Favourites", "carbon:star-filled", opts.favourites],
			["recent", "Recently used", "carbon:time", opts.recents]
		]
		for (const [id, label, icon, keys] of pins) {
			const list = keys.map(k => opts.byKey.get(k)).filter((e): e is CatalogEntry => !!e)
			if (!list.length) continue
			rows.push({ kind: "pin", key: `pin:${id}`, label, icon, count: list.length })
			for (const e of list) rows.push({ kind: "entry", key: `${id}:${e.key}`, entry: e, appId: e.appId, pinned: true })
		}
	}
	const byApp = new Map<string, CatalogEntry[]>()
	for (const h of hits) {
		const list = byApp.get(h.entry.appId) ?? []
		list.push(h.entry)
		byApp.set(h.entry.appId, list)
	}
	for (const app of apps) {
		const shown = byApp.get(app.id) ?? []
		const pending = app.status === "loading" || app.status === "error" || app.status === "idle"
		const unreadShown = opts.filtering ? unreadMatches(app, true, opts.query).length : 0
		if (opts.filtering && !shown.length && !unreadShown && !pending) continue
		const open = opts.isOpen(app, shown.length + unreadShown)
		rows.push({ kind: "app", key: `app:${app.id}`, app, shown: shown.length, total: app.entries.length, open })
		if (!open) continue
		if (!app.entries.length) {
			rows.push({ kind: "status", key: `status:${app.id}`, app })
			unreadRows(app)
			continue
		}
		const counts = new Map<string, number>()
		for (const e of app.entries) counts.set(sectionLabel(e), (counts.get(sectionLabel(e)) ?? 0) + 1)
		const sections = !opts.filtering && counts.size > 1
		let last: string | null = null
		for (const e of shown) {
			const label = sectionLabel(e)
			if (sections && label !== last) {
				rows.push({ kind: "section", key: `sec:${app.id}:${label}`, appId: app.id, label, count: counts.get(label) ?? 0 })
				last = label
			}
			rows.push({ kind: "entry", key: e.key, entry: e, appId: app.id, pinned: false })
		}
		unreadRows(app)
	}
	return rows
}
