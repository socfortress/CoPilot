import type { AgentRef } from "@/types/agents"

/** Says which agent an id in the path means when several carry it (#1414): its customer and host name. */
export function agentParams(agent: AgentRef): Record<string, string> {
	const params: Record<string, string> = {}
	if (agent.customer_code) params.customer_code = agent.customer_code
	if (agent.hostname) params.hostname = agent.hostname
	return params
}

/** Says which host a host name means when several have it: the host's agent. */
export function hostAgentParams(agent: AgentRef): Record<string, string> {
	const params: Record<string, string> = { agent_id: agent.agent_id }
	if (agent.customer_code) params.customer_code = agent.customer_code
	return params
}

/** Builds the `?search=&limit=` query params shared by every search-palette endpoint. */
export function searchLimitParams(query: { search?: string; limit?: number }): Record<string, number | string> {
	const params: Record<string, number | string> = {}
	if (query.search) params.search = query.search
	if (query.limit !== undefined) params.limit = query.limit
	return params
}
