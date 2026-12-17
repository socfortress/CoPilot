// Correlation engine read-API shapes — mirror backend app/correlation/schema + domain/serialize.

export interface CorrelationRunManifest {
	schema_version: number
	run_id: string
	customer_code: string
	created_at: string
	incident_count: number
	incident_ids: number[]
	alert_count?: number | null
	alert_id_min?: number | null
	alert_id_max?: number | null
}

export interface CorrelationIncidentSummary {
	schema_version?: number
	run_id?: string
	incident_id: number
	fingerprint?: string
	customer_code?: string
	first_seen?: string
	last_seen?: string
	alert_count?: number
	group_count?: number
	subjects: string[]
	detections: string[]
	tactics: string[]
	score?: number | null
	band?: string | null
	copilot_alert_ids: number[]
	followup_hits?: number | null
}

export interface CorrelationScoreFactor {
	name: string
	points: number
	detail?: string | null
}

export interface CorrelationScore {
	score: number
	band: string
	factors: CorrelationScoreFactor[]
}

export interface CorrelationGroup {
	id: number
	subject: string
	subject_via?: string | null
	detection: { key: string; title: string; rule?: string | null; search?: string | null }
	actor?: string | null
	alert_count: number
	first_seen: string
	last_seen: string
	severity?: string | null
	families: string[]
	tactics: string[]
	techniques: string[]
	seeds: string[]
	copilot_alert_ids: number[]
	/**
	 * One representative raw log that fired this detection (the most recent occurrence's full
	 *  event, flattened and value-clipped), plus `_copilot_alert_id` linking to the real alert.
	 *  The full set of logs lives on the alerts in `copilot_alert_ids`.
	 */
	sample_event?: Record<string, unknown> | null
}

export interface CorrelationLink {
	a: number
	b: number
	type: string
	key: string
	at: string
	strength: number
}

export interface CorrelationFollowupResult {
	rule_id: string
	name: string
	source: string
	reason?: string | null
	priority: number
	expensive: boolean
	pivot_on: string[]
	window?: string | null
	query: string
	hits: number
	error?: string | null
	samples: Record<string, unknown>[]
}

export interface CorrelationFollowup {
	incident_id: number
	customer_code: string
	scope: string
	seeds: string[]
	result_count: number
	with_hits: number
	results: CorrelationFollowupResult[]
}

/**
 * A host/user/IP the incident is about, with a ready Lucene query that matches it across every
 *  source's field names — the UI turns each into a scoped jump to Event Search.
 */
export interface CorrelationPivot {
	type: "host" | "user" | "ip"
	value: string
	query: string
}

export interface CorrelationIncident {
	schema_version: number
	run_id?: string | null
	incident_id: number
	fingerprint?: string | null
	customer_code: string
	first_seen: string
	last_seen: string
	alert_count: number
	group_count: number
	subjects: string[]
	detections: string[]
	tactics: string[]
	families: string[]
	copilot_alert_ids: number[]
	pivots?: CorrelationPivot[]
	groups: CorrelationGroup[]
	links: CorrelationLink[]
	score?: CorrelationScore | null
	followup?: CorrelationFollowup | null
}

export interface CorrelationCoverage {
	total_rules: number
	with_related_rules: number
	with_enrichment_searches: number
	with_both: number
	with_neither: number
	total_related_rules: number
	total_enrichment_searches: number
	expensive_rules: number
	pivot_counts: Record<string, number>
	window_counts: Record<string, number>
}

export interface CorrelationAlertIncident {
	found: boolean
	run_id: string | null
	incident: CorrelationIncident | null
	/** Whether the scheduled engine runs on this CoPilot (CORRELATION_ENGINE_ENABLED). Absent from an older backend. */
	engine_enabled?: boolean
	/** How many days of alerts each run correlates. */
	window_days?: number
	/** How often the engine runs. */
	interval_minutes?: number
}
