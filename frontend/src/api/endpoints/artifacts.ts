import type { AgentRef } from "@/types/agents"
import type {
	Artifact,
	CollectResult,
	CommandResult,
	FileCollection,
	MatchingParameter,
	QuarantineResult,
	Recommendation
} from "@/types/artifacts"
import type { OsTypesFull, OsTypesLower } from "@/types/common"
import type { FlaskBaseResponse } from "@/types/flask"
import { HttpClient } from "../http-client"
import { agentParams, hostAgentParams } from "../params"

export interface ArtifactsQuery {
	os?: OsTypesLower
	hostname?: string
	/** With `hostname`: the host's agent, for when several hosts have the name. */
	agent?: AgentRef
}

export interface CollectRequest {
	hostname: string
	velociraptor_id?: string
	artifact_name: string
	data_store_only?: boolean
	parameters?: {
		env?: {
			key: string
			value: string
		}[]
	}
}

export interface CommandRequest {
	hostname: string
	velociraptor_id?: string
	command: string
	artifact_name: "Windows.System.PowerShell" | "Windows.System.CmdShell" | "Linux.Sys.BashShell"
}

export interface QuarantineRequest {
	hostname: string
	velociraptor_id?: string
	action: "quarantine" | "remove_quarantine"
	artifact_name: "Windows.Remediation.Quarantine" | "Linux.Remediation.Quarantine"
}

export interface ArtifactRecommendationRequest {
	os: OsTypesFull
	prompt: string | object
}

export interface FileCollectionByAgentRequest {
	file: string
	root_disk: string
}

export default {
	getAll(filters: ArtifactsQuery, signal?: AbortSignal) {
		let url = "/artifacts"
		let params: Record<string, string> | undefined

		if (filters.os) {
			url = `/artifacts/${filters.os}`
		}
		if (filters.hostname) {
			url = `/artifacts/hostname/${encodeURIComponent(filters.hostname)}`
			params = filters.agent && hostAgentParams(filters.agent)
		}

		return HttpClient.get<FlaskBaseResponse & { artifacts: Artifact[] }>(url, { params, signal })
	},
	getByName(artifactName: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { artifacts: Artifact[] }>(
			`/artifacts/artifact/${encodeURIComponent(artifactName)}`,
			{
				signal
			}
		)
	},
	/** A host name that several agents answer to is refused, unless `agent` says which of them. */
	collect(payload: CollectRequest, agent?: AgentRef) {
		return HttpClient.post<FlaskBaseResponse & { results: CollectResult[] }>(`/artifacts/collect`, payload, {
			params: agent && hostAgentParams(agent)
		})
	},
	command(payload: CommandRequest) {
		return HttpClient.post<FlaskBaseResponse & { results: CommandResult[] }>(`/artifacts/command`, payload)
	},
	quarantine(payload: QuarantineRequest) {
		return HttpClient.post<FlaskBaseResponse & { results: QuarantineResult[] }>(`/artifacts/quarantine`, payload)
	},
	getArtifactRecommendation(payload: ArtifactRecommendationRequest) {
		return HttpClient.post<FlaskBaseResponse & { recommendations: Recommendation[] }>(
			`/artifacts/velociraptor-artifact-recommendation`,
			payload
		)
	},
	getParameters(artifactName: string, parameterPrefix: string, signal?: AbortSignal) {
		return HttpClient.get<
			FlaskBaseResponse & {
				artifact_name: string
				parameter_prefix: string
				matching_parameters: MatchingParameter[]
				total_matches: number
			}
		>(`/artifacts/artifact/${artifactName}/parameters/${parameterPrefix}`, { signal })
	},
	collectFileFromAgent(agent: AgentRef, payload: FileCollectionByAgentRequest) {
		return HttpClient.post<FlaskBaseResponse & FileCollection>(
			`/artifacts/collect/file/agent/${agent.agent_id}`,
			payload,
			{ params: agentParams(agent) }
		)
	}
}
