import type {
	CorrelationAlertIncident,
	CorrelationCoverage,
	CorrelationIncident,
	CorrelationIncidentSummary,
	CorrelationRunManifest,
	CorrelationSimulateResult
} from "@/types/correlation.d"
import { HttpClient } from "../http-client"

const BASE = "/correlation"

export default {
	/** Deployment-wide coverage of the correlation: blocks across the CoPilot Searches corpus. */
	coverage() {
		return HttpClient.get<CorrelationCoverage>(`${BASE}/coverage`)
	},
	/** Correlation runs for a customer, newest first (a run = one correlate() pass). */
	listRuns(customerCode: string) {
		return HttpClient.get<CorrelationRunManifest[]>(`${BASE}/${customerCode}/runs`)
	},
	/** One run's manifest (counts, span, incident ids). */
	getRun(customerCode: string, runId: string) {
		return HttpClient.get<CorrelationRunManifest>(`${BASE}/${customerCode}/runs/${runId}`)
	},
	/** The incidents of a run as light summary rows. */
	listIncidents(customerCode: string, runId: string) {
		return HttpClient.get<CorrelationIncidentSummary[]>(`${BASE}/${customerCode}/runs/${runId}/incidents`)
	},
	/** A run's incidents as the analyst worklist: most urgent first (band, score, oldest). */
	triage(customerCode: string, runId: string) {
		return HttpClient.get<CorrelationIncidentSummary[]>(`${BASE}/${customerCode}/runs/${runId}/triage`)
	},
	/** One incident in full: groups, links, score with factors, and the embedded follow-up hunt. */
	getIncident(customerCode: string, runId: string, incidentId: number) {
		return HttpClient.get<CorrelationIncident>(`${BASE}/${customerCode}/runs/${runId}/incidents/${incidentId}`)
	},
	/** The correlation incident this alert is part of (its fused siblings, links, score), or found=false. */
	incidentForAlert(customerCode: string, alertId: number) {
		return HttpClient.get<CorrelationAlertIncident>(`${BASE}/${customerCode}/alert/${alertId}`)
	},
	/** DEMO (admin): fabricate a realistic incident, run the engine, persist a run. */
	simulate(customerCode: string) {
		return HttpClient.post<CorrelationSimulateResult>(`${BASE}/${customerCode}/simulate`)
	}
}
