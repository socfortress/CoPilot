/**
 * SB-5: the three Shuffle datastore block types as backend /node-types sends them (domain/nodes.py, domain/outputs.py:
 * app shuffle, their icons, risks, inputs with the read's mode options and labels, the typed outputs with the list's
 * item fields, the delete's admin / responder scopes), a delete's queued snapshot (domain/shuffle.py
 * datastore_snapshot) and an approvals-queue item for it. Mocked data only.
 */
import type { PlaybookApprovalItem, PlaybookNodeInputDef, PlaybookNodeType, PlaybookOutputField } from "@/types/playbooks.d"

function inp(name: string, label: string, kind: PlaybookNodeInputDef["kind"], over: Partial<PlaybookNodeInputDef> = {}): PlaybookNodeInputDef {
	return { name, label, kind, required: true, ...over }
}

function out(path: string, type: PlaybookOutputField["type"], over: Partial<PlaybookOutputField> = {}): PlaybookOutputField {
	return { path, type, description: `The ${path}.`, ...over }
}

const KEY_HELP = "1 to 128 letters, digits or . _ : @ -; a typed value or an alert entity, never fetched data."
const WRITE_KEY_HELP =
	"1 to 128 letters, digits or . : @ - (no _, which Shuffle could confuse with another key's name); a typed value or an alert entity, never fetched data."
const WRITE_CATEGORY_HELP =
	"copilot (the default) or copilot_ followed by 1 to 64 letters, digits or . _ - (stored in lower case, as Shuffle stores categories); never a Shuffle workflow's own."

function base(type: string, label: string, risk: "read" | "write" | "change"): Omit<PlaybookNodeType, "inputs"> {
	return {
		type,
		label,
		category: risk === "read" ? "enrichment" : risk === "write" ? "action" : "response",
		description: `${label}.`,
		icon: risk === "read" ? "carbon:search" : risk === "write" ? "carbon:save" : "carbon:trash-can",
		required_scopes: risk === "change" ? ["admin", "responder"] : ["admin", "analyst"],
		output_kind: "generic",
		risk,
		output_fields: [],
		app: "shuffle",
		taint: risk === "read" ? "untrusted" : "propagate",
		egress: "content",
		egress_to: ["Shuffle"],
		available: true
	}
}

export function datastoreReadDef(): PlaybookNodeType {
	return {
		...base("shuffle_datastore_read", "Read from the Shuffle datastore", "read"),
		description:
			"Read one key of this customer's Shuffle datastore, or list the keys of a category. Uses no Shuffle app run, and works inside a for-each. A value stored under a key or category named like a secret (a password, token or API key) is hidden: only its size is returned.",
		output_fields: ["found", "key", "value", "category", "edited", "items", "count", "total", "more"],
		inputs: [
			inp("mode", "Read", "select", {
				required: false,
				options: ["key", "list"],
				option_labels: { key: "One key", list: "Every key of the category" },
				help: "One key, or every key of the category (then the key is not used)."
			}),
			inp("key", "Key", "entity", { required: false, placeholder: "isolated:WIN-01", help: KEY_HELP }),
			inp("category", "Category", "literal", { required: false, placeholder: "copilot", help: "Any category of this customer's datastore." })
		],
		outputs: [
			out("found", "boolean"),
			out("category", "string"),
			out("key", "string", { optional: true }),
			out("value", "string", {
				optional: true,
				contains: ["text"],
				description:
					"The value stored under the key, as text; absent when a category was listed. [REDACTED] when value_redacted is true (its key or category is named like a secret): the value itself is never sent."
			}),
			out("value_json", "object", { optional: true }),
			out("value_truncated", "boolean", { optional: true }),
			out("edited", "number", { optional: true }),
			out("value_bytes", "number", { optional: true, description: "The stored value's size in bytes, when the value is hidden." }),
			out("value_redacted", "boolean", {
				optional: true,
				description: "True when the value is hidden because its key or category is named like a secret."
			}),
			out("value_redacted_reason", "string", { optional: true, description: "Why the value is hidden." }),
			out("items", "list", {
				optional: true,
				item_fields: ["key", "value", "category", "edited", "value_truncated", "value_bytes", "value_redacted", "value_redacted_reason"]
			}),
			out("count", "number", { optional: true }),
			out("total", "number", { optional: true }),
			out("more", "boolean", { optional: true })
		]
	}
}

export function datastoreWriteDef(): PlaybookNodeType {
	return {
		...base("shuffle_datastore_write", "Write to the Shuffle datastore", "write"),
		output_fields: ["key", "category", "value_bytes", "replaced"],
		inputs: [
			inp("key", "Key", "entity", { placeholder: "isolated:WIN-01", help: WRITE_KEY_HELP }),
			inp("value", "Value", "entity", {
				placeholder: "{\"by\":\"playbook\"}",
				help: "Text or JSON of at most 64 KB, stored as text; no control characters, Shuffle template syntax or secrets."
			}),
			inp("category", "Category", "literal", { required: false, placeholder: "copilot", help: WRITE_CATEGORY_HELP })
		],
		outputs: [out("key", "string"), out("category", "string"), out("value_bytes", "number"), out("replaced", "boolean")]
	}
}

export function datastoreDeleteDef(): PlaybookNodeType {
	return {
		...base("shuffle_datastore_delete", "Delete from the Shuffle datastore", "change"),
		output_fields: ["key", "category", "deleted"],
		inputs: [
			inp("key", "Key", "entity", { placeholder: "isolated:WIN-01", help: WRITE_KEY_HELP }),
			inp("category", "Category", "literal", { required: false, placeholder: "copilot", help: WRITE_CATEGORY_HELP })
		],
		outputs: [out("key", "string"), out("category", "string"), out("deleted", "boolean"), out("simulated", "boolean", { optional: true })]
	}
}

/** The three, in the order the registry lists them (delete first on purpose: the catalogue orders them itself). */
export function datastoreDefs(): PlaybookNodeType[] {
	return [datastoreDeleteDef(), datastoreReadDef(), datastoreWriteDef()]
}

/** A delete's queued snapshot exactly as domain/shuffle.py datastore_snapshot writes it. */
export function datastoreSnapshot(over: Record<string, unknown> = {}): Record<string, unknown> {
	return {
		kind: "shuffle_datastore",
		org_ref: "0123456789ab",
		key: "isolated:WIN-01",
		category: "copilot",
		risk: "change",
		value_digest: "a1b2c3d4e5f60718",
		value_bytes: 1234,
		value_preview: "{\"by\":\"playbook\",\n\"host\":\"WIN-01\"}",
		value_preview_truncated: false,
		edited: 1764150000,
		captured_at: "2026-11-26T10:00:00+00:00",
		...over
	}
}

/** The backend's DATASTORE_VALUE_HIDDEN, written out (the fixture never imports the code it tests). */
export const VALUE_HIDDEN_REASON =
	"Value hidden: the key or category it is stored under is named like a secret (a password, token or API key), so CoPilot doesn't show it"

/** SB-10: a delete's snapshot of a value stored under a secret-named key, as datastore_snapshot writes it. */
export function hiddenSnapshot(over: Record<string, unknown> = {}): Record<string, unknown> {
	return datastoreSnapshot({
		key: "graph_access_token",
		value_preview: "[REDACTED]",
		value_preview_truncated: false,
		value_redacted: true,
		value_redacted_reason: VALUE_HIDDEN_REASON,
		...over
	})
}

/** SB-10: a datastore entry the server hid, as project_datastore_entry returns it. */
export function hiddenEntry(over: Record<string, unknown> = {}): Record<string, unknown> {
	return {
		key: "graph_access_token",
		category: "copilot",
		value: "[REDACTED]",
		edited: 1764150000,
		value_bytes: 1234,
		value_redacted: true,
		value_redacted_reason: VALUE_HIDDEN_REASON,
		...over
	}
}

/** An approvals-queue item for a queued datastore delete. */
export function datastoreApprovalItem(over: Partial<PlaybookApprovalItem> = {}): PlaybookApprovalItem {
	return {
		run_id: "r3",
		node_id: "ds1",
		node_type: "shuffle_datastore_delete",
		node_name: "forget_isolation",
		playbook_name: "Release host",
		alert_id: 7,
		customer_code: "acme",
		requested_by: "ana",
		self_requested: false,
		simulated: false,
		awaiting_since: "2026-11-26T10:00:00Z",
		expires_in_seconds: 1500,
		approval_expires_at: null,
		pending_inputs: { key: "isolated:WIN-01", category: "" },
		untrusted_inputs: null,
		target_snapshot: datastoreSnapshot(),
		can_decide: true,
		can_withdraw: false,
		...over
	}
}
