import type { FlaskBaseResponse } from "@/types/flask"
import type {
	VulnerabilityFilters,
	VulnerabilityReportDeleteResponse,
	VulnerabilityReportGenerateBackgroundResponse,
	VulnerabilityReportGenerateRequest,
	VulnerabilityReportGenerateResponse,
	VulnerabilityReportListResponse,
	VulnerabilitySearchQuery,
	VulnerabilitySearchResponse,
	VulnerabilitySummaryResponse
} from "@/types/vulnerabilities"
import { HttpClient } from "../http-client"

function filterParams(filters: VulnerabilityFilters) {
	return {
		customer_codes: filters.customer_codes,
		agent_name: filters.agent_name,
		severity: filters.severity,
		cve_id: filters.cve_id,
		package_name: filters.package_name,
		criticality: filters.criticality,
		tag: filters.tags,
		epss_min: filters.epss_min
	}
}

export default {
	/**
	 * Search vulnerabilities directly from Wazuh indexer with filtering and pagination
	 */
	searchVulnerabilities(query: VulnerabilitySearchQuery, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & VulnerabilitySearchResponse>(`/vulnerabilities/search`, {
			params: {
				...filterParams(query),
				sort_by: query.sort_by,
				group_by: query.group_by,
				page: query.page || 1,
				page_size: query.page_size || 50,
				include_epss: query.include_epss !== false
			},
			paramsSerializer: { indexes: null },
			signal
		})
	},

	/**
	 * Count everything a search with these filters matches
	 */
	summarizeVulnerabilities(filters: VulnerabilityFilters, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & VulnerabilitySummaryResponse>(`/vulnerabilities/search/summary`, {
			params: filterParams(filters),
			paramsSerializer: { indexes: null },
			signal
		})
	},

	/**
	 * Generate a vulnerability report (synchronous)
	 */
	generateReport(request: VulnerabilityReportGenerateRequest) {
		return HttpClient.post<FlaskBaseResponse & VulnerabilityReportGenerateResponse>(
			`/vulnerabilities/reports/generate`,
			request
		)
	},

	/**
	 * Generate a vulnerability report (background task)
	 */
	generateReportBackground(request: VulnerabilityReportGenerateRequest) {
		return HttpClient.post<FlaskBaseResponse & VulnerabilityReportGenerateBackgroundResponse>(
			`/vulnerabilities/reports/generate/background`,
			request
		)
	},

	/**
	 * List all vulnerability reports
	 */
	listReports(customerCodes: string[] | null, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & VulnerabilityReportListResponse>(`/vulnerabilities/reports`, {
			params: customerCodes?.length ? { customer_codes: customerCodes } : undefined,
			paramsSerializer: { indexes: null },
			signal
		})
	},

	/**
	 * Download a vulnerability report
	 */
	downloadReport(reportId: number, signal?: AbortSignal) {
		return HttpClient.get<Blob>(`/vulnerabilities/reports/${reportId}/download`, { responseType: "blob", signal })
	},

	/**
	 * Delete a vulnerability report
	 */
	deleteReport(reportId: number) {
		return HttpClient.delete<FlaskBaseResponse & VulnerabilityReportDeleteResponse>(
			`/vulnerabilities/reports/${reportId}`
		)
	}
}
