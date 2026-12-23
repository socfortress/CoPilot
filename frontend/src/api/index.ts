import activeResponse from "./endpoints/active-response"
import agents from "./endpoints/agents"
import aiAnalyst from "./endpoints/ai-analyst"
import alerts from "./endpoints/alerts"
import announcements from "./endpoints/announcements"
import artifacts from "./endpoints/artifacts"
import askSocfortress from "./endpoints/ask-socfortress"
import attackSurface from "./endpoints/attack-surface"
import audit from "./endpoints/audit"
import auth from "./endpoints/auth"
import cloudAssessment from "./endpoints/cloud-assessment"
import connectors from "./endpoints/connectors"
import copilotAction from "./endpoints/copilot-action"
import copilotMCP from "./endpoints/copilot-mcp"
import copilotSearches from "./endpoints/copilot-searches"
import correlation from "./endpoints/correlation"
import criticalityRules from "./endpoints/criticality-rules"
import customerKnowledge from "./endpoints/customer-knowledge"
import customerPortal from "./endpoints/customer-portal"
import customerWaf from "./endpoints/customer-waf"
import customers from "./endpoints/customers"
import detectionCatalog from "./endpoints/detection-catalog"
import fileAnalysis from "./endpoints/file-analysis"
import flow from "./endpoints/flow"
import githubAudit from "./endpoints/github-audit"
import graylog from "./endpoints/graylog"
import healthchecks from "./endpoints/healthchecks"
import incidentManagement from "./endpoints/incidentManagement"
import incidentReports from "./endpoints/incidentReports"
import integrations from "./endpoints/integrations"
import license from "./endpoints/license"
import logs from "./endpoints/logs"
import metrics from "./endpoints/metrics"
import monitoringAlerts from "./endpoints/monitoring-alerts"
import networkConnectors from "./endpoints/network-connectors"
import notifications from "./endpoints/notifications"
import opencti from "./endpoints/opencti"
import passkey from "./endpoints/passkey"
import patchTuesday from "./endpoints/patch-tuesday"
import playbooks from "./endpoints/playbooks"
import portainer from "./endpoints/portainer"
import reporting from "./endpoints/reporting"
import sca from "./endpoints/sca"
import scheduler from "./endpoints/scheduler"
import security from "./endpoints/security"
import shuffle from "./endpoints/shuffle"
import sidebarContext from "./endpoints/sidebar-context"
import siem from "./endpoints/siem"
import sigma from "./endpoints/sigma"
import snapshots from "./endpoints/snapshots"
import soc from "./endpoints/soc"
import socManagement from "./endpoints/soc-management"
import socRequests from "./endpoints/soc-requests"
import sso from "./endpoints/sso"
import stackProvisioning from "./endpoints/stack-provisioning"
import sysmonConfig from "./endpoints/sysmon-config"
import tagRbac from "./endpoints/tag-rbac"
import talon from "./endpoints/talon"
import talonActions from "./endpoints/talonActions"
import talonAutomation from "./endpoints/talonAutomation"
import talonHealth from "./endpoints/talonHealth"
import talonMemory from "./endpoints/talonMemory"
import talonOps from "./endpoints/talonOps"
import talonPortalReview from "./endpoints/talonPortalReview"
import talonUsage from "./endpoints/talonUsage"
import talonV2 from "./endpoints/talonV2"
import threatIntel from "./endpoints/threat-intel"
import totp from "./endpoints/totp"
import uba from "./endpoints/uba"
import users from "./endpoints/users"
import version from "./endpoints/version"
import vulnerabilities from "./endpoints/vulnerabilities"
import wazuh from "./endpoints/wazuh"
import wazuhRulePacks from "./endpoints/wazuh-rule-packs"
import indices from "./endpoints/wazuh/indices"
import webVulnerabilityAssessment from "./endpoints/web-vulnerability-assessment"

export default {
	agents,
	aiAnalyst,
	alerts,
	artifacts,
	auth,
	audit,
	connectors,
	copilotAction,
	criticalityRules,
	wazuhRulePacks,
	graylog,
	indices,
	soc,
	socManagement,
	healthchecks,
	threatIntel,
	askSocfortress,
	customers,
	logs,
	metrics,
	flow,
	integrations,
	monitoringAlerts,
	activeResponse,
	stackProvisioning,
	reporting,
	license,
	githubAudit,
	scheduler,
	networkConnectors,
	notifications,
	copilotSearches,
	correlation,
	detectionCatalog,
	fileAnalysis,
	cloudAssessment,
	attackSurface,
	webVulnerabilityAssessment,
	incidentManagement,
	incidentReports,
	sigma,
	users,
	sysmonConfig,
	vulnerabilities,
	sca,
	security,
	siem,
	wazuh,
	patchTuesday,
	portainer,
	playbooks,
	shuffle,
	copilotMCP,
	customerKnowledge,
	customerPortal,
	customerWaf,
	version,
	announcements,
	sidebarContext,
	snapshots,
	tagRbac,
	talon,
	talonActions,
	talonAutomation,
	talonHealth,
	talonMemory,
	talonOps,
	talonPortalReview,
	talonUsage,
	talonV2,
	opencti,
	uba,
	sso,
	totp,
	passkey,
	socRequests
}
