import type { FlaskBaseResponse } from "@/types/flask"
import type { FalsePositiveReason } from "@/types/incidentManagement/alerts"
import type {
	UbaAbout,
	UbaAlert,
	UbaAlertUpdate,
	UbaAvailability,
	UbaBacktest,
	UbaBacktestPayload,
	UbaEntitiesQuery,
	UbaEntityDetail,
	UbaEntitySummary,
	UbaEvidence,
	UbaFeedbackPayload,
	UbaIdentityMerge,
	UbaIdentityReview,
	UbaIdentitySource,
	UbaIdentitySummary,
	UbaIncidentVerdict,
	UbaMode,
	UbaOnboarding,
	UbaOpeningEvidence,
	UbaPage,
	UbaProvisioning,
	UbaProvisionPayload,
	UbaProvisionStep,
	UbaRiskHistory,
	UbaRiskStep,
	UbaRollbackPlan,
	UbaRollbackReport,
	UbaRollbackSummary,
	UbaRuleInfo,
	UbaRuleSettingPayload,
	UbaRuleSettings,
	UbaRuleStat,
	UbaSignal,
	UbaSuppression,
	UbaSuppressionPayload,
	UbaTenantStatus
} from "@/types/uba"
import { HttpClient } from "../http-client"

// SOCFortress UBA through /api/uba. Upstream failures come back as 502/404/409/422 with a `reason`,
// never 401/403, so they surface as ordinary errors rather than a session logout.
const base = (customerCode: string) => `/uba/${encodeURIComponent(customerCode)}`

export default {
	/** Whether the UBA connector is configured and verified. Reads the connector row only. */
	getAvailability() {
		return HttpClient.get<FlaskBaseResponse & UbaAvailability>(`/uba/availability`, { keepOnNavigation: true })
	},
	getStatus(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { version: string; status: UbaTenantStatus | null }>(
			`${base(customerCode)}/status`,
			{ signal }
		)
	},
	getEntities(customerCode: string, query: UbaEntitiesQuery = {}, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & UbaPage & { entities: UbaEntitySummary[] }>(
			`${base(customerCode)}/entities`,
			{ params: query, signal }
		)
	},
	getEntity(customerCode: string, entityKey: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & UbaEntityDetail>(`${base(customerCode)}/entity`, {
			params: { entity_key: entityKey },
			signal
		})
	},
	getEntityRiskHistory(
		customerCode: string,
		entityKey: string,
		since: string,
		step: UbaRiskStep,
		signal?: AbortSignal
	) {
		return HttpClient.get<FlaskBaseResponse & UbaRiskHistory>(`${base(customerCode)}/entity/risk-history`, {
			params: { entity_key: entityKey, since, step },
			signal
		})
	},
	getEntityTimeline(customerCode: string, entityKey: string, page = 1, pageSize = 50, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & UbaPage & { signals: UbaSignal[] }>(
			`${base(customerCode)}/entity/timeline`,
			{
				params: { entity_key: entityKey, page, page_size: pageSize },
				signal
			}
		)
	},
	getAlerts(
		customerCode: string,
		query: { status?: "open" | "closed" | null; page?: number; page_size?: number } = {},
		signal?: AbortSignal
	) {
		return HttpClient.get<FlaskBaseResponse & UbaPage & { alerts: UbaAlert[] }>(`${base(customerCode)}/alerts`, {
			params: query,
			signal
		})
	},
	getAlert(customerCode: string, alertId: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { alert: UbaAlert; signals: UbaSignal[]; updates: UbaAlertUpdate[] }>(
			`${base(customerCode)}/alerts/${encodeURIComponent(alertId)}`,
			{ signal }
		)
	},
	closeOpeningWithoutSuppression(
		customerCode: string,
		incidentId: number,
		contextId: number,
		openingId: string,
		reason: FalsePositiveReason,
		note: string | null
	) {
		return HttpClient.post<FlaskBaseResponse & { uba_alert_id: string }>(
			`${base(customerCode)}/incidents/${incidentId}/openings/${contextId}/false-positive`,
			{ opening_id: openingId, reason, note }
		)
	},
	/** FALSE_POSITIVE with suppress suppresses the alert's rules for the entity (UBA records who). */
	submitFeedback(customerCode: string, alertId: string, payload: UbaFeedbackPayload) {
		return HttpClient.post<
			FlaskBaseResponse & {
				verdict: string
				suppressed_rules: string[]
				suppressed_until: string | null
				incident?: UbaIncidentVerdict
			}
		>(`${base(customerCode)}/alerts/${encodeURIComponent(alertId)}/feedback`, payload)
	},
	getSuppressions(
		customerCode: string,
		query: { entity_key?: string; include_expired?: boolean } = {},
		signal?: AbortSignal
	) {
		return HttpClient.get<FlaskBaseResponse & { suppressions: UbaSuppression[] }>(
			`${base(customerCode)}/suppressions`,
			{
				params: query,
				signal
			}
		)
	},
	addSuppressions(customerCode: string, payload: UbaSuppressionPayload) {
		return HttpClient.post<FlaskBaseResponse & { suppressions: UbaSuppression[] }>(
			`${base(customerCode)}/suppressions`,
			payload
		)
	},
	removeSuppressions(customerCode: string, entityKey: string, ruleId?: string | null) {
		return HttpClient.delete<FlaskBaseResponse & { removed: number }>(`${base(customerCode)}/suppressions`, {
			params: { entity_key: entityKey, rule_id: ruleId ?? undefined }
		})
	},
	getSignalEvidence(customerCode: string, signalId: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & UbaEvidence>(
			`${base(customerCode)}/signals/${encodeURIComponent(signalId)}/evidence`,
			{ signal }
		)
	},
	getOpeningEvidence(customerCode: string, alertId: string, ruleId: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & UbaOpeningEvidence>(
			`${base(customerCode)}/alerts/${encodeURIComponent(alertId)}/evidence`,
			{ params: { rule_id: ruleId }, signal }
		)
	},
	getIdentitySources(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { identity_sources: UbaIdentitySource[] }>(
			`${base(customerCode)}/identity-sources`,
			{ signal }
		)
	},
	testIdentitySource(customerCode: string, sourceId: string) {
		return HttpClient.post<FlaskBaseResponse & { ok: boolean; detail: string }>(
			`${base(customerCode)}/identity-sources/${encodeURIComponent(sourceId)}/test`
		)
	},
	syncIdentitySource(customerCode: string, sourceId: string) {
		return HttpClient.post<FlaskBaseResponse & { ok: boolean; detail: string }>(
			`${base(customerCode)}/identity-sources/${encodeURIComponent(sourceId)}/sync`
		)
	},
	getAbout(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & UbaAbout>(`${base(customerCode)}/about`, { signal })
	},
	getRuleCatalog(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { rules: UbaRuleInfo[] }>(`${base(customerCode)}/rules/catalog`, {
			signal
		})
	},
	createBacktest(customerCode: string, payload: UbaBacktestPayload) {
		return HttpClient.post<FlaskBaseResponse & { backtest: UbaBacktest }>(
			`${base(customerCode)}/backtests`,
			payload
		)
	},
	getBacktests(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { backtests: UbaBacktest[] }>(`${base(customerCode)}/backtests`, {
			signal
		})
	},
	getBacktest(customerCode: string, jobId: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { backtest: UbaBacktest }>(
			`${base(customerCode)}/backtests/${encodeURIComponent(jobId)}`,
			{ signal }
		)
	},
	cancelBacktest(customerCode: string, jobId: string) {
		return HttpClient.post<FlaskBaseResponse & { backtest: UbaBacktest }>(
			`${base(customerCode)}/backtests/${encodeURIComponent(jobId)}/cancel`
		)
	},
	/** Admin: whether UBA is set up for the customer, its onboarding progress, the streams it would use. */
	getProvisioning(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & UbaProvisioning>(`${base(customerCode)}/provisioning`, { signal })
	},
	/** Admin: register the customer with UBA and create its Graylog routing (safe to run again). */
	provision(customerCode: string, payload: UbaProvisionPayload) {
		return HttpClient.post<FlaskBaseResponse & { steps: UbaProvisionStep[]; onboarding: UbaOnboarding | null }>(
			`${base(customerCode)}/provision`,
			payload
		)
	},
	/** Admin: active, or learning (UBA keeps learning and records its alerts; CoPilot gets none). */
	setMode(customerCode: string, mode: UbaMode) {
		return HttpClient.put<FlaskBaseResponse & { onboarding: UbaOnboarding | null }>(`${base(customerCode)}/mode`, {
			mode
		})
	},
	/** Admin: what a rollback would remove, keep and leave alone. Changes nothing. */
	getRollbackPlan(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & UbaRollbackPlan>(`${base(customerCode)}/rollback`, { signal })
	},
	/** Admin: roll UBA back for the customer (safe to run again; set-up recreates everything). */
	rollBack(customerCode: string) {
		return HttpClient.post<FlaskBaseResponse & { report: UbaRollbackReport }>(`${base(customerCode)}/rollback`)
	},
	/** Admin: the customer's rollbacks, newest first. */
	getRollbacks(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { rollbacks: UbaRollbackSummary[] }>(
			`${base(customerCode)}/rollbacks`,
			{
				signal
			}
		)
	},
	/** Admin: one rollback with its snapshot, steps and checks. */
	getRollback(customerCode: string, rollbackId: number, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { report: UbaRollbackReport }>(
			`${base(customerCode)}/rollbacks/${rollbackId}`,
			{ signal }
		)
	},
	/** Every UBA rule as it applies to the customer, and its alert threshold. */
	getRuleSettings(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & UbaRuleSettings>(`${base(customerCode)}/rule-settings`, { signal })
	},
	/** Admin: change one rule for the customer (only the fields sent change). */
	setRuleSetting(customerCode: string, ruleId: string, payload: UbaRuleSettingPayload) {
		return HttpClient.put<FlaskBaseResponse & UbaRuleSettings>(
			`${base(customerCode)}/rule-settings/${encodeURIComponent(ruleId)}`,
			payload
		)
	},
	/** Admin: back to the built-in setting of one rule for the customer. */
	resetRuleSetting(customerCode: string, ruleId: string) {
		return HttpClient.delete<FlaskBaseResponse & UbaRuleSettings>(
			`${base(customerCode)}/rule-settings/${encodeURIComponent(ruleId)}`
		)
	},
	/** Admin: the customer's alert threshold. */
	setAlertThreshold(customerCode: string, alertThreshold: number) {
		return HttpClient.put<FlaskBaseResponse & UbaRuleSettings>(`${base(customerCode)}/risk-policy`, {
			alert_threshold: alertThreshold
		})
	},
	/** Admin: back to UBA's built-in alert threshold for the customer. */
	resetAlertThreshold(customerCode: string) {
		return HttpClient.delete<FlaskBaseResponse & UbaRuleSettings>(`${base(customerCode)}/risk-policy`)
	},
	/** Identity review: merge candidates, unmatched accounts with recent findings, recent merges. */
	getIdentityReview(customerCode: string, includeReviewed = false, signal?: AbortSignal, changePage = 1) {
		return HttpClient.get<FlaskBaseResponse & UbaIdentityReview>(`${base(customerCode)}/identities/review`, {
			params: { include_reviewed: includeReviewed, include_changes: true, change_page: changePage },
			signal
		})
	},
	/** Identities by name or alias: merge targets, directory users first. */
	searchIdentities(customerCode: string, q: string, signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { identities: UbaIdentitySummary[] }>(
			`${base(customerCode)}/identities`,
			{
				params: { q },
				signal
			}
		)
	},
	/** Admin: merge one identity into another (queued). */
	mergeIdentity(customerCode: string, identityId: string, into: string) {
		return HttpClient.post<FlaskBaseResponse & UbaIdentityMerge>(
			`${base(customerCode)}/identities/merge`,
			{ into },
			{ params: { identity_id: identityId } }
		)
	},
	unlinkAliases(customerCode: string, identityId: string, aliasIds: string[], into: string | null) {
		return HttpClient.post<FlaskBaseResponse & UbaIdentityMerge>(
			`${base(customerCode)}/identities/unlink`,
			{ alias_ids: aliasIds, into },
			{ params: { identity_id: identityId } }
		)
	},
	undoIdentityMerge(customerCode: string, changeId: string) {
		return HttpClient.post<FlaskBaseResponse & UbaIdentityMerge>(
			`${base(customerCode)}/identity-changes/${encodeURIComponent(changeId)}/undo`
		)
	},
	cancelIdentityChange(customerCode: string, changeId: string) {
		return HttpClient.post<FlaskBaseResponse>(
			`${base(customerCode)}/identity-changes/${encodeURIComponent(changeId)}/cancel`
		)
	},
	/** Admin: keep an unmatched account as it is (it leaves the review), or put it back. */
	markIdentityReviewed(customerCode: string, identityId: string, reviewed = true) {
		return HttpClient.post<FlaskBaseResponse>(`${base(customerCode)}/identities/reviewed`, undefined, {
			params: { identity_id: identityId, reviewed }
		})
	},
	/** Admin: not the same person; the pair is not suggested again. */
	dismissMergeCandidate(customerCode: string, candidateId: number) {
		return HttpClient.post<FlaskBaseResponse>(`${base(customerCode)}/identity-candidates/${candidateId}/dismiss`)
	},
	getRuleStats(customerCode: string, since = "24h", signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { since: string; rules: UbaRuleStat[] }>(
			`${base(customerCode)}/rules/stats`,
			{
				params: { since },
				signal
			}
		)
	}
}
