import type { FlaskBaseResponse } from "@/types/flask"
import type {
	AvailableIntegration,
	CustomerIntegration,
	CustomerIntegrationMetaCommon,
	CustomerIntegrationMetaResponse
} from "@/types/integrations"
import { HttpClient } from "../http-client"

export interface IntegrationAuthKeyPairs {
	auth_key_name: string
	auth_value: string
}

export interface NewIntegration {
	customer_code: string
	customer_name: string
	integration_name: string
	/**
	 * Names one of several configurations of the same integration for a customer (one per Microsoft
	 * 365 tenant, say). Omit for the customer's single, unnamed instance.
	 */
	instance_name?: string | null
	integration_auth_keys: IntegrationAuthKeyPairs[]
}

export interface NewIntegrationPayload extends NewIntegration {
	integration_config: {
		auth_type: string
		config_key: string
		config_value: string
	}
}

export interface UpdateMetaAutoRequest extends Omit<CustomerIntegrationMetaCommon, "id"> {
	integration_name: string
	instance_name?: string | null
}

export type UpdateIntegrationPayload = Omit<NewIntegration, "customer_name">

/** The manual step on the Wazuh master that CoPilot cannot do through the Wazuh API. */
export interface AwsConfigNotice {
	/** The manager's log showed the aws-s3 module exit with code 23 after this deployment. */
	detected: boolean
	file_path: string
	summary: string
	steps: string[]
	/** The section to add to /root/.aws/config. */
	contents: string
}

export interface AwsProvisionResult {
	warnings: string[]
	aws_config: AwsConfigNotice | null
}

/** What a Bitdefender deploy leaves to the operator: start the connector, then send the push settings. */
export interface BitdefenderProvisionResult {
	/** The connector's docker compose file on the CoPilot host. */
	compose_file: string | null
	/** Where GravityZone will push events: the connector, as GravityZone must reach it. */
	receiver_url: string | null
	warnings: string[]
}

export interface BitdefenderPushSettingsResult {
	/** The URL GravityZone now pushes events to. */
	receiver_url: string
}

export default {
	// #region Integrations
	getAvailableIntegrations(signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { available_integrations: AvailableIntegration[] }>(
			`/integrations/available_integrations`,
			{ signal }
		)
	},
	getAvailableIntegration(integrationId: number, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { available_integration: AvailableIntegration }>(
			`/integrations/available_integrations/${integrationId}`,
			{ signal }
		)
	},
	getMetaAuto(customerCode: string, integrationName: string, instanceName?: string | null, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & CustomerIntegrationMetaResponse>(
			`/integrations/meta_auto/${customerCode}/${integrationName}`,
			{ params: instanceName ? { instance_name: instanceName } : undefined, signal }
		)
	},
	getCustomerIntegrations(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { available_integrations: CustomerIntegration[] }>(
			`/integrations/customer_integrations/${customerCode}`,
			{ signal }
		)
	},
	createIntegration(props: NewIntegration) {
		const payload: NewIntegrationPayload = {
			...props,
			integration_config: {
				auth_type: "Wazuh",
				config_key: "endpoint",
				config_value: "not applicable"
			}
		}
		return HttpClient.post<FlaskBaseResponse>(`/integrations/create_integration`, payload)
	},
	updateIntegration(payload: UpdateIntegrationPayload) {
		return HttpClient.put<FlaskBaseResponse & { additional_info: string | null }>(
			`/integrations/update_integration/${payload.customer_code}`,
			payload
		)
	},
	updateMetaAuto(payload: UpdateMetaAutoRequest) {
		return HttpClient.put<FlaskBaseResponse>(`/integrations/update_meta_auto`, payload)
	},
	deleteIntegration(customerCode: string, integrationName: string, instanceName?: string | null) {
		return HttpClient.delete<FlaskBaseResponse & { additional_info: string | null }>(
			`/integrations/delete_integration`,
			{
				data: {
					customer_code: customerCode,
					integration_name: integrationName,
					instance_name: instanceName ?? null
				}
			}
		)
	},
	// #endregion

	// #region Provision
	awsProvision(customerCode: string, instanceName?: string | null) {
		return HttpClient.post<FlaskBaseResponse & AwsProvisionResult>(`/aws/provision`, {
			customer_code: customerCode,
			integration_name: "AWS",
			instance_name: instanceName ?? null
		})
	},
	office365Provision(customerCode: string, integrationName: string, instanceName?: string | null) {
		return HttpClient.post<FlaskBaseResponse>(`/office365/provision`, {
			customer_code: customerCode,
			integration_name: integrationName || "Office365",
			instance_name: instanceName ?? null
		})
	},
	mimecastProvision(customerCode: string, integrationName: string) {
		return HttpClient.post<FlaskBaseResponse>(`/mimecast/provision`, {
			customer_code: customerCode,
			integration_name: integrationName || "Mimecast"
		})
	},
	crowdstrikeProvision(customerCode: string, integrationName: string) {
		return HttpClient.post<FlaskBaseResponse>(`/crowdstrike/provision`, {
			customer_code: customerCode,
			integration_name: integrationName || "Crowdstrike",
			hot_data_retention: 30,
			index_replicas: 0
		})
	},
	duoProvision(customerCode: string, integrationName: string) {
		return HttpClient.post<FlaskBaseResponse>(`/duo/provision`, {
			customer_code: customerCode,
			integration_name: integrationName || "Duo",
			time_interval: 15
		})
	},
	acronisProvision(customerCode: string) {
		return HttpClient.post<FlaskBaseResponse>(`/acronis/provision`, {
			customer_code: customerCode,
			integration_name: "Acronis",
			time_interval: 5
		})
	},
	darktraceProvision(customerCode: string, integrationName: string) {
		return HttpClient.post<FlaskBaseResponse>(`/darktrace/provision`, {
			customer_code: customerCode,
			integration_name: integrationName || "Darktrace",
			time_interval: 15
		})
	},
	bitdefenderProvision(customerCode: string, integrationName: string) {
		return HttpClient.post<FlaskBaseResponse & BitdefenderProvisionResult>(`/bitdefender/provision`, {
			customer_code: customerCode,
			integration_name: integrationName || "BitDefender",
			hot_data_retention: 30,
			index_replicas: 0
		})
	},
	/**
	 * Tells the customer's GravityZone to push events to its Bitdefender connector. GravityZone checks the
	 * connector before it saves anything, so this runs once the connector is up, never during the deploy.
	 */
	bitdefenderPushSettings(customerCode: string) {
		return HttpClient.post<FlaskBaseResponse & BitdefenderPushSettingsResult>(`/bitdefender/push-settings`, {
			customer_code: customerCode
		})
	},
	catoProvision(customerCode: string, integrationName: string) {
		return HttpClient.post<FlaskBaseResponse>(`/cato/provision`, {
			customer_code: customerCode,
			integration_name: integrationName || "Cato",
			time_interval: 15
		})
	},
	defenderForEndpointProvision(customerCode: string, integrationName: string) {
		return HttpClient.post<FlaskBaseResponse>(`/defender_for_endpoint/provision`, {
			customer_code: customerCode,
			integration_name: integrationName || "DefenderForEndpoint"
		})
	},
	socfortressMdrProvision(customerCode: string, integrationName: string) {
		return HttpClient.post<FlaskBaseResponse>(`/socfortress_mdr/provision`, {
			customer_code: customerCode,
			integration_name: integrationName || "SOCFortress MDR"
		})
	}
	// #endregion
}
