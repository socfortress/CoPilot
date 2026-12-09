import type { DialogApiInjection } from "naive-ui/es/dialog/src/DialogProvider"
import type { MessageApiInjection } from "naive-ui/es/message/src/MessageProvider"
import type { ApiError } from "@/types/common"
import type { CustomerIntegration } from "@/types/integrations"
import { h } from "vue"
import Api from "@/api"
import { getApiErrorMessage } from "@/utils"

/**
 * Integrations a customer may configure more than once, each configuration labelled by
 * `instance_name`. Mirrors `MULTI_INSTANCE_INTEGRATIONS` in `app/integrations/routes.py` — the
 * backend is what enforces it; this list only decides whether the UI offers to add another one.
 */
export const MULTI_INSTANCE_INTEGRATIONS = ["Office365", "AWS"]

export function isMultiInstanceIntegration(integrationName: string): boolean {
	return MULTI_INSTANCE_INTEGRATIONS.includes(integrationName)
}

/** Placeholder for the instance-name field: what an instance *is* differs per integration. */
const INSTANCE_NAME_PLACEHOLDERS: Record<string, string> = {
	Office365: "e.g. company.onmicrosoft.com",
	AWS: "e.g. production (one instance per AWS account and bucket)"
}

export function instanceNamePlaceholder(integrationName: string): string {
	return INSTANCE_NAME_PLACEHOLDERS[integrationName] ?? "e.g. production"
}

/**
 * Auth keys an integration accepts empty. Every other key is required, as before. Mirrors what the
 * backend's provisioning schema treats as optional (`app/integrations/aws/schema/provision.py`).
 */
const OPTIONAL_AUTH_KEYS: Record<string, string[]> = {
	AWS: ["AWS_ACCOUNT_ALIAS", "AWS_ORGANIZATION_ID", "ONLY_LOGS_AFTER"]
}

export function isOptionalAuthKey(integrationName: string, authKeyName: string): boolean {
	return OPTIONAL_AUTH_KEYS[integrationName]?.includes(authKeyName) ?? false
}

/**
 * The only auth keys whose values the API returns: each names a tenant, account, application, host,
 * port, URL, bucket, user or setting. Every other key is write-only (a client secret, an API key,
 * a token, a password, a key added later): the API sends `REDACTED_AUTH_VALUE` instead, and an
 * update that sends that placeholder (or nothing) back keeps the stored value. Mirrors
 * `READABLE_AUTH_KEYS` in `app/integrations/schema.py` (a backend test compares the two).
 */
export const READABLE_AUTH_KEYS = [
	"TENANT_ID",
	"CLIENT_ID",
	"API_TYPE",
	"APP_ID",
	"EMAIL_ADDRESS",
	"API_DOMAIN",
	"API_URL",
	"API_ID",
	"ORGANIZATION_KEY",
	"BASE_URL",
	"SYSLOG_PORT",
	"API_HOSTNAME",
	"HOST",
	"PORT",
	"BASIC_AUTH_USERNAME",
	"WEBSERVER_HOSTNAME",
	"WEBSERVER_PORT",
	"GRAYLOG_PORT",
	"ACCOUNT_ID",
	"EVENT_TYPES",
	"EVENT_SUB_TYPES",
	"ACCESS_KEY_ID",
	"AWS_ACCOUNT_ID",
	"AWS_ACCOUNT_ALIAS",
	"AWS_ORGANIZATION_ID",
	"BUCKET_NAME",
	"SERVICES",
	"ONLY_LOGS_AFTER"
]
export const REDACTED_AUTH_VALUE = "********"

export function isWriteOnlyAuthKey(authKeyName: string): boolean {
	return !READABLE_AUTH_KEYS.includes(authKeyName)
}

/** Placeholders that explain a key's format where its name alone does not. */
const AUTH_KEY_HINTS: Record<string, Record<string, string>> = {
	AWS: {
		ACCESS_KEY_ID: "AKIA…",
		AWS_ACCOUNT_ID: "12-digit account ID",
		AWS_ACCOUNT_ALIAS: "Optional label for the account",
		AWS_ORGANIZATION_ID: "Optional, CloudTrail organization trails only (o-…)",
		BUCKET_NAME: "S3 bucket the logs are exported to",
		SERVICES: "cloudtrail,guardduty:guardduty (service or service:s3-prefix)",
		ONLY_LOGS_AFTER: "Optional, YYYY-MMM-DD (e.g. 2026-OCT-08); defaults to today"
	},
	BitDefender: {
		API_KEY: "GravityZone API key with the Event Push Service API enabled",
		WEBSERVER_HOSTNAME: "Public host name GravityZone pushes to (no https:// or port)",
		WEBSERVER_PORT: "Port the connector listens on, on the CoPilot host",
		GRAYLOG_PORT: "Graylog input port the connector forwards events to",
		BASIC_AUTH_USERNAME: "User name GravityZone sends to the connector",
		BASIC_AUTH_PASSWORD: "Password GravityZone sends to the connector"
	}
}

export function authKeyPlaceholder(integrationName: string, authKeyName: string): string {
	return AUTH_KEY_HINTS[integrationName]?.[authKeyName] ?? `Input ${authKeyName}...`
}

/**
 * Where GravityZone will push a Bitdefender integration's events, built from its auth keys as the
 * backend builds it (`receiver_url` in `app/integrations/bitdefender/services/provision.py`). Null
 * until both keys are set.
 */
export function bitdefenderReceiverUrl(integration: CustomerIntegration): string | null {
	const keys = new Map(
		integration.integration_subscriptions
			.flatMap(subscription => subscription.integration_auth_keys)
			.map(key => [key.auth_key_name, (key.auth_value ?? "").trim()])
	)
	const host = keys.get("WEBSERVER_HOSTNAME")
	const port = keys.get("WEBSERVER_PORT")
	if (!host || !port) return null
	return `https://${host}:${/^\d+$/.test(port) ? Number.parseInt(port, 10) : port}/api`
}

/** Label for an instance in lists and dialogs; the unnamed instance reads as "Default". */
export function integrationInstanceLabel(integration: CustomerIntegration): string {
	return integration.instance_name || "Default"
}

export interface DeleteIntegrationParams {
	integration: CustomerIntegration
	cbBefore?: () => void
	cbSuccess?: () => void
	cbAfter?: () => void
	cbError?: () => void
	message: MessageApiInjection
	dialog: DialogApiInjection
}

export function handleDeleteIntegration({
	integration,
	cbBefore,
	cbSuccess,
	cbAfter,
	cbError,
	dialog,
	message
}: DeleteIntegrationParams) {
	dialog.warning({
		title: "Confirm",
		// Built from render helpers rather than innerHTML: `instance_name` is free text somebody
		// typed into the add-integration form, and interpolating it into markup would execute
		// whatever they stored. Text children are escaped by Vue.
		content: () =>
			h("div", [
				"Are you sure you want to delete the integration: ",
				h("strong", integration.integration_service_name),
				...(integration.instance_name ? [" — ", h("strong", integration.instance_name)] : []),
				" ?"
			]),
		positiveText: "Yes I'm sure",
		negativeText: "Cancel",
		onPositiveClick: () => {
			deleteIntegration({ integration, cbBefore, cbSuccess, cbAfter, cbError, dialog, message })
		},
		onNegativeClick: () => {
			message.info("Delete canceled")
		}
	})
}

export function deleteIntegration({
	integration,
	cbBefore,
	cbSuccess,
	cbAfter,
	cbError,
	message
}: DeleteIntegrationParams) {
	if (cbBefore && typeof cbBefore === "function") {
		cbBefore()
	}

	Api.integrations
		.deleteIntegration(integration.customer_code, integration.integration_service_name, integration.instance_name)
		.then(res => {
			if (res.data.success) {
				message.success(res.data?.message || "Customer integration successfully deleted.")

				// Manual follow-up steps and any resource the cleanup could not remove
				if (res.data?.additional_info) {
					message.info(res.data.additional_info, { duration: 0, closable: true })
				}

				if (cbSuccess && typeof cbSuccess === "function") {
					cbSuccess()
				}
			} else {
				message.error(res.data?.message || "An error occurred. Please try again later.")

				if (cbError && typeof cbError === "function") {
					cbError()
				}
			}
		})
		.catch(err => {
			if (err.response?.status === 401) {
				message.error(getApiErrorMessage(err as ApiError) || "Agent Delete returned Unauthorized.")
			} else {
				message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
			}

			if (cbError && typeof cbError === "function") {
				cbError()
			}
		})
		.finally(() => {
			if (cbAfter && typeof cbAfter === "function") {
				cbAfter()
			}
		})
}
