import type { Tone } from "./blockView"
// An action's documentation (SOAR_BUILDER_DESIGN.md section 4.6), as a pure model: what ActionDoc.vue
// shows for one catalogue entry, written out in full. The header facts (OS, category, required role,
// availability), the risk sentence, the description, the parameter, input and output datapath tables, and
// what the engine does with the block's output (its taint). No Vue, no I/O: every line is unit-tested.
//
// Every sentence is built from the constants below, so a rule the engine changes changes here once.
import type { CatalogApp, CatalogEntry, CatalogOutput } from "./catalog"
import type { PlaybookNodeInputDef } from "@/types/playbooks.d"
import { bindingText, clockText, own, VISIBLE_TO_CUSTOMER_TYPES } from "./blockView"
import { exampleDatapath, RISK_WORD, riskWordFor } from "./catalog"
import { isShuffleDatastoreType, SHUFFLE_DATASTORE_TYPE } from "./shuffle"
import { unresolvedWording } from "./shuffleCategories"
import { DATASTORE_DOC_POINTS, DATASTORE_RECIPES, DATASTORE_UNTRUSTED_ID, isDatastoreIdInput, REFUSES_UNTRUSTED_DATASTORE } from "./shuffleDatastore"
import { isFileIdInput, isShuffleFileType } from "./shuffleFiles"
import { SINGUL_APP_ID, SINGUL_EXPLANATION } from "./shuffleLibrary"
import { hasHiddenChars } from "./untrustedText"

// interim: mirrors executor.py; actionDoc.spec and verify_D05 check it
export const MAX_CHANGE_BLOCKS_PER_RUN = 10
// interim: mirrors executor.py; actionDoc.spec and verify_D05 check it
export const MAX_COMMENTS_PER_RUN = 10
// interim: mirrors executor.py MAX_WRITE_ACTIONS_PER_RUN; actionDocModel.spec checks it
export const MAX_WRITES_PER_RUN = 25
// interim: mirrors executor.py; actionDoc.spec and verify_D05 check it
export const APPROVAL_TTL_MINUTES = 60

// RB-17D: the fallback for a backend whose /node-types doesn't send `refuses_untrusted_kind`: mirrors domain/taint.py
// COMMAND_FREE_TEXT_INPUTS (the free-text command inputs the engine refuses when bound to untrusted data). The drift
// specs (actionDoc.spec, actionDoc-rb17d.spec) pin it to taint.py; the server's per-input fields win whenever sent.
export const REFUSES_UNTRUSTED_INPUTS: Readonly<Record<string, readonly string[]>> = {
	velociraptor_command: ["command"],
	copilot_action: ["parameters"],
	velociraptor_collect: ["artifact_name", "parameters"],
	// SH1: a destructive Shuffle action's arguments and a destructive workflow's execution argument
	shuffle_action_change: ["arguments"],
	shuffle_workflow_change: ["execution_argument"],
	// SH1: a read or write Shuffle block never takes its whole argument object from fetched data (only one value at a
	// time through `arg.<input>`, and never a destination input: domain/taint.py COMMAND_FREE_TEXT_ARG_RULE)
	shuffle_action_read: ["arguments"],
	shuffle_action_write: ["arguments"],
	shuffle_workflow_read: ["execution_argument"],
	shuffle_workflow_write: ["execution_argument"]
}

// SB-5: the datastore blocks' key and category (domain/taint.py DATASTORE_ID_INPUTS), mirrored in shuffleDatastore.ts and
// re-exported here beside the command inputs; REFUSES_UNTRUSTED_INPUTS above stays the command-input mirror alone.
export { REFUSES_UNTRUSTED_DATASTORE }
/** SB-5: why a datastore block's key or category refuses fetched data (domain/shuffle.py DATASTORE_UNTRUSTED_ID). */
export const DATASTORE_UNTRUSTED_TEXT = DATASTORE_UNTRUSTED_ID

/**
 * Whether the engine refuses this input of `nodeType` bound to fetched data: a command input, a datastore key or
 * category, or (SB-26) a Shuffle file's id.
 */
export function refusesUntrustedInput(nodeType: string, name: string): boolean {
	return (own(REFUSES_UNTRUSTED_INPUTS, nodeType) ?? []).includes(name) || isDatastoreIdInput(nodeType, name) || isFileIdInput(nodeType, name)
}

// RB-17D: the fallback for a backend whose /node-types doesn't send `refuses_untrusted_prefix`: mirrors domain/taint.py
// COMMAND_FREE_TEXT_PREFIXES, every input starting with the prefix refuses too (a Shuffle change block's per-value
// `arg.<input>` bindings). actionDoc-rb17d.spec pins it to taint.py.
export const REFUSES_UNTRUSTED_PREFIXES: Readonly<Record<string, string>> = {
	shuffle_action_change: "arg.",
	shuffle_workflow_change: "arg."
}

// The words for domain/outputs.py OUTPUT_TYPES (a type it doesn't list is shown as sent).
export const TYPE_WORD: Readonly<Record<string, string>> = {
	string: "Text",
	number: "Number",
	boolean: "True or false",
	object: "Object",
	list: "List"
}

// The words for domain/outputs.py CONTAINS (a kind it doesn't list is shown as sent).
export const CONTAINS_WORD: Readonly<Record<string, string>> = {
	ip: "IP address",
	host: "Host name",
	domain: "Domain",
	hash: "File hash",
	url: "URL",
	user: "User name",
	cve: "CVE id",
	case_id: "Case id",
	text: "Text"
}

/** What a pick list offers, by the input's `picker` (D14). */
export const PICKER_SENTENCE: Readonly<Record<string, string>> = {
	event_source: "Picked from the customer's event sources, or typed",
	assignee: "Picked from the SOC's users, or typed",
	alert_tag: "Picked from the alert tags in use, or typed"
}

export const NO_PARAMETERS = "No parameters you can set"
export const NO_OUTPUTS = "This block outputs nothing to bind"
export const BIND_HINT =
	"In a later block, choose 'Output of' this block, then pick or type the path after the colon (Copy copies just that path); " +
	"reach list items with For each or an index (0 is the first, -1 the last)."

/** Who approves a change block, as approve_node enforces it (executor.py: the launcher or an admin, holding the block's role). */
export const APPROVER_TEXT =
	"An admin approves it, or the launcher if they hold the admin or responder role, with an explicit self-approval confirmation; it runs as the approver."

/** What the collect block's own check enforces (domain/collect_policy.py): a refusal by name, not a review of the VQL. */
export const COLLECT_POLICY_TEXT =
	"Refused by name: command, script, quarantine and remediation artifacts, the Admin. and Server. namespaces, and names with words " +
	"such as Install, Delete, Kill or Execute. That checks the name, not what the artifact does: one outside the analyst allowlist " +
	"has not been reviewed as read-only, and it runs at once, as you, with no approval."

/** The risk sentence of an artifact outside the reviewed analyst allowlist. */
export const UNREVIEWED_ARTIFACT_SENTENCE = "Read-only by name only: not reviewed; read its description before running it."

export interface DocFact {
	label: string
	value: string
}

export interface DocRisk {
	word: string
	icon: string
	tone: Tone
	sentence: string
}

export interface DocParamRow {
	label: string
	/** The parameter's real name, when it differs from its label. */
	name: string | null
	required: string
	type: string
	/** Every allowed value, when the parameter has a fixed list. */
	enumValues: string[]
	default: string
	description: string
}

export interface DocInputRow {
	label: string
	name: string
	required: string
	kind: string
	accepts: string
	help: string
	/** What a new block's input is set to (the entry's preset), or "". */
	startsAs: string
	/** Whether the engine refuses this input bound to untrusted data. */
	refusesUntrusted: boolean
}

export interface DocOutputRow {
	key: string
	/** `<auto-name>_1:<path>`; an item field reads `<auto-name>_1:<list>.<n>.<field>`. */
	display: string
	/** What Copy puts on the clipboard: the path alone (an item field with index 0), which the inspector's path box takes. */
	copyText: string
	typeWord: string
	containsWords: string
	description: string
	optional: boolean
	declared: boolean
	/** An item field of the list row above it. */
	child: boolean
}

export interface DocSafety {
	word: string
	icon: string
	tone: Tone
	text: string
	/** The inputs the engine refuses when bound to untrusted data, by label. */
	refusing: string[]
	extra?: string
}

export interface DocScript {
	name: string | null
	version: string | null
	lastUpdated: string | null
	href: string | null
	url: string | null
}

export interface ActionDocModel {
	breadcrumb: string[]
	identifierLabel: string
	identifier: string
	facts: DocFact[]
	risk: DocRisk
	roleText: string
	description: string
	descriptionEmpty: boolean
	/** Only for CoPilot Actions and artifacts (the parameters an analyst sets); null for every other block. */
	params: { rows: DocParamRow[]; empty: string | null; degraded: string | null } | null
	inputs: DocInputRow[]
	outputs: { rows: DocOutputRow[]; empty: string | null; bindHint: string }
	safety: DocSafety
	script: DocScript | null
	hiddenChars: boolean
	/** SB-5: how to use a Shuffle datastore block (its rules and three recipes); null for any other block. */
	datastore: { points: string[]; recipes: { title: string; steps: string[] }[] } | null
}

const IDENTIFIER_LABEL: Readonly<Record<CatalogEntry["meta"]["kind"], string>> = {
	action: "CoPilot Action",
	artifact: "Velociraptor artifact",
	respond: "Runs",
	playbook: "Playbook id",
	block: "Block type",
	shuffle: "Shuffle action",
	shuffle_workflow: "Shuffle workflow id",
	shuffle_category: "Label reference"
}

function respondLabel(entry: CatalogEntry): string {
	if (entry.meta.kind !== "respond") return IDENTIFIER_LABEL[entry.meta.kind]
	return entry.nodeType === "velociraptor_quarantine" ? "Isolation action" : "Shell"
}

/**
 * An https URL as a link target, or null: never another scheme, never credentials in it, never a hidden
 * character, whitespace or a backslash (which browsers read as a slash).
 */
export function safeHttpsUrl(url: unknown): string | null {
	if (typeof url !== "string" || !url) return null
	if (hasHiddenChars(url) || /[\s\\]/.test(url)) return null
	let parsed: URL
	try {
		parsed = new URL(url)
	} catch {
		return null
	}
	if (parsed.protocol !== "https:" || parsed.username || parsed.password || !parsed.hostname) return null
	return parsed.href
}

/** Where a Shuffle entry's action happens, in words ("TheHive 5", or "the workflow's apps"). */
function shuffleTarget(entry: CatalogEntry): string {
	const sh = entry.meta.shuffle
	if (!sh) return ""
	if (entry.meta.kind === "shuffle_workflow") return sh.apps?.length ? sh.apps.join(", ") : "the workflow's apps"
	// SH10: an "any tool" action runs on the app the customer's Shuffle chose for its category
	const sc = entry.meta.shuffleCategory
	if (entry.meta.kind === "shuffle_category" && sc) return sc.state === "resolved" && sc.appName ? sc.appName : `this customer's ${sc.display} tool`
	return sh.appName
}

function shuffleRiskOf(entry: CatalogEntry): DocRisk | null {
	const sh = entry.meta.shuffle
	if (!sh) return null
	const target = shuffleTarget(entry)
	const sc = entry.meta.shuffleCategory
	// SH10: an "any tool" action that doesn't resolve says why its risk is unknown (placed as a block that needs approval)
	const unresolved = entry.meta.kind === "shuffle_category" && sc ? unresolvedWording(sc.state, sc.appName, sc.display) : null
	if (sh.risk === "change") {
		return {
			word: RISK_WORD.change,
			icon: "carbon:locked",
			tone: "error",
			sentence:
				`${unresolved ? `${unresolved.riskSentence} ` : ""}Changes data in ${target} through Shuffle. It runs only after approval. ${APPROVER_TEXT} ` +
				`At most ${MAX_CHANGE_BLOCKS_PER_RUN} changes per run; an approval expires ${APPROVAL_TTL_MINUTES} minutes after launch.`
		}
	}
	if (sh.risk === "write") {
		return { word: "Writes", icon: "carbon:edit", tone: "primary", sentence: `Writes to ${target} through Shuffle; runs as you.` }
	}
	return { word: "Read", icon: "carbon:view", tone: "success", sentence: `Reads from ${target} through Shuffle; changes nothing.` }
}

/** SB-5: a Shuffle datastore block's risk: it reads, writes or deletes in the customer's Shuffle datastore. */
function datastoreRiskOf(entry: CatalogEntry): DocRisk | null {
	if (!isShuffleDatastoreType(entry.nodeType)) return null
	if (entry.nodeType === SHUFFLE_DATASTORE_TYPE.delete) {
		return {
			word: RISK_WORD.change,
			icon: "carbon:locked",
			tone: "error",
			sentence:
				`Deletes one key from this customer's Shuffle datastore. It runs only after approval. ${APPROVER_TEXT} ` +
				"The approver sees the entry as it was queued (its key, category and a preview of its value); approval is refused if it changed since. " +
				`At most ${MAX_CHANGE_BLOCKS_PER_RUN} changes per run; an approval expires ${APPROVAL_TTL_MINUTES} minutes after launch.`
		}
	}
	if (entry.nodeType === SHUFFLE_DATASTORE_TYPE.write) {
		return {
			word: riskWordFor("write", "shuffle"),
			icon: "carbon:edit",
			tone: "primary",
			sentence:
				"Stores a value in this customer's Shuffle datastore as you; needs no approval and counts toward the run's " +
				`limit of ${MAX_WRITES_PER_RUN} writes.`
		}
	}
	return { word: RISK_WORD.read, icon: "carbon:view", tone: "success", sentence: "Reads this customer's Shuffle datastore; changes nothing." }
}

function riskOf(entry: CatalogEntry): DocRisk {
	const datastore = datastoreRiskOf(entry)
	if (datastore) return datastore
	const shuffle = shuffleRiskOf(entry)
	if (shuffle) return shuffle
	if (entry.risk === "change") {
		return {
			word: RISK_WORD.change,
			icon: "carbon:locked",
			tone: "error",
			sentence:
				`Changes the endpoint. It runs only after approval. ${APPROVER_TEXT} ` +
				`At most ${MAX_CHANGE_BLOCKS_PER_RUN} endpoint changes per run; an approval expires ${APPROVAL_TTL_MINUTES} minutes after launch; ` +
				"on a critical asset the approver re-types the host name; approving your own launch needs an explicit confirmation."
		}
	}
	if (entry.risk === "write") {
		const sentence = VISIBLE_TO_CUSTOMER_TYPES.has(entry.nodeType)
			? "Writes to CoPilot as you. Comments are visible to the customer in their portal, secret-looking values are redacted, " +
				`at most ${MAX_COMMENTS_PER_RUN} comments per run.`
			: "Writes to CoPilot as you; changes nothing on an endpoint and needs no approval."
		return { word: RISK_WORD.write, icon: "carbon:edit", tone: "primary", sentence }
	}
	if (entry.risk === "prompt") {
		return { word: RISK_WORD.prompt, icon: "carbon:help", tone: "warning", sentence: "Pauses the run and asks the analyst who launched it; changes nothing." }
	}
	if (entry.risk === "playbook") {
		return {
			word: RISK_WORD.playbook,
			icon: "carbon:flow",
			tone: "muted",
			sentence: "Runs its blocks inline in this run; every block keeps its own approvals and checks."
		}
	}
	let sentence = "Reads data; changes nothing."
	if (entry.category === "logic") sentence = "Works only on values already in this run; contacts nothing and changes nothing."
	// Only the reviewed analyst allowlist is read-only by review; anything else passed a check of its name only.
	else if (entry.meta.kind === "artifact" && entry.meta.analystAllowed !== true) sentence = UNREVIEWED_ARTIFACT_SENTENCE
	return { word: RISK_WORD.read, icon: "carbon:view", tone: "success", sentence }
}

/** Who may add and run the block, in words. */
export function requiredRoleText(entry: CatalogEntry): string {
	if (entry.risk === "change") return `Any analyst can add it and launch the run. ${APPROVER_TEXT}`
	if (entry.meta.kind === "artifact" && entry.meta.analystAllowed === false) return "Admin or responder only: not on the analyst allowlist."
	if (entry.requiredScopes.includes("analyst")) return "Analysts, responders and admins; it runs as you."
	return entry.requiredScopes.length ? `Needs the ${entry.requiredScopes.join(" or ")} role; it runs as you.` : "Not stated by this backend"
}

function availabilityText(entry: CatalogEntry, app: CatalogApp | null): string {
	const parts = [entry.available ? "Available" : `Not available: ${entry.unavailableReason || "not on this deployment"}`]
	if (app && app.status !== "ready") parts.push(app.statusText)
	if (app) parts.push(...app.notes)
	return parts.filter(Boolean).join(" · ")
}

function factsOf(entry: CatalogEntry, app: CatalogApp | null, roleText: string): DocFact[] {
	const facts: DocFact[] = [{ label: "OS", value: entry.os === "Any" ? "Any OS" : entry.os }]
	if (entry.meta.kind === "artifact" && entry.meta.category) facts.push({ label: "Category", value: entry.meta.category })
	facts.push({ label: "Required role", value: roleText })
	facts.push({ label: "Availability", value: availabilityText(entry, app) })
	const sh = entry.meta.shuffle
	if (sh && entry.meta.kind === "shuffle") {
		facts.push({ label: "Shuffle app", value: sh.version ? `${sh.appName} ${sh.version}` : sh.appName })
		if (sh.appId === SINGUL_APP_ID) facts.push({ label: "Runs on", value: SINGUL_EXPLANATION })
		if (sh.categories.length) facts.push({ label: "Categories", value: sh.categories.join(", ") })
		if (sh.credentialRequired) {
			facts.push({
				label: "Credential",
				value: sh.credentials.length
					? `Uses one of ${sh.credentials.length.toLocaleString()} saved in the customer's Shuffle org`
					: "Needs a saved credential; the customer's Shuffle org has none"
			})
		}
	}
	if (sh && entry.meta.kind === "shuffle_workflow") {
		if (typeof sh.steps === "number") facts.push({ label: "Steps", value: sh.steps.toLocaleString() })
		if (sh.apps?.length) facts.push({ label: "Apps", value: sh.apps.join(", ") })
		if (sh.triggers?.length) facts.push({ label: "Triggers", value: sh.triggers.join(", ") })
	}
	const sc = entry.meta.shuffleCategory
	if (sh && sc && entry.meta.kind === "shuffle_category") {
		facts.push({ label: "Any tool", value: entry.displayName })
		// resolved: the bare target after the label ("CrowdStrike › contain_host"); else why it doesn't resolve
		facts.push({ label: "Resolves to", value: sc.target ?? sc.resolution })
		facts.push({ label: "Resolved", value: "for the run's customer at Validate and launch; the block type is checked again then" })
		if (sc.extra) facts.push({ label: "Label from", value: `${sc.appName ?? "The chosen tool"}'s own actions` })
		if (sh.credentialRequired) {
			facts.push({
				label: "Credential",
				value: sh.credentials.length
					? `Uses one of ${sh.credentials.length.toLocaleString()} saved for ${sc.appName ?? "the chosen tool"} in the customer's Shuffle org`
					: `Needs a saved credential; the customer's Shuffle org has none for ${sc.appName ?? "the chosen tool"}`
			})
		}
	}
	if (sh) facts.push({ label: "Customer", value: sh.customer })
	if (entry.meta.kind === "playbook") {
		facts.push({ label: "Kind", value: entry.meta.isTemplate ? "Starter template" : "Saved playbook" })
		if (typeof entry.meta.blockCount === "number") facts.push({ label: "Blocks", value: entry.meta.blockCount.toLocaleString() })
		if (entry.meta.author) facts.push({ label: "Author", value: entry.meta.author })
		if (entry.meta.tags?.length) facts.push({ label: "Tags", value: entry.meta.tags.join(", ") })
	}
	return facts
}

function scriptOf(entry: CatalogEntry): DocScript | null {
	if (entry.meta.kind !== "action") return null
	const { scriptName, version, lastUpdated, repoUrl } = entry.meta
	if (!scriptName && !version && !lastUpdated && !repoUrl) return null
	return {
		name: scriptName || null,
		version: version || null,
		lastUpdated: lastUpdated ? (clockText(lastUpdated)?.utc ?? lastUpdated) : null,
		href: safeHttpsUrl(repoUrl),
		url: repoUrl || null
	}
}

function paramsOf(entry: CatalogEntry, app: CatalogApp | null): ActionDocModel["params"] {
	if (entry.meta.kind !== "action" && entry.meta.kind !== "artifact" && entry.meta.kind !== "shuffle") return null
	const rows: DocParamRow[] = entry.params.map(p => ({
		label: p.label || p.name,
		name: p.name && p.name !== p.label ? p.name : null,
		required: p.required ? "Required" : "Optional",
		type: p.type || "—",
		enumValues: p.enum ? [...p.enum] : [],
		default: p.default === null || p.default === "" ? "—" : p.default,
		description: p.description || "—"
	}))
	return {
		rows,
		empty: rows.length ? null : NO_PARAMETERS,
		degraded: app && app.status === "degraded" ? app.statusText : null
	}
}

/** The input's kind in words (shared with BindingField's type chip, D15). */
export function kindOf(inp: PlaybookNodeInputDef): string {
	if (inp.kind === "entity") {
		const base = "Run input, block output or typed value"
		return inp.entity_type ? `${base} (${inp.entity_type})` : base
	}
	if (inp.kind === "select") return "Choice"
	return "Typed text"
}

function containsWords(list: readonly string[] | undefined | null): string {
	return (list || []).map(c => own(CONTAINS_WORD, c) ?? c).join(", ")
}

/** What an input accepts, in words (its contains, type, options and picker; shared with BindingField, D15). */
export function acceptsText(inp: PlaybookNodeInputDef): string {
	const parts: string[] = []
	const contains = containsWords(inp.contains)
	if (contains) parts.push(contains)
	if (inp.accepts_type === "list") parts.push("A list")
	else if (inp.accepts_type) parts.push(own(TYPE_WORD, inp.accepts_type) ?? inp.accepts_type)
	if (inp.options?.length) {
		parts.push(
			inp.options
				.map(o => {
					const label = own(inp.option_labels || {}, o)
					return label && label !== o ? `${label} (${o})` : o
				})
				.join(", ")
		)
	}
	if (inp.picker) parts.push(own(PICKER_SENTENCE, inp.picker) ?? `Picked from a list (${inp.picker}), or typed`)
	return parts.length ? parts.join("; ") : "Any value"
}

/**
 * RB-17D: whether the run refuses fetched data bound to this input, for any reason (a command, a datastore key or
 * category, a Shuffle file id): the server's `refuses_untrusted_kind` when sent (null: not refused). Without it (an
 * older backend) its `refuses_untrusted` answers for the command inputs (it says only "command", so a false still leaves
 * the datastore and file-id mirrors to decide), and the mirrors answer when nothing is sent.
 */
function refuses(entry: CatalogEntry, inp: PlaybookNodeInputDef): boolean {
	if (inp.refuses_untrusted_kind !== undefined) return inp.refuses_untrusted_kind !== null
	if (inp.refuses_untrusted === true) return true
	if (inp.refuses_untrusted === false) return isDatastoreIdInput(entry.nodeType, inp.name) || isFileIdInput(entry.nodeType, inp.name)
	return refusesUntrustedInput(entry.nodeType, inp.name)
}

function inputsOf(entry: CatalogEntry): DocInputRow[] {
	return entry.inputs.map(inp => {
		const start = bindingText(own(entry.preset.bindings, inp.name), {}, {}, { required: false })
		return {
			label: inp.label || inp.name,
			name: inp.name,
			required: inp.required ? "Required" : "Optional",
			kind: kindOf(inp),
			accepts: acceptsText(inp),
			help: inp.help || "",
			startsAs: start.kind === "empty" ? "" : start.text,
			refusesUntrusted: refuses(entry, inp)
		}
	})
}

function typeWordOf(o: CatalogOutput): string {
	if (!o.type) return o.declared ? "—" : "Not stated"
	if (o.type === "list" && !o.itemFields.length) return "List · items vary"
	return own(TYPE_WORD, o.type) ?? o.type
}

function outputsOf(entry: CatalogEntry): ActionDocModel["outputs"] {
	const rows: DocOutputRow[] = []
	for (const o of entry.outputs) {
		const display = exampleDatapath(entry, o.path)
		rows.push({
			key: o.path,
			display,
			copyText: o.path,
			typeWord: typeWordOf(o),
			containsWords: containsWords(o.contains),
			description: o.description,
			optional: o.optional,
			declared: o.declared,
			child: false
		})
		for (const f of o.itemFields) {
			rows.push({
				key: `${o.path}.<n>.${f}`,
				display: exampleDatapath(entry, `${o.path}.<n>.${f}`),
				copyText: `${o.path}.0.${f}`,
				typeWord: "Item field",
				containsWords: "",
				description: `The ${f} of each item in ${o.path}.`,
				optional: o.optional,
				declared: o.declared,
				child: true
			})
		}
	}
	return { rows, empty: rows.length ? null : NO_OUTPUTS, bindHint: BIND_HINT }
}

const REFUSE_NOTE = "binding it into an endpoint change shows its source to the approver, and an endpoint command refuses it."

function safetyOf(entry: CatalogEntry, app: CatalogApp | null, inputs: DocInputRow[]): DocSafety {
	const refusing = inputs.filter(i => i.refusesUntrusted).map(i => i.label)
	const extra = entry.nodeType === "velociraptor_collect" ? COLLECT_POLICY_TEXT : undefined
	const base = { refusing, ...(extra ? { extra } : {}) }
	if (entry.taint === "untrusted") {
		let text = `Output is untrusted (fetched from ${app?.label || "outside the playbook"}): ${REFUSE_NOTE}`
		if (isShuffleDatastoreType(entry.nodeType)) {
			text =
				"Its output is whatever this customer's Shuffle datastore holds, written by Shuffle workflows or people, so it is " +
				`untrusted: ${REFUSE_NOTE} A datastore block's key or category refuses it too.`
		} else if (isShuffleFileType(entry.nodeType)) {
			text =
				"Its output is a file a Shuffle workflow or a person saved in this customer's Shuffle, so it is untrusted: " +
				`${REFUSE_NOTE} Another Shuffle file's id refuses it too.`
		} else if (entry.meta.shuffle) {
			text = `Its output is what ${shuffleTarget(entry)} answered through Shuffle, so it is untrusted: ${REFUSE_NOTE}`
		} else if (entry.risk === "change") {
			text = `Its output is the endpoint's own answer, so it is untrusted: ${REFUSE_NOTE}`
		} else if (entry.nodeType === "subplaybook") {
			text = `Its output's source isn't known before launch, so it is treated as untrusted: ${REFUSE_NOTE}`
		}
		return { word: "Untrusted output", icon: "carbon:warning-alt", tone: "warning", text, ...base }
	}
	if (entry.taint === "propagate") {
		return {
			word: "As trusted as its inputs",
			icon: "carbon:repeat",
			tone: "info",
			text:
				"Its output carries the trust of the values it was given: built from fetched data it stays untrusted " +
				"(a comment written from fetched text is untrusted too), built only from values you typed it is trusted.",
			...base
		}
	}
	if (entry.taint === "trusted") {
		return {
			word: "Trusted output",
			icon: "carbon:checkmark",
			tone: "success",
			text: "Its output is made by the playbook itself, never fetched: binding it anywhere raises no warning.",
			...base
		}
	}
	return {
		word: "Not stated",
		icon: "carbon:warning-alt",
		tone: "muted",
		text: "This backend doesn't say whether the output is fetched data; treat it as untrusted.",
		...base
	}
}

/** The documentation of one entry of the catalogue (its app gives the breadcrumb and the status). */
export function buildActionDoc(entry: CatalogEntry, app: CatalogApp | null): ActionDocModel {
	const roleText = requiredRoleText(entry)
	const inputs = inputsOf(entry)
	let description = entry.description
	if (!description.trim()) description = app && app.status === "degraded" ? `No description. ${app.statusText}` : "No description"
	return {
		breadcrumb: [app?.label || entry.appId, ...entry.groupPath, entry.displayName].filter(Boolean),
		identifierLabel: respondLabel(entry),
		identifier: entry.identifier,
		facts: factsOf(entry, app, roleText),
		risk: riskOf(entry),
		roleText,
		description,
		descriptionEmpty: !entry.description.trim(),
		params: paramsOf(entry, app),
		inputs,
		outputs: outputsOf(entry),
		safety: safetyOf(entry, app, inputs),
		script: scriptOf(entry),
		hiddenChars: entry.hiddenChars,
		datastore: isShuffleDatastoreType(entry.nodeType)
			? { points: [...DATASTORE_DOC_POINTS], recipes: DATASTORE_RECIPES.map(r => ({ title: r.title, steps: [...r.steps] })) }
			: null
	}
}
