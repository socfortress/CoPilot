// Readable labels for a block's fixed select options (D15). Display only: the stored and sent value is
// always the raw option id — `optionLabel("greater_than")` is "is greater than", but the writer still
// receives "greater_than". `FALLBACK_OPTION_LABELS` mirrors backend nodes.py OPTION_LABELS verbatim; the
// backend's `option_labels` (D03), when it sends them, win over the fallback.
import { own } from "./blockView"

/**
 * The fallback label per option id, flattened from backend nodes.py OPTION_LABELS (DECISION_OP_LABELS,
 * STATUS_LABELS, extract kinds, event_search timeranges, agent_vulnerabilities severities,
 * alert_add_ioc ioc types, velociraptor_quarantine actions, velociraptor_command shells, merge dedup).
 */
export const FALLBACK_OPTION_LABELS: Readonly<Record<string, string>> = {
	// decision / filter operators (DECISION_OP_LABELS)
	is_present: "is present",
	is_empty: "is empty",
	equals: "equals",
	not_equals: "does not equal",
	contains: "contains",
	not_contains: "does not contain",
	greater_than: "is greater than",
	less_than: "is less than",
	// alert / case status (STATUS_LABELS)
	OPEN: "Open",
	IN_PROGRESS: "In progress",
	CLOSED: "Closed",
	// extract kinds
	ipv4: "IPv4 address",
	external_ipv4: "External IPv4 address (not private, loopback, link-local or reserved)",
	url: "URL",
	url_domain: "Domain of a URL's host (never an IP address)",
	domain: "Domain",
	sha256: "SHA-256 hash",
	sha1: "SHA-1 hash",
	md5: "MD5 hash",
	email: "Email address",
	cve: "CVE id",
	// event_search time ranges
	"15m": "Last 15 minutes",
	"1h": "Last hour",
	"6h": "Last 6 hours",
	"12h": "Last 12 hours",
	"24h": "Last 24 hours",
	"3d": "Last 3 days",
	"7d": "Last 7 days",
	"14d": "Last 14 days",
	"30d": "Last 30 days",
	// agent_vulnerabilities severities
	Critical: "Critical",
	High: "High",
	Medium: "Medium",
	Low: "Low",
	All: "All severities",
	// alert_add_ioc ioc types
	IP: "IP address",
	DOMAIN: "Domain",
	HASH: "File hash",
	URL: "URL",
	// velociraptor_quarantine actions
	quarantine: "Quarantine (isolate)",
	remove_quarantine: "Release from quarantine",
	// velociraptor_command shells
	"Windows.System.PowerShell": "PowerShell (Windows)",
	"Windows.System.CmdShell": "cmd.exe (Windows)",
	"Linux.Sys.BashShell": "Bash (Linux)",
	// merge dedup
	off: "Keep duplicates",
	on: "Drop exact duplicates",
	// format mode (nodes.py OPTION_LABELS["format"])
	text: "Text",
	json: "JSON (values stay inside their strings)",
	// shuffle_datastore_read mode (nodes.py OPTION_LABELS)
	key: "One key",
	list: "Every key of the category"
}

/**
 * DE-7: the readable label for one option id when one is known (the backend's `option_labels`, else the fallback),
 * or null: an unknown id is shown as itself, as code, never dressed up as a label.
 */
export function knownOptionLabel(value: string, optionLabels?: Readonly<Record<string, string>> | null): string | null {
	return own(optionLabels || {}, value) ?? own(FALLBACK_OPTION_LABELS, value) ?? null
}

/**
 * The readable label for one option id — the backend's `option_labels` when present, else the fallback,
 * else the id itself. Never changes what is stored or sent: the value remains the raw id.
 */
export function optionLabel(value: string, optionLabels?: Readonly<Record<string, string>> | null): string {
	return knownOptionLabel(value, optionLabels) ?? value
}

/** Select options for an input's fixed choices: the label is a sentence, the value stays the raw id. */
export function optionSelectOptions(
	options: readonly string[] | null | undefined,
	optionLabels?: Readonly<Record<string, string>> | null
): { label: string; value: string }[] {
	return (options || []).map(o => ({ label: optionLabel(o, optionLabels), value: o }))
}
