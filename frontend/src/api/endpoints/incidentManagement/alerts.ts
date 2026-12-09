import type { KeysOfUnion, UnionToIntersection } from "type-fest"
import type { AlertAssetContext } from "@/types/agents"
import type { FlaskBaseResponse } from "@/types/flask"
import type {
	Alert,
	AlertComment,
	AlertContext,
	AlertDetails,
	AlertsFilter,
	AlertStatus,
	AlertTag,
	AlertTimeline,
	AlertVerdict,
	FalsePositiveReason
} from "@/types/incidentManagement/alerts"
import _castArray from "lodash/castArray"
import dayjs from "@/utils/dayjs"
import { HttpClient } from "../../http-client"

export type AlertsListFilterValue = string | string[] | AlertStatus | null

/**
 * Outcome of a bulk alert mutation. A per-alert failure — the alert is gone, or belongs to a
 * customer the caller is not entitled to — is reported as a skipped id rather than failing the
 * request, so one inaccessible alert in a selection of fifty does not discard the other 49.
 */
export interface BulkAlertUpdateResult {
	updated_alert_ids: number[]
	not_updated_alert_ids: number[]
}
export type AlertsFilterTypes = KeysOfUnion<AlertsFilter>

/** Newest first, oldest first, or by priority (P1 first, newest first within each; #1412). */
export type AlertsSort = "asc" | "desc" | "priority"

export interface AlertsQuery {
	page: number
	pageSize: number
	sort: AlertsSort
	customerCodes?: string[]
	filter: Partial<UnionToIntersection<AlertsFilter>>
	filters: {
		type: AlertsFilterTypes
		value: AlertsListFilterValue
	}[]
}

export type AlertCommentPayload = Omit<AlertComment, "id">

export type AlertCommentUpdatePayload = Omit<AlertComment, "id"> & { comment_id: number }

export interface AlertIocPayload {
	alert_id: number
	ioc_value: string
	ioc_type: string
	ioc_description: string
}

export default {
	getAlertsList(args: Partial<AlertsQuery>, signal?: AbortSignal) {
		let url = `/incidents/db_operations/alerts`

		if (args?.filter?.status) {
			url = `/incidents/db_operations/alerts/status/${args.filter.status}`
		}
		if (args?.filter?.assetName) {
			url = `/incidents/db_operations/alerts/asset/${encodeURIComponent(args.filter.assetName)}`
		}
		if (args?.filter?.assignedTo) {
			url = `/incidents/db_operations/alerts/assigned-to/${encodeURIComponent(args.filter.assignedTo)}`
		}
		if (args?.filter?.tag) {
			url = `/incidents/db_operations/alert/tag/${_castArray(args.filter.tag)
				.map(tag => encodeURIComponent(tag))
				.join(",")}`
		}
		if (args?.filter?.title) {
			url = `/incidents/db_operations/alerts/title/${encodeURIComponent(args.filter.title)}`
		}
		if (args?.filter?.customerCode) {
			url = `/incidents/db_operations/alerts/customer/${encodeURIComponent(args.filter.customerCode)}`
		}
		if (args?.filter?.source) {
			url = `/incidents/db_operations/alerts/source/${encodeURIComponent(args.filter.source)}`
		}

		const byPriority = args.sort === "priority"
		const params: {
			page: number
			page_size: number
			order: "asc" | "desc"
			sort_by?: "priority"
			customer_codes?: string[]
			[key: string]: unknown
		} = {
			page: args.page || 1,
			page_size: args.pageSize || 25,
			// By priority, newest first within each priority.
			order: args.sort === "asc" ? "asc" : "desc"
		}

		if (args.customerCodes?.length && url === `/incidents/db_operations/alerts`) {
			params.customer_codes = args.customerCodes
		}

		// Only the filter route sorts by priority; with no filter it lists every alert the caller may see.
		if (byPriority && url === `/incidents/db_operations/alerts`) {
			params.sort_by = "priority"
			url = `/incidents/db_operations/alerts/filter`
		}

		if (args.filters?.length) {
			for (const filter of args.filters) {
				if (filter.value?.length) {
					switch (filter.type) {
						case "assignedTo":
							params.assigned_to = filter.value
							break
						case "title":
							params.alert_title = filter.value
							break
						case "customerCode":
							// /alerts/filter takes a repeated customer_codes param; the filter itself
							// is multi-valued, but tolerate a lone string from older query strings.
							params.customer_codes = _castArray(filter.value)
							break
						case "source":
							params.source = filter.value
							break
						case "assetName":
							params.asset_name = filter.value
							break
						case "iocValue":
							params.ioc_value = filter.value
							break
						case "status":
							// Repeated param: any of the selected statuses.
							params.status = _castArray(filter.value)
							break
						case "tag":
							params.tags = _castArray(filter.value)
							break
						case "verdict":
							params.verdict = filter.value
							break
						case "verdictReason":
							params.verdict_reason = filter.value
							break
						case "severity":
							// Repeated param: the alert matches any of the selected levels.
							params.severity = _castArray(filter.value)
							break
						case "priority":
							// Repeated param: any of the selected priorities.
							params.priority = _castArray(filter.value)
							break
						case "opened": {
							// Local calendar days, both included: from the first day's local midnight
							// to the midnight after the last (exclusive), sent as UTC instants.
							const [from, to] = _castArray(filter.value)
							params.opened_from = dayjs(from).startOf("day").toISOString()
							params.opened_before = dayjs(to).add(1, "day").startOf("day").toISOString()
							break
						}
						case "escalated":
							params.escalated = filter.value
							break
						case "linkedToCase":
							params.linked_to_case = filter.value
							break
						default:
							params[filter.type] = filter.value
							break
					}
				}
			}

			url = `/incidents/db_operations/alerts/filter`
			if (byPriority) params.sort_by = "priority"
		}

		return HttpClient.get<
			FlaskBaseResponse & {
				alerts: Alert[]
				closed: number
				in_progress: number
				open: number
				/** Absent from servers older than #1187. */
				pending_customer?: number
				total: number
				total_filtered: number
			}
		>(url, {
			params,
			paramsSerializer: {
				indexes: null // remove brackets in array types
			},
			signal
		})
	},
	getAlert(alertId: number, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { alerts: Alert[] }>(`/incidents/db_operations/alert/${alertId}`, {
			signal
		})
	},
	getAlertDetails(indexId: string, indexName: string) {
		return HttpClient.post<FlaskBaseResponse & { alert_details: AlertDetails }>(`/incidents/alerts/alert/details`, {
			index_id: indexId,
			index_name: indexName
		})
	},
	getAlertTimeline(indexId: string, indexName: string) {
		return HttpClient.post<FlaskBaseResponse & { alert_timeline: AlertTimeline[] }>(
			`/incidents/alerts/alert/timeline`,
			{
				index_id: indexId,
				index_name: indexName
			}
		)
	},
	getAvailableUsers(signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { available_users: string[] }>(
			`/incidents/db_operations/alert/available-users`,
			{ signal }
		)
	},
	updateAlertStatus(alertId: number, status: AlertStatus) {
		return HttpClient.put<FlaskBaseResponse>(`/incidents/db_operations/alert/status`, {
			alert_id: alertId,
			status
		})
	},
	updateAlertVerdict(
		alertId: number,
		verdict: AlertVerdict | null,
		verdictReason?: FalsePositiveReason | null,
		verdictNote?: string | null
	) {
		// A null verdict clears the classification back to untriaged; the backend wipes the
		// reason, note and attribution alongside it.
		return HttpClient.put<FlaskBaseResponse>(`/incidents/db_operations/alert/verdict`, {
			alert_id: alertId,
			verdict,
			verdict_reason: verdict === "FALSE_POSITIVE" ? verdictReason : null,
			verdict_note: verdict ? (verdictNote ?? null) : null
		})
	},
	updateAlertAssignedUser(alertId: number, user: string) {
		return HttpClient.put<FlaskBaseResponse>(`/incidents/db_operations/alert/assigned-to`, {
			alert_id: alertId,
			assigned_to: user
		})
	},
	/**
	 * Apply one status to a whole selection. Alerts the caller cannot reach come back in
	 * `not_updated_alert_ids` rather than failing the request — a selection may span customers.
	 */
	bulkUpdateAlertStatus(alertIds: number[], status: AlertStatus) {
		return HttpClient.put<FlaskBaseResponse & BulkAlertUpdateResult>(`/incidents/db_operations/alerts/status`, {
			alert_ids: alertIds,
			status
		})
	},
	/** Assign a whole selection to one user. Same partial-success contract as the status call. */
	bulkUpdateAlertAssignedUser(alertIds: number[], user: string) {
		return HttpClient.put<FlaskBaseResponse & BulkAlertUpdateResult>(
			`/incidents/db_operations/alerts/assigned-to`,
			{
				alert_ids: alertIds,
				assigned_to: user
			}
		)
	},
	deleteAlertTag(alertId: number, tagId: number) {
		return HttpClient.delete<FlaskBaseResponse & { alert_tag: AlertTag }>(`/incidents/db_operations/alert/tag`, {
			data: { alert_id: alertId, tag_id: tagId }
		})
	},
	deleteAlert(alertId: number) {
		return HttpClient.delete<FlaskBaseResponse>(`/incidents/db_operations/alert/${alertId}`)
	},
	deleteAlerts(alertIds: number[]) {
		return HttpClient.delete<FlaskBaseResponse & { deleted_alert_ids: number[]; not_deleted_alert_ids: [] }>(
			`/incidents/db_operations/alerts`,
			{
				data: { alert_ids: alertIds }
			}
		)
	},
	deleteAlertsByTitle(titleFilter: string) {
		return HttpClient.delete<
			FlaskBaseResponse & {
				deleted_alert_ids: number[]
				not_deleted_alert_ids: number[]
				message: string
			}
		>(`/incidents/db_operations/alerts/by-title/${encodeURIComponent(titleFilter)}`)
	},
	getAlertContext(alertContextId: number, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { alert_context: AlertContext }>(
			`/incidents/db_operations/alert/context/${alertContextId}`,
			{ signal }
		)
	},
	/** The alert's assets with their agents' criticality and asset context (#1410). */
	getAlertAssetContext(alertId: number, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { assets: AlertAssetContext[] }>(
			`/incidents/db_operations/alert/${alertId}/asset-context`,
			{ signal }
		)
	},
	/** The role name of each author of the alert's comments, by username: their role badges. */
	getAlertCommentAuthors(alertId: number, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { authors: Record<string, string> }>(
			`/incidents/db_operations/alert/${alertId}/comment-authors`,
			{ signal }
		)
	},
	newAlertComment(payload: AlertCommentPayload) {
		return HttpClient.post<FlaskBaseResponse & { comment: AlertComment }>(
			`/incidents/db_operations/alert/comment`,
			payload
		)
	},
	updateAlertComment(payload: AlertCommentUpdatePayload) {
		return HttpClient.put<FlaskBaseResponse & { comment: AlertComment }>(
			`/incidents/db_operations/alert/comment`,
			payload
		)
	},
	deleteAlertComment(commentId: number) {
		return HttpClient.delete<FlaskBaseResponse>(`/incidents/db_operations/alert/comment/${commentId}`)
	},
	newAlertTag(alertId: number, tag: string) {
		return HttpClient.post<FlaskBaseResponse & { alert_tag: AlertTag }>(`/incidents/db_operations/alert/tag`, {
			alert_id: alertId,
			tag
		})
	},
	createAlertIoc(payload: AlertIocPayload) {
		return HttpClient.post<FlaskBaseResponse & { alert_ioc: { alert_id: number; ioc_id: number } }>(
			`/incidents/db_operations/alert/ioc`,
			payload
		)
	},
	deleteAlertIoc(alertId: number, iocId: number) {
		return HttpClient.delete<FlaskBaseResponse>(`/incidents/db_operations/alert/ioc`, {
			data: { alert_id: alertId, ioc_id: iocId }
		})
	}
}
