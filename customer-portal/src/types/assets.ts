export interface Asset {
	asset_name: string
	/** The agent matched among the alert's own customer's agents, as it is now; null when none is. */
	agent_id: string | null
	customer_code: string
	index_id: string
	alert_linked: number
	id: number
	alert_context_id: number
	/** The matched agent's Velociraptor client. */
	velociraptor_id: string | null
	index_name: string
}
