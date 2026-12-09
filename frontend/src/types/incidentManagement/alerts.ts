import type { AssetCriticality } from "../agents"
import type { Case, CaseSeverity } from "./cases"

export type AlertsFilter =
	| { status: AlertStatus }
	| { assetName: string }
	| { assignedTo: string }
	| { tag: string | string[] }
	| { title: string }
	| { customerCode: string }
	| { source: string }
	| { source: string }
	| { iocValue: string }
	| { verdict: AlertVerdictFilter }
	| { verdictReason: FalsePositiveReason }
	| { severity: AlertSeverity[] }
	| { priority: AlertPriority[] }
	/** Two local calendar days (`YYYY-MM-DD`), both included. */
	| { opened: string[] }
	| { escalated: "true" | "false" }
	| { linkedToCase: "true" | "false" }

export interface Alert {
	id: number
	alert_creation_time: Date
	alert_description: string
	alert_name: string
	assigned_to: null | string
	customer_code: string
	source: string
	status: AlertStatus
	time_closed: Date | null
	comments: AlertComment[]
	assets: AlertAsset[]
	tags: AlertTag[]
	linked_cases: Omit<Case, "alerts">[]
	iocs: AlertIOC[]
	/** Effective severity: the source's, or the deployment default when it gave none (#1322). Absent from older servers. */
	severity?: AlertSeverity | null
	/**
	 * P1 (act first) to P5, from the severity and the highest criticality of the agents its assets are (#1412):
	 * a Critical asset raises it a step; it is lowered a step only when every asset is Low. Worked out when read.
	 * Absent from older servers.
	 */
	priority?: AlertPriority | null
	/** Whether an asset's criticality moved the priority a step from the severity's. */
	priority_change?: AlertPriorityChange | null
	/** The level of the agent that decided the priority; null for Not set or no agent. */
	asset_criticality?: AssetCriticality | null
	/** Why, in a sentence. It can name an asset as the source sent it: text, never markup. */
	priority_reason?: string | null
	/** Raised for priority handling (`PUT /alert/escalated`); filterable since #1331. */
	escalated?: boolean
	verdict: AlertVerdict | null
	verdict_reason: FalsePositiveReason | null
	verdict_note: string | null
	verdict_by: string | null
	verdict_at: Date | null
}

export interface AlertIOC {
	id: number
	description: string
	type: string
	value: string
}

/** `PENDING_CUSTOMER`: the SOC waits on the customer and the item's SLA clocks are stopped. */
export type AlertStatus = "OPEN" | "CLOSED" | "IN_PROGRESS" | "PENDING_CUSTOMER"

/** The severity vocabulary shared by alerts and cases (`alert_severity.SEVERITY_LEVELS`). */
export type AlertSeverity = CaseSeverity

/** An alert's priority (`alert_priority.PRIORITIES`), P1 first. */
export type AlertPriority = "P1" | "P2" | "P3" | "P4" | "P5"

export type AlertPriorityChange = "raised" | "lowered"

/** An analyst's triage verdict. `null` on an alert means untriaged — a distinct, meaningful state. */
export type AlertVerdict = "TRUE_POSITIVE" | "FALSE_POSITIVE"

/** `UNTRIAGED` is selectable as a filter but is never a stored verdict. */
export type AlertVerdictFilter = AlertVerdict | "UNTRIAGED"

export type FalsePositiveReason =
	"EXPECTED_ACTIVITY" | "KNOWN_APPLICATION" | "AUTHORIZED_USER" | "RULE_TOO_SENSITIVE" | "OTHER"

export interface AlertAsset {
	id: number
	/** The agent matched among the alert's own customer's agents, as it is now; null when none is. */
	agent_id: string | null
	alert_context_id: number
	alert_linked: number
	asset_name: string
	customer_code: string
	index_id: string
	index_name: string
	/** The matched agent's Velociraptor client. */
	velociraptor_id: string | null
}

export interface AlertComment {
	id: number
	alert_id: number
	comment: string
	created_at: Date
	user_name: string
}

export interface AlertTag {
	id: number
	tag: string
}

export interface AlertContext {
	id: number
	source: string
	context: AlertContextDetails
}

export interface AlertContextDetails {
	[key: string]: string | string[] | number | object
	process_name: string[]
}

export interface AlertDetails {
	asset_type_id: null | number
	ioc_value: null | string
	ioc_type: null | string
	time_field: string
	syslog_type: string
	_index: string
	_version: number
	_id: string
	_source: {
		[key: string]: string | string[] | number | object
	}
}

export interface AlertTimeline {
	_index: string
	_id: string
	_score: number
	_source: {
		rule_description: string
		timestamp: string
		[key: string]: string | string[] | number | object
	}
}
