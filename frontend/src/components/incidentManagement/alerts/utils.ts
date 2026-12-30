import type { DialogApiInjection } from "naive-ui/es/dialog/src/DialogProvider"
import type { MessageApiInjection } from "naive-ui/es/message/src/MessageProvider"
import type { ApiError } from "@/types/common"
import type { Alert, AlertVerdict, FalsePositiveReason } from "@/types/incidentManagement/alerts"
import { h } from "vue"
import Api from "@/api"
import { getApiErrorMessage } from "@/utils"

/** The `assigned_to` filter value for "nobody is assigned" (#1331), the backend's sentinel. */
export const ASSIGNEE_UNASSIGNED = "UNASSIGNED"

/** Distinct linked source documents on a UBA incident; index-local IDs alone are ambiguous. */
export function ubaContextOptions(alert: Alert) {
	const documents = new Map<number, string>()
	if (alert.source?.toLowerCase() === "uba") {
		for (const asset of alert.assets ?? []) {
			if (asset.alert_context_id == null || documents.has(asset.alert_context_id)) continue
			const sourceId = asset.index_id || `Context #${asset.alert_context_id}`
			const document = asset.index_name ? `${asset.index_name}/${sourceId}` : sourceId
			documents.set(asset.alert_context_id, asset.asset_name ? `${asset.asset_name} · ${document}` : document)
		}
	}
	return Array.from(documents, ([value, label]) => ({ value, label }))
}

/** A calendar day as the Opened filter keeps it: `YYYY-MM-DD`, and a real date. */
export function isDay(value: unknown): value is string {
	return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(value))
}

export interface DeleteAlertParams {
	alert: Alert
	cbBefore?: () => void
	cbSuccess?: () => void
	cbAfter?: () => void
	cbError?: () => void
	message: MessageApiInjection
	dialog: DialogApiInjection
}

export function handleDeleteAlert({
	alert,
	cbBefore,
	cbSuccess,
	cbAfter,
	cbError,
	dialog,
	message
}: DeleteAlertParams) {
	dialog.warning({
		title: "Confirm",
		// The name comes from an event: text, never HTML.
		content: () =>
			h("div", [
				"Are you sure you want to delete the Alert:",
				h("br"),
				h("strong", `${alert.id} - ${alert.alert_name}`),
				" ?"
			]),
		positiveText: "Yes I'm sure",
		negativeText: "Cancel",
		onPositiveClick: () => {
			deleteAlert({ alert, cbBefore, cbSuccess, cbAfter, cbError, dialog, message })
		},
		onNegativeClick: () => {
			message.info("Delete canceled")
		}
	})
}

export function deleteAlert({ alert, cbBefore, cbSuccess, cbAfter, cbError, message }: DeleteAlertParams) {
	if (cbBefore && typeof cbBefore === "function") {
		cbBefore()
	}

	Api.incidentManagement.alerts
		.deleteAlert(alert.id)
		.then(res => {
			if (res.data.success) {
				message.success("Alert was successfully deleted.")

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
				message.error(getApiErrorMessage(err as ApiError) || "Alert Delete returned Unauthorized.")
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

const FALSE_POSITIVE_REASON_LABELS: Record<FalsePositiveReason, string> = {
	EXPECTED_ACTIVITY: "Expected / legitimate activity",
	KNOWN_APPLICATION: "Known application or service",
	AUTHORIZED_USER: "Authorized user activity",
	RULE_TOO_SENSITIVE: "Detection rule too sensitive",
	OTHER: "Other"
}

/**
 * Human label for a stored false-positive reason. Falls back to the raw value so a reason
 *  added on the backend before the frontend knows about it still renders something.
 */
export function falsePositiveReasonLabel(reason: FalsePositiveReason | string | null): string {
	if (!reason) return ""
	return FALSE_POSITIVE_REASON_LABELS[reason as FalsePositiveReason] ?? reason
}

const VERDICT_LABELS: Record<AlertVerdict, string> = {
	TRUE_POSITIVE: "True positive",
	FALSE_POSITIVE: "False positive"
}

/**
 * Human label for a verdict. `null` is untriaged, which is a real state rather than an
 *  error, so it gets a label of its own instead of an empty string.
 */
export function verdictLabel(verdict: AlertVerdict | null): string {
	if (!verdict) return "Not triaged"
	return VERDICT_LABELS[verdict] ?? verdict
}
