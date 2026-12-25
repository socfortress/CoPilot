import type { RouteLocationRaw } from "vue-router"
import type { CustomerHealthcheckSource } from "@/types/customers"
import type { VulnerabilitySearchItem } from "@/types/vulnerabilities"
import { computed } from "vue"
import { useRoute, useRouter } from "vue-router"

/** A resolved application route, as returned by every `route*()` helper below. */
export interface EntityRoute {
	navigate: () => void
	replace: () => void
	valueOf: () => string
	toString: () => string
	/** Relative href — use for `<a>` targets so middle-click / open-in-new-tab work. */
	href: () => string
	/** Absolute URL — use only for copy-link / share UI. */
	fullUrl: () => string
}

/**
 * Reads a route path param as a string, ignoring repeated params.
 * Returns null when the param is absent or empty.
 */
export function useRouteParam(name: string) {
	const route = useRoute()

	return computed(() => {
		const raw = route.params[name]
		const value = Array.isArray(raw) ? raw[0] : raw
		return value ? String(value) : null
	})
}

/**
 * Reads a route query param as a string. Returns undefined when absent or empty.
 * Mirrors `useRouteParam` for the `?key=value` disambiguators on detail routes.
 */
export function useRouteQueryParam(name: string) {
	const route = useRoute()

	return computed(() => {
		const raw = route.query[name]
		const value = Array.isArray(raw) ? raw[0] : raw
		return value ? String(value) : undefined
	})
}

/** Reads a route path param as an integer. Returns null when absent or not a whole number. */
export function useRouteIdParam(name: string) {
	const param = useRouteParam(name)

	return computed(() => {
		if (param.value === null) return null

		const parsed = Number.parseInt(param.value, 10)
		return Number.isSafeInteger(parsed) ? parsed : null
	})
}

export function useNavigation() {
	const router = useRouter()

	function routerConstructor(route: RouteLocationRaw): EntityRoute {
		return {
			navigate: () => router.push(route),
			replace: () => router.replace(route),
			valueOf: () => router.resolve(route).href,
			toString: () => router.resolve(route).href,
			href: () => router.resolve(route).href,
			fullUrl: () => {
				const resolved = router.resolve(route)
				return `${window.location.protocol}//${window.location.host}${resolved.href}`
			}
		}
	}

	/** Returns to the previous page, falling back to the given route on a cold load (deep link). */
	function goBack(fallback?: EntityRoute) {
		if (window.history.length > 1) {
			router.back()
			return
		}

		fallback?.navigate()
	}

	function routeCustomer(params?: { code?: string | number; action?: "add-customer"; tab?: string }) {
		if (params?.code) {
			return routerConstructor({
				name: "Customer",
				params: { code: params.code.toString() },
				query: params.tab ? { tab: params.tab } : undefined
			})
		} else if (params?.action) {
			return routerConstructor({ name: "Customers", query: { action: params.action.toString() } })
		} else {
			return routerConstructor({ name: "Customers" })
		}
	}

	function routeCustomerHealthcheckAgent(
		customerCode?: string,
		source?: CustomerHealthcheckSource,
		agentId?: string
	) {
		if (customerCode && source && agentId) {
			return routerConstructor({
				name: "CustomerHealthcheckAgent",
				params: { code: customerCode, source, agentId }
			})
		}

		if (customerCode) {
			return routerConstructor({ name: "Customer", params: { code: customerCode } })
		}

		return routerConstructor({ name: "Customers" })
	}

	function routeAgent(agentId?: string | number) {
		if (agentId) {
			return routerConstructor({ name: "Agent", params: { id: agentId.toString() } })
		} else {
			return routerConstructor({ name: "Agents" })
		}
	}

	function routeAgentVulnerability(agentId?: string, cve?: string, packageName?: string, packageVersion?: string) {
		if (agentId && cve) {
			// package name + version disambiguate a CVE affecting several packages on one agent
			const query: Record<string, string> = {}
			if (packageName) query.package = packageName
			if (packageVersion) query.version = packageVersion

			return routerConstructor({
				name: "AgentVulnerability",
				params: { id: agentId, cve },
				query
			})
		}

		return routeAgent(agentId)
	}

	function routeAgentSca(agentId?: string, policyId?: string) {
		if (agentId && policyId) {
			return routerConstructor({
				name: "AgentSca",
				params: { id: agentId, policyId }
			})
		}

		return routeAgent(agentId)
	}

	function routeAgentScaCheck(agentId?: string, policyId?: string, checkId?: number | string) {
		if (agentId && policyId && checkId != null) {
			return routerConstructor({
				name: "AgentScaCheck",
				params: { id: agentId, policyId, checkId: checkId.toString() }
			})
		}

		return routeAgentSca(agentId, policyId)
	}

	function routeAgentArtifact(agentId?: string, artifactId?: number | string) {
		if (agentId && artifactId != null) {
			return routerConstructor({
				name: "AgentArtifact",
				params: { id: agentId, artifactId: artifactId.toString() }
			})
		}

		return routeAgent(agentId)
	}

	function routeVulnerabilityOverviewItem(
		vulnerability?: Pick<
			VulnerabilitySearchItem,
			"cve_id" | "agent_name" | "agent_id" | "customer_code" | "package_name" | "package_version"
		>
	) {
		if (vulnerability) {
			// package name + version disambiguate a CVE affecting several packages on one agent,
			// customer + agent id two agents with the same name
			const query: Record<string, string> = {}
			if (vulnerability.package_name) query.package = vulnerability.package_name
			if (vulnerability.package_version) query.version = vulnerability.package_version
			if (vulnerability.customer_code) query.customer = vulnerability.customer_code
			if (vulnerability.agent_id) query.agent = vulnerability.agent_id

			return routerConstructor({
				name: "VulnerabilityOverviewItem",
				params: { agentName: vulnerability.agent_name, cve: vulnerability.cve_id },
				query
			})
		}

		return routerConstructor({ name: "VulnerabilityOverview" })
	}

	function routeGitHubAuditConfig(configId?: number | string) {
		if (configId != null && configId !== "") {
			return routerConstructor({
				name: "GitHubAuditConfig",
				params: { configId: configId.toString() }
			})
		}

		return routerConstructor({ name: "GitHubAudit" })
	}

	function routeGitHubAuditConfigNew() {
		return routerConstructor({ name: "GitHubAuditConfigNew" })
	}

	function routeScaPolicy(policyId?: string) {
		if (policyId) {
			return routerConstructor({
				name: "ScaPolicy",
				params: { policyId }
			})
		}

		return routerConstructor({ name: "ScaPolicies" })
	}

	function routePatchTuesdayItem(cycle?: string, cve?: string, product?: string | null) {
		if (cycle && cve) {
			// a CVE can affect several products in a cycle — product picks the exact row
			return routerConstructor({
				name: "PatchTuesdayItem",
				params: { cycle, cve },
				query: product ? { product } : {}
			})
		}

		return routerConstructor({ name: "PatchTuesday" })
	}

	function routeIndex(indexName?: string) {
		return routerConstructor({ name: "Indices", query: indexName ? { index_name: indexName } : {} })
	}

	function routeLicense() {
		return routerConstructor({ name: "License" })
	}

	function routeHealthcheck() {
		return routerConstructor({ name: "Healthcheck" })
	}

	function routeMetrics() {
		return routerConstructor({ name: "Metrics" })
	}

	function routeGraylogMetrics() {
		return routerConstructor({ name: "Graylog-Metrics" })
	}

	function routeDashboard(dashboardId?: number | string) {
		if (dashboardId != null) {
			return routerConstructor({
				name: "DashboardView",
				params: { id: dashboardId.toString() }
			})
		}

		return routerConstructor({ name: "Dashboards" })
	}

	function routeGraylogManagement(
		tabName?: "messages" | "alerts" | "events" | "streams" | "provisioning" | "inputs"
	) {
		return routerConstructor({ name: "Graylog-Management", hash: tabName ? `#${tabName}` : undefined })
	}

	function routeSocAlerts() {
		return routerConstructor({ name: "Soc-Alerts" })
	}

	function routeAlerts() {
		return routerConstructor({ name: "Alerts" })
	}

	function routeAlertsSiemSummary(
		indexName?: string,
		query?: Partial<{ size: number; timerange: string; index_prefix: string }>
	) {
		if (indexName) {
			return routerConstructor({
				name: "Alerts-SIEM-Summary",
				params: { indexName },
				query: query ?? {}
			})
		}

		return routerConstructor({ name: "Alerts-SIEM" })
	}

	function routeAlertsSiemAlert(indexName?: string, alertId?: string) {
		if (indexName && alertId) {
			return routerConstructor({
				name: "Alerts-SIEM-Alert",
				params: { indexName, alertId }
			})
		}

		return routerConstructor({ name: "Alerts-SIEM" })
	}

	function routeAlertsMitre() {
		return routerConstructor({ name: "Alerts-Mitre" })
	}

	function routeAlertsMitreTechnique(techniqueId?: string) {
		if (techniqueId) {
			return routerConstructor({
				name: "Alerts-Mitre-Technique",
				params: { techniqueId }
			})
		}

		return routerConstructor({ name: "Alerts-Mitre" })
	}

	function routeAlertsMitreTechniques(techniqueId?: string) {
		if (techniqueId) {
			return routerConstructor({
				name: "Alerts-Mitre-Techniques",
				params: { techniqueId }
			})
		}

		return routerConstructor({ name: "Alerts-Mitre" })
	}

	function routeAlertsMitreEvent(techniqueId?: string, eventId?: string) {
		if (techniqueId && eventId) {
			return routerConstructor({
				name: "Alerts-Mitre-Technique-Event",
				params: { techniqueId, eventId }
			})
		}

		if (techniqueId) {
			return routeAlertsMitreTechnique(techniqueId)
		}

		return routerConstructor({ name: "Alerts-Mitre" })
	}

	function routeAlertsMitreGroup(groupId?: string) {
		if (groupId) {
			return routerConstructor({
				name: "Alerts-Mitre-Group",
				params: { groupId }
			})
		}

		return routerConstructor({ name: "Alerts-Mitre" })
	}

	function routeAlertsMitreMitigation(mitigationId?: string) {
		if (mitigationId) {
			return routerConstructor({
				name: "Alerts-Mitre-Mitigation",
				params: { mitigationId }
			})
		}

		return routerConstructor({ name: "Alerts-Mitre" })
	}

	function routeAlertsMitreSoftware(softwareId?: string) {
		if (softwareId) {
			return routerConstructor({
				name: "Alerts-Mitre-Software",
				params: { softwareId }
			})
		}

		return routerConstructor({ name: "Alerts-Mitre" })
	}

	function routeAlertsMitreTactic(tacticId?: string) {
		if (tacticId) {
			return routerConstructor({
				name: "Alerts-Mitre-Tactic",
				params: { tacticId }
			})
		}

		return routerConstructor({ name: "Alerts-Mitre" })
	}

	function routeAlertsAtomicRedTeam() {
		return routerConstructor({ name: "Alerts-AtomicRedTeam" })
	}

	function routeAlertsAtomicRedTeamTechnique(techniqueId?: string) {
		if (techniqueId) {
			return routerConstructor({
				name: "Alerts-AtomicRedTeam-Technique",
				params: { techniqueId }
			})
		}

		return routerConstructor({ name: "Alerts-AtomicRedTeam" })
	}

	function routeCopilotAction(actionName?: string) {
		if (actionName) {
			return routerConstructor({
				name: "CopilotAction",
				params: { name: actionName }
			})
		}

		return routerConstructor({ name: "CopilotActions" })
	}

	function routeCopilotSearchRule(ruleId?: string) {
		if (ruleId) {
			return routerConstructor({
				name: "CopilotSearchRule",
				params: { ruleId }
			})
		}

		return routerConstructor({ name: "CopilotSearches" })
	}

	/** With a name, the page scrolls to that connector's card and highlights it (#1392). */
	function routeConnectors(connector?: string) {
		return routerConstructor({ name: "Connectors", query: connector ? { connector } : undefined })
	}

	function routeGraylogPipelines(rule?: string) {
		return routerConstructor({ name: "Graylog-Pipelines", query: rule ? { rule } : {} })
	}

	function routeSocUsers(userId?: string | number) {
		return routerConstructor({ name: "Soc-Users", query: userId ? { user_id: userId } : {} })
	}

	/** The User Behavior page, opened on a customer and optionally one UBA alert or entity drawer. */
	function routeUba(params?: { customer?: string; alert?: string; entity?: string; tab?: string }) {
		const query: Record<string, string> = {}
		if (params?.customer) query.customer = params.customer
		if (params?.tab) query.tab = params.tab
		if (params?.alert) query.alert = params.alert
		else if (params?.entity) query.entity = params.entity
		return routerConstructor({ name: "Uba", query })
	}

	/** One UBA alert's page. */
	function routeUbaAlert(customerCode: string, alertId: string) {
		return routerConstructor({ name: "UbaAlert", params: { customerCode, alertId } })
	}

	/** One UBA entity's page (a person, an account or a computer), by its UBA entity key. */
	function routeUbaEntity(customerCode: string, entityKey: string) {
		return routerConstructor({ name: "UbaEntity", params: { customerCode, entityKey } })
	}

	function routeIncidentManagementAlerts(alertId?: number) {
		if (alertId != null) {
			return routerConstructor({
				name: "IncidentManagement-Alert",
				params: { id: alertId.toString() }
			})
		}

		return routerConstructor({ name: "IncidentManagement-Alerts" })
	}

	function routeIncidentManagementAlertAsset(alertId?: number, assetId?: number) {
		if (alertId != null && assetId != null) {
			return routerConstructor({
				name: "IncidentManagement-AlertAsset",
				params: { alertId: alertId.toString(), assetId: assetId.toString() }
			})
		}

		if (alertId != null) {
			return routeIncidentManagementAlerts(alertId)
		}

		return routerConstructor({ name: "IncidentManagement-Alerts" })
	}

	function routeIncidentManagementAlertIoc(alertId?: number, iocId?: number) {
		if (alertId != null && iocId != null) {
			return routerConstructor({
				name: "IncidentManagement-AlertIoc",
				params: { alertId: alertId.toString(), iocId: iocId.toString() }
			})
		}

		if (alertId != null) {
			return routeIncidentManagementAlerts(alertId)
		}

		return routerConstructor({ name: "IncidentManagement-Alerts" })
	}

	function routeIncidentManagementAlertIocNew(alertId?: number) {
		if (alertId != null) {
			return routerConstructor({
				name: "IncidentManagement-AlertIocNew",
				params: { alertId: alertId.toString() }
			})
		}

		return routerConstructor({ name: "IncidentManagement-Alerts" })
	}

	function routeIncidentManagementCases(caseId?: number) {
		if (caseId != null) {
			return routerConstructor({
				name: "IncidentManagement-Case",
				params: { id: caseId.toString() }
			})
		}

		return routerConstructor({ name: "IncidentManagement-Cases" })
	}

	function routeIncidentManagementCaseNew() {
		return routerConstructor({ name: "IncidentManagement-CaseNew" })
	}

	function routeIncidentManagementCaseTemplates() {
		return routerConstructor({ name: "IncidentManagement-CaseTemplates" })
	}

	function routeIncidentManagementCaseTemplate(templateId?: number) {
		if (templateId != null) {
			return routerConstructor({
				name: "IncidentManagement-CaseTemplate",
				params: { id: templateId.toString() }
			})
		}

		return routerConstructor({ name: "IncidentManagement-CaseTemplates" })
	}

	function routeIncidentManagementCaseTemplateNew() {
		return routerConstructor({ name: "IncidentManagement-CaseTemplateNew" })
	}

	function routeIncidentManagementCaseTemplateLibraryEntry(key?: string) {
		if (key) {
			return routerConstructor({
				name: "IncidentManagement-CaseTemplateLibraryEntry",
				params: { key }
			})
		}

		return routerConstructor({ name: "IncidentManagement-CaseTemplates" })
	}

	function routeIncidentManagementSources() {
		return routerConstructor({ name: "IncidentManagement-Sources" })
	}

	function routeIncidentManagementExclusionRuleNew() {
		return routerConstructor({ name: "IncidentManagement-ExclusionRuleNew" })
	}

	function routeIncidentManagementExclusionRule(exclusionId?: number) {
		if (exclusionId != null) {
			return routerConstructor({
				name: "IncidentManagement-ExclusionRule",
				params: { id: exclusionId.toString() }
			})
		}

		return routerConstructor({ name: "IncidentManagement-Sources" })
	}

	function routeIncidentManagementSourceNew() {
		return routerConstructor({ name: "IncidentManagement-SourceNew" })
	}

	function routeIncidentManagementSource(source?: string) {
		if (source) {
			return routerConstructor({
				name: "IncidentManagement-Source",
				params: { source }
			})
		}

		return routerConstructor({ name: "IncidentManagement-Sources" })
	}

	/**
	 * `source_name` names the event source outright; `index_name` names a concrete index
	 * and lets Event Search resolve the source from it, for callers (an alert's asset)
	 * that hold the index but not the source. `source_name` wins when both are given.
	 */
	function routeEventSearch(params?: {
		customer_code?: string
		source_name?: string
		index_name?: string
		query?: string
	}) {
		const routeQuery: Record<string, string> = {}
		if (params?.customer_code) routeQuery.customer_code = params.customer_code
		if (params?.source_name) routeQuery.source_name = params.source_name
		if (params?.index_name) routeQuery.index_name = params.index_name
		if (params?.query) routeQuery.query = params.query
		return routerConstructor({ name: "EventSearch", query: routeQuery })
	}

	// The response-playbook builder, optionally pre-filled from an alert (its entities seed the run).
	function routeResponseBuilder(alertId?: number) {
		if (alertId != null) {
			return routerConstructor({ name: "ResponseBuilder", query: { alert: alertId.toString() } })
		}
		return routerConstructor({ name: "ResponseBuilder" })
	}

	function routeEventSearchEvent(customerCode?: string, sourceName?: string, indexName?: string, eventId?: string) {
		if (customerCode && sourceName && indexName && eventId) {
			// vue-router percent-encodes params on resolve and decodes them on read — do not pre-encode
			return routerConstructor({
				name: "EventSearch-Event",
				params: { customerCode, sourceName, indexName, eventId }
			})
		}

		return routerConstructor({ name: "EventSearch" })
	}

	function routeSSOConfig() {
		return routerConstructor({ name: "SSOConfig" })
	}

	function routeAudit(auditId?: number) {
		if (auditId != null) {
			return routerConstructor({
				name: "AuditEntry",
				params: { id: auditId.toString() }
			})
		}

		return routerConstructor({ name: "Audit" })
	}

	function routeThirdPartyIntegration(integrationId?: number) {
		if (integrationId != null) {
			return routerConstructor({
				name: "ExternalServices-ThirdPartyIntegration",
				params: { id: integrationId.toString() }
			})
		}

		return routerConstructor({ name: "ExternalServices-ThirdPartyIntegrations" })
	}

	function routeNetworkConnector(networkConnectorId?: number) {
		if (networkConnectorId != null) {
			return routerConstructor({
				name: "ExternalServices-NetworkConnector",
				params: { id: networkConnectorId.toString() }
			})
		}

		return routerConstructor({ name: "ExternalServices-NetworkConnectors" })
	}

	function routeSchedulerJob(jobId?: string) {
		if (jobId) {
			return routerConstructor({
				name: "SchedulerJob",
				params: { id: jobId }
			})
		}

		return routerConstructor({ name: "Scheduler" })
	}

	function routeUser(userId?: number) {
		if (userId != null) {
			return routerConstructor({
				name: "UserView",
				params: { id: userId.toString() }
			})
		}

		return routerConstructor({ name: "Users" })
	}

	function routeUserNew() {
		return routerConstructor({ name: "UserNew" })
	}

	function routeDetectionCatalogStory(storyName?: string) {
		if (storyName) {
			return routerConstructor({
				name: "DetectionCatalogStory",
				params: { name: storyName }
			})
		}

		return routerConstructor({ name: "DetectionCatalog" })
	}

	function routeDetectionCatalogDetection(detectionId?: string) {
		if (detectionId) {
			return routerConstructor({
				name: "DetectionCatalogDetection",
				params: { id: detectionId }
			})
		}

		return routerConstructor({ name: "DetectionCatalog" })
	}

	function routeDetectionCatalogCoverageGap(techniqueId?: string) {
		if (techniqueId) {
			return routerConstructor({
				name: "DetectionCatalogCoverageGap",
				params: { techniqueId }
			})
		}

		return routerConstructor({ name: "DetectionCatalog" })
	}

	function routeDetectionCatalogComplianceGroup(framework?: string, control?: string) {
		if (framework && control) {
			return routerConstructor({
				name: "DetectionCatalogComplianceGroup",
				params: { framework, control }
			})
		}

		return routerConstructor({ name: "DetectionCatalog" })
	}

	function routeDetectionCatalogWazuhRule(ruleId?: number) {
		if (ruleId != null) {
			return routerConstructor({
				name: "DetectionCatalogWazuhRule",
				params: { id: ruleId.toString() }
			})
		}

		return routerConstructor({ name: "DetectionCatalog" })
	}

	/** `duplicate` opens the list with a copy of that template loaded in the form. */
	function routeMessageTemplates(params?: { duplicate?: number }) {
		return routerConstructor({
			name: "MessageTemplates",
			query: params?.duplicate != null ? { duplicate: params.duplicate.toString() } : {}
		})
	}

	function routeMessageTemplateNew() {
		return routerConstructor({ name: "MessageTemplateNew" })
	}

	function routeMessageTemplate(templateId?: number) {
		if (templateId != null) {
			return routerConstructor({
				name: "MessageTemplate",
				params: { id: templateId.toString() }
			})
		}

		return routeMessageTemplates()
	}

	function routeInternalNotificationRouteNew() {
		return routerConstructor({ name: "InternalNotificationNew" })
	}

	function routeInternalNotificationRoute(routeId?: number) {
		if (routeId != null) {
			return routerConstructor({
				name: "InternalNotification",
				params: { id: routeId.toString() }
			})
		}

		return routerConstructor({ name: "InternalNotifications" })
	}

	function routeAiAnalystJob(jobId?: string) {
		if (jobId) {
			return routerConstructor({
				name: "AiAnalystJob",
				params: { id: jobId }
			})
		}

		return routerConstructor({ name: "AiAnalyst" })
	}

	function routeAiAnalystIoc(iocId?: number) {
		if (iocId != null) {
			return routerConstructor({
				name: "AiAnalystIoc",
				params: { id: iocId.toString() }
			})
		}

		return routerConstructor({ name: "AiAnalyst" })
	}

	function routeAiAnalystFeedbackReview(reviewId?: number) {
		if (reviewId != null) {
			return routerConstructor({
				name: "AiAnalystFeedbackReview",
				params: { id: reviewId.toString() }
			})
		}

		return routerConstructor({ name: "AiAnalyst" })
	}

	function routeAiAnalystReport(reportId?: number) {
		if (reportId != null) {
			return routerConstructor({
				name: "AiAnalystReport",
				params: { id: reportId.toString() }
			})
		}

		return routerConstructor({ name: "AiAnalyst" })
	}

	return {
		goBack,
		routeCustomer,
		routeCustomerHealthcheckAgent,
		routeAgent,
		routeAgentArtifact,
		routeAgentVulnerability,
		routeAgentSca,
		routeAgentScaCheck,
		routeVulnerabilityOverviewItem,
		routePatchTuesdayItem,
		routeScaPolicy,
		routeGitHubAuditConfig,
		routeGitHubAuditConfigNew,
		routeIndex,
		routeLicense,
		routeHealthcheck,
		routeMetrics,
		routeGraylogMetrics,
		routeDashboard,
		routeGraylogManagement,
		routeSocAlerts,
		routeGraylogPipelines,
		routeSocUsers,
		routeAlerts,
		routeAlertsSiemSummary,
		routeAlertsSiemAlert,
		routeAlertsMitre,
		routeAlertsMitreTechnique,
		routeAlertsMitreTechniques,
		routeAlertsMitreEvent,
		routeAlertsMitreGroup,
		routeAlertsMitreMitigation,
		routeAlertsMitreSoftware,
		routeAlertsMitreTactic,
		routeAlertsAtomicRedTeam,
		routeAlertsAtomicRedTeamTechnique,
		routeConnectors,
		routeCopilotAction,
		routeCopilotSearchRule,
		routeUba,
		routeUbaAlert,
		routeUbaEntity,
		routeIncidentManagementAlerts,
		routeIncidentManagementAlertAsset,
		routeIncidentManagementAlertIoc,
		routeIncidentManagementAlertIocNew,
		routeIncidentManagementCases,
		routeIncidentManagementCaseNew,
		routeIncidentManagementCaseTemplates,
		routeIncidentManagementCaseTemplate,
		routeIncidentManagementCaseTemplateNew,
		routeIncidentManagementCaseTemplateLibraryEntry,
		routeIncidentManagementSources,
		routeIncidentManagementExclusionRuleNew,
		routeIncidentManagementExclusionRule,
		routeIncidentManagementSourceNew,
		routeIncidentManagementSource,
		routeEventSearch,
		routeResponseBuilder,
		routeEventSearchEvent,
		routeSSOConfig,
		routeAudit,
		routeThirdPartyIntegration,
		routeNetworkConnector,
		routeSchedulerJob,
		routeUser,
		routeUserNew,
		routeDetectionCatalogStory,
		routeDetectionCatalogDetection,
		routeDetectionCatalogWazuhRule,
		routeDetectionCatalogCoverageGap,
		routeDetectionCatalogComplianceGroup,
		routeMessageTemplates,
		routeMessageTemplateNew,
		routeMessageTemplate,
		routeInternalNotificationRouteNew,
		routeInternalNotificationRoute,
		routeAiAnalystJob,
		routeAiAnalystIoc,
		routeAiAnalystFeedbackReview,
		routeAiAnalystReport
	}
}
