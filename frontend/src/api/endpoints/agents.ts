import type {
	Agent,
	AgentArtifactData,
	AgentRef,
	AgentSca,
	AgentVulnerabilities,
	AssetContext,
	AssetContextOptions,
	AssetContextPayload,
	AssetContextSummary,
	AssetCriticality,
	AssetImportResult,
	AssetImportReview,
	AssetTag,
	BulkDeleteAgentRequest,
	BulkDeleteAgentsResponse,
	BulkDeleteFilterRequest,
	BulkEditRequest,
	BulkEditResult,
	BulkEditReview,
	CriticalityResult,
	OutdatedVelociraptorAgents,
	OutdatedWazuhAgents,
	ScaPolicyResult
} from "@/types/agents"
import type { FlaskBaseResponse } from "@/types/flask"
import { HttpClient } from "../http-client"
import { agentParams, searchLimitParams } from "../params"

export interface AgentPayload {
	velociraptor_id: string
}

export interface GetAgentsQuery {
	agentId?: string
	customerCodes?: string[]
	/** Server-side substring match on hostname, label, IP, or agent id. */
	search?: string
	/** Cap the number of returned agents (used by the search palette). */
	limit?: number
	/** Any of these levels; `not_set` for agents nobody has assessed (#1410). */
	criticality?: (AssetCriticality | "not_set")[]
	/** The asset context's role, exactly (ignoring case). */
	role?: string
	/** Every one of these tags: `key`, or `key=value`. */
	tags?: string[]
}

export interface AgentArtifactsQuery {
	agent: AgentRef
	flowId?: string
}

export type VulnerabilitySeverityType = "Low" | "Medium" | "High" | "Critical" | "All"

function assetListForm(file: File, onlyMissing: boolean): FormData {
	const form = new FormData()
	form.append("file", file)
	form.append("only_missing", String(onlyMissing))
	return form
}

export default {
	getAgents(query: GetAgentsQuery, signal?: AbortSignal) {
		const url = `/agents${query.agentId ? `/${query.agentId}` : ""}`

		const params: Record<string, number | string | string[]> = {
			...(query.customerCodes?.length ? { customer_codes: query.customerCodes } : {}),
			...(query.criticality?.length ? { criticality: query.criticality } : {}),
			...(query.role?.trim() ? { role: query.role.trim() } : {}),
			...(query.tags?.length ? { tag: query.tags } : {}),
			...searchLimitParams(query)
		}

		const requestConfig = {
			...(Object.keys(params).length ? { params, paramsSerializer: { indexes: null } } : {}),
			signal
		}

		return HttpClient.get<FlaskBaseResponse & { agents: Agent[] }>(url, requestConfig)
	},
	/**
	 * Low, Medium, High or Critical; null for Not set (#1410), which hands the agent to the criticality rules:
	 * the answer is the level it has then. `customerCode` picks one customer's agent where two customers'
	 * agents share the id, as the agent list can show them side by side.
	 */
	setCriticality(agentId: string, criticality: AssetCriticality | null, customerCode?: string | null) {
		return HttpClient.put<FlaskBaseResponse & CriticalityResult>(
			`/agents/${agentId}/criticality`,
			{ criticality },
			customerCode ? { params: { customer_code: customerCode } } : undefined
		)
	},
	getAssetContext(agentId: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { asset_context: AssetContext }>(`/agents/${agentId}/asset-context`, {
			signal
		})
	},
	/** A 409 means the context changed after `expected_version` was read. */
	saveAssetContext(agentId: string, payload: AssetContextPayload) {
		return HttpClient.put<FlaskBaseResponse & { asset_context: AssetContext }>(
			`/agents/${agentId}/asset-context`,
			payload
		)
	},
	/** Clears the role, services, owner, business unit, notes and tags. The criticality stays, unless a rule gave it for a tag. */
	clearAssetContext(agentId: string) {
		return HttpClient.delete<FlaskBaseResponse & { asset_context: AssetContext }>(
			`/agents/${agentId}/asset-context`
		)
	},
	addAssetTag(agentId: string, tag: AssetTag) {
		return HttpClient.post<FlaskBaseResponse & { asset_context: AssetContext }>(
			`/agents/${agentId}/asset-context/tags`,
			tag.value ? tag : { key: tag.key }
		)
	},
	removeAssetTag(agentId: string, tagId: number) {
		return HttpClient.delete<FlaskBaseResponse & { asset_context: AssetContext }>(
			`/agents/${agentId}/asset-context/tags/${tagId}`
		)
	},
	/** Every visible agent with asset context or tags (no notes), for the agent lists. */
	getAssetContextSummaries(customerCodes?: string[], signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { summaries: AssetContextSummary[] }>(
			`/agents/asset-context/summaries`,
			{
				params: customerCodes?.length ? { customer_codes: customerCodes } : undefined,
				paramsSerializer: { indexes: null },
				signal
			}
		)
	},
	getAssetContextOptions(customerCodes?: string[], signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & AssetContextOptions>(`/agents/asset-context/options`, {
			params: customerCodes?.length ? { customer_codes: customerCodes } : undefined,
			paramsSerializer: { indexes: null },
			signal
		})
	},
	/** What an edit of many agents (#1430) would change. Writes nothing. */
	previewBulkEdit(payload: BulkEditRequest, signal?: AbortSignal) {
		return HttpClient.post<FlaskBaseResponse & { review: BulkEditReview }>(
			`/agents/asset-context/bulk/preview`,
			payload,
			{ signal }
		)
	},
	/** All of it or nothing: a 409 means an agent changed since the review, or is in use. */
	bulkEdit(payload: BulkEditRequest & { review: string }) {
		return HttpClient.post<FlaskBaseResponse & BulkEditResult>(`/agents/asset-context/bulk`, payload)
	},
	/** The customer's agents as an asset list to fill in (#1430): a CSV without tags or notes. */
	downloadAssetListTemplate(customerCode: string) {
		return HttpClient.get<Blob>(`/agents/asset-context/import/template`, {
			params: { customer_code: customerCode },
			responseType: "blob"
		})
	},
	/** What an asset list (CSV) would change on the customer's agents, and the rows it leaves out. Writes nothing. */
	previewAssetImport(customerCode: string, file: File, onlyMissing: boolean, signal?: AbortSignal) {
		return HttpClient.post<FlaskBaseResponse & { review: AssetImportReview }>(
			`/agents/asset-context/import/preview`,
			assetListForm(file, onlyMissing),
			{ params: { customer_code: customerCode }, headers: { "Content-Type": "multipart/form-data" }, signal }
		)
	},
	/** The same file as the preview, and its `review`: all of it or nothing, a 409 when an agent changed since. */
	importAssetList(customerCode: string, file: File, onlyMissing: boolean, review: string) {
		const form = assetListForm(file, onlyMissing)
		form.append("review", review)
		return HttpClient.post<FlaskBaseResponse & AssetImportResult>(`/agents/asset-context/import`, form, {
			params: { customer_code: customerCode },
			headers: { "Content-Type": "multipart/form-data" }
		})
	},
	/**
	 * Delete one agent. An agent id is unique per Wazuh manager only (#1414): the customer and host
	 * name say which agent, and the backend refuses an id that more than one agent answers to.
	 */
	deleteAgent(agent: AgentRef) {
		return HttpClient.delete<FlaskBaseResponse>(`/agents/${agent.agent_id}/delete`, { params: agentParams(agent) })
	},
	/**
	 * Bulk delete agents, each named by its id, customer and host name
	 * @param agents - The agents to delete
	 */
	bulkDeleteAgents(agents: AgentRef[]) {
		const payload: BulkDeleteAgentRequest = { agents }
		return HttpClient.post<FlaskBaseResponse & BulkDeleteAgentsResponse>(`/agents/bulk/delete`, payload)
	},
	/**
	 * Bulk delete agents based on filter conditions
	 * At least one filter must be specified
	 * @param filters - Filter conditions (customer_code, status, disconnected_days)
	 */
	bulkDeleteAgentsByFilter(filters: BulkDeleteFilterRequest) {
		return HttpClient.post<FlaskBaseResponse & BulkDeleteAgentsResponse>(`/agents/bulk/delete/filter`, filters)
	},
	syncAgents() {
		return HttpClient.post<FlaskBaseResponse>(`/agents/sync`)
	},
	syncVulnerabilities(customerCode: string) {
		return HttpClient.post<FlaskBaseResponse>(`/agents/sync/vulnerabilities/${customerCode}`)
	},
	agentVulnerabilities(agentId: string, severity: VulnerabilitySeverityType, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { vulnerabilities: AgentVulnerabilities[] }>(
			`/agents/${agentId}/vulnerabilities/${severity}`,
			signal ? { signal } : {}
		)
	},
	agentVulnerabilityByCve(
		query: { agentId: string; cve: string; params?: { package?: string; version?: string } },
		signal?: AbortSignal
	) {
		// dedicated single-CVE lookup — the severity list endpoint scrolls every
		// vulnerability document of the agent and takes minutes on real data
		return HttpClient.get<FlaskBaseResponse & { vulnerabilities: AgentVulnerabilities[] }>(
			`/agents/${query.agentId}/vulnerabilities/cve/${encodeURIComponent(query.cve)}`,
			{ params: query.params ?? {}, signal }
		)
	},
	agentVulnerabilitiesDownload(agentId: string, severity: VulnerabilitySeverityType, signal?: AbortSignal) {
		return HttpClient.get<string>(`/agents/${agentId}/csv/vulnerabilities/${severity}`, { signal })
	},
	getSocCases(agentId: string | number, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { case_ids: number[] }>(
			`/agents/${agentId}/soc_cases`,
			signal ? { signal } : {}
		)
	},
	getSCA(query: { agentId: string | number; policyId?: string }, signal?: AbortSignal) {
		// policyId narrows the Wazuh query to one policy — the detail view must not
		// pull the agent's whole SCA list just to render a single one
		return HttpClient.get<FlaskBaseResponse & { sca: AgentSca[] }>(`/agents/${query.agentId}/sca`, {
			params: query.policyId ? { policy_id: query.policyId } : {},
			signal
		})
	},
	getSCAResults(query: { agentId: string | number; policyId: string; checkId?: number }, signal?: AbortSignal) {
		// checkId narrows the Wazuh query to one check — the check detail view must
		// not pull the policy's whole check list just to render a single one
		return HttpClient.get<FlaskBaseResponse & { sca_policy_results: ScaPolicyResult[] }>(
			`/agents/${query.agentId}/sca/${query.policyId}`,
			{
				params: query.checkId != null ? { check_id: query.checkId } : {},
				signal
			}
		)
	},
	scaResultsDownload(agentId: string | number, policyId: string, signal?: AbortSignal) {
		return HttpClient.get<Blob>(`/agents/${agentId}/csv/sca/${policyId}`, { responseType: "blob", signal })
	},
	/** Set the agent's Velociraptor ID by hand and pin it. `warning`: another agent has that client too. */
	updateAgent(agent: AgentRef, payload: AgentPayload) {
		return HttpClient.put<FlaskBaseResponse & { warning?: string | null }>(
			`/agents/${agent.agent_id}/update`,
			{},
			{
				params: {
					velociraptor_id: payload.velociraptor_id,
					...agentParams(agent)
				}
			}
		)
	},
	unpinAgentVelociraptorId(agent: AgentRef) {
		return HttpClient.put<FlaskBaseResponse>(
			`/agents/${agent.agent_id}/velociraptor/unpin`,
			{},
			{ params: agentParams(agent) }
		)
	},
	upgradeWazuhAgent(agentId: string) {
		return HttpClient.post<FlaskBaseResponse>(`/agents/${agentId}/wazuh/upgrade`)
	},
	// Agent Data Store / Artifact Collection Methods
	/** List all artifact files for a specific agent. */
	listAgentArtifacts(query: AgentArtifactsQuery, signal?: AbortSignal) {
		const params = { ...agentParams(query.agent), ...(query.flowId ? { flow_id: query.flowId } : {}) }
		return HttpClient.get<
			FlaskBaseResponse & {
				data: AgentArtifactData[]
				total: number
			}
		>(`/agent_data_store/agent/${query.agent.agent_id}/artifacts`, signal ? { signal, params } : { params })
	},

	/**
	 * Get details of a specific artifact file
	 * @param agentId - The agent ID
	 * @param artifactId - The artifact ID
	 * @param signal - Optional AbortSignal for request cancellation
	 */
	getAgentArtifactDetails(agentId: string, artifactId: number, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { data: AgentArtifactData | null }>(
			`/agent_data_store/agent/${agentId}/artifacts/${artifactId}`,
			signal ? { signal } : {}
		)
	},

	/**
	 * Download a specific artifact file
	 * @param agentId - The agent ID
	 * @param artifactId - The artifact ID
	 * @returns Promise with Blob response
	 */
	downloadAgentArtifact(agentId: string, artifactId: number, signal?: AbortSignal) {
		return HttpClient.get<Blob>(`/agent_data_store/agent/${agentId}/artifacts/${artifactId}/download`, {
			responseType: "blob",
			signal
		})
	},

	/**
	 * Delete a specific artifact file
	 * @param agentId - The agent ID
	 * @param artifactId - The artifact ID
	 */
	deleteAgentArtifact(agentId: string, artifactId: number) {
		return HttpClient.delete<FlaskBaseResponse>(`/agent_data_store/agent/${agentId}/artifacts/${artifactId}`)
	},

	// IGNORE AT THE MOMENT !
	/** @deprecated */
	agentsWazuhOutdated(signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { outdated_wazuh_agents: OutdatedWazuhAgents }>(
			`/agents/wazuh/outdated`,
			{ signal }
		) // Include the outdated Wazuh agents
	},
	// IGNORE AT THE MOMENT !
	/** @deprecated */
	agentsVelociraptorOutdated(signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { outdated_velociraptor_agents: OutdatedVelociraptorAgents }>(
			`/agents/velociraptor/outdated`,
			{ signal }
		) // Include the outdated Velociraptor agents
	}
}
