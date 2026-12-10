/**
 * What D13 added to /node-types, laid over the D04 fixture (catalogSources.json predates it): typed output
 * tables for VirusTotal and OpenCTI (copied from backend domain/outputs.py), the write-backs' and change
 * actions' taints as the backend now sends them, and `accepts_type: "list"` on the Filter and Merge sources.
 * The fixture itself is never regenerated: D04's counts are pinned to it.
 */
import type { PlaybookNodeTypesResponse, PlaybookOutputField } from "@/types/playbooks.d"
import { nodeTypesData } from "./catalogSources"

export const VT_OUTPUTS: PlaybookOutputField[] = [
	{ path: "ioc", type: "string", contains: ["ip", "domain", "hash"], description: "The indicator that was looked up.", item_fields: [], optional: false },
	{ path: "last_analysis_stats", type: "object", contains: [], description: "How many VirusTotal engines gave each verdict in the last analysis.", item_fields: [], optional: false },
	{ path: "last_analysis_stats.malicious", type: "number", contains: [], description: "Engines that flagged it malicious.", item_fields: [], optional: false },
	{ path: "last_analysis_stats.suspicious", type: "number", contains: [], description: "Engines that flagged it suspicious.", item_fields: [], optional: false },
	{ path: "last_analysis_stats.confirmed-timeout", type: "number", contains: [], description: "Engines whose timeout was confirmed (file hashes only).", item_fields: [], optional: true },
	{ path: "reputation", type: "number", contains: [], description: "VirusTotal's community reputation score.", item_fields: [], optional: false },
	{ path: "tags", type: "list", contains: [], description: "VirusTotal's tags for the indicator.", item_fields: [], optional: false }
]

export const OPENCTI_OUTPUTS: PlaybookOutputField[] = [
	{ path: "id", type: "string", contains: [], description: "The observable's OpenCTI id.", item_fields: [], optional: false },
	{ path: "labels", type: "list", contains: [], description: "The observable's labels.", item_fields: ["value", "color"], optional: false },
	{ path: "score", type: "number", contains: [], description: "OpenCTI's score for the observable.", item_fields: [], optional: false }
]

/** The backend's D13 taints (only join is trusted; write-backs propagate; the change actions are untrusted). */
const D13_TAINT: Record<string, "trusted" | "untrusted" | "propagate"> = {
	alert_comment: "propagate",
	alert_status: "propagate",
	alert_tag: "propagate",
	case_from_alert: "propagate",
	alert_assign: "propagate",
	case_comment: "propagate",
	case_status: "propagate",
	alert_add_ioc: "propagate",
	velociraptor_quarantine: "untrusted",
	velociraptor_command: "untrusted",
	copilot_action: "untrusted"
}

/** The D04 fixture's node types with D13's fields laid over them. */
export function nodeTypesD13(): PlaybookNodeTypesResponse {
	const nt = nodeTypesData()
	for (const t of nt.node_types) {
		if (Object.hasOwn(D13_TAINT, t.type)) t.taint = D13_TAINT[t.type]
		if (t.type === "virustotal_ioc") t.outputs = VT_OUTPUTS.map(o => ({ ...o }))
		if (t.type === "opencti_ioc") t.outputs = OPENCTI_OUTPUTS.map(o => ({ ...o }))
		if (t.type === "join") t.outputs = []
		for (const i of t.inputs) {
			if ((t.type === "filter" && i.name === "source") || (t.type === "merge" && i.name.startsWith("source"))) i.accepts_type = "list"
			if (t.type === "virustotal_ioc" && i.name === "ioc") i.contains = ["ip", "domain", "hash"]
		}
	}
	nt.foreach_outputs = [
		{ path: "count", type: "number", contains: [], description: "How many items the block ran for.", item_fields: [], optional: false }
	]
	return nt
}
