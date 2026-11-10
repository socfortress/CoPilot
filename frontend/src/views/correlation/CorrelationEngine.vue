<template>
	<div class="page flex flex-col gap-6">
		<!-- Header -->
		<header class="flex flex-col gap-4">
			<div class="flex flex-wrap items-end justify-between gap-3">
				<div class="flex flex-col gap-1">
					<div class="flex items-center gap-3">
						<Icon :name="EngineIcon" :size="22" />
						<h2 class="text-2xl font-semibold">Correlation Engine</h2>
					</div>
					<p class="text-secondary max-w-3xl text-sm">
						Deterministic cross-alert linking, scoring, and follow-up hunting on top of CoPilot Searches.
						The engine groups the alerts that belong together into incidents, links them by process
						lineage / logon session / shared artifact, scores each incident, and runs related and
						newly-authored searches around it. This surface reads those runs back.
					</p>
				</div>

				<div class="flex flex-wrap items-end gap-2">
					<div class="flex flex-col gap-1">
						<span class="text-secondary text-xs">Customer</span>
						<n-select
							v-model:value="customerCode"
							:options="customerOptions"
							:loading="loadingCustomers"
							filterable
							placeholder="Select a customer"
							style="width: 240px"
							@update:value="onCustomerChange"
						/>
					</div>

					<n-button :loading="loadingRuns" tertiary @click="loadRuns">
						<template #icon><Icon :name="RefreshIcon" /></template>
						Refresh
					</n-button>

					<n-tooltip v-if="isAdmin" trigger="hover">
						<template #trigger>
							<n-button
								type="primary"
								:loading="simulating"
								:disabled="!customerCode"
								@click="onSimulate"
							>
								<template #icon><Icon :name="SimulateIcon" /></template>
								Simulate an alert
							</n-button>
						</template>
						Fabricate a realistic multi-alert incident (credential-dump → lateral move → collection),
						run the real engine over it, and persist a run so you can see it end-to-end.
					</n-tooltip>
				</div>
			</div>

			<!-- Coverage strip -->
			<div v-if="coverage" class="flex flex-wrap gap-3">
				<div v-for="tile in coverageTiles" :key="tile.label" class="corr-tile">
					<Icon :name="tile.icon" :size="18" class="text-secondary" />
					<div class="flex flex-col leading-tight">
						<span class="text-lg font-semibold">{{ tile.value }}</span>
						<span class="text-secondary text-xs">{{ tile.label }}</span>
					</div>
				</div>
			</div>
		</header>

		<!-- Body: runs | worklist -->
		<div class="corr-body">
			<!-- Runs rail -->
			<aside class="corr-runs">
				<div class="mb-2 flex items-center justify-between">
					<span class="text-sm font-semibold">Runs</span>
					<n-tag size="small" :bordered="false">{{ runs.length }}</n-tag>
				</div>

				<n-spin :show="loadingRuns">
					<div v-if="!runs.length && !loadingRuns" class="text-secondary py-8 text-center text-sm">
						No runs yet.
						<template v-if="isAdmin"><br />Click <b>Simulate an alert</b> to create one.</template>
					</div>
					<div v-else class="flex flex-col gap-2">
						<button
							v-for="run in runs"
							:key="run.run_id"
							class="corr-run-item"
							:class="{ active: run.run_id === selectedRunId }"
							@click="selectRun(run.run_id)"
						>
							<div class="flex items-center justify-between gap-2">
								<span class="font-mono text-xs">{{ shortId(run.run_id) }}</span>
								<n-tag size="tiny" :bordered="false" type="info">
									{{ run.incident_count }} inc
								</n-tag>
							</div>
							<span class="text-secondary text-xs">{{ formatTime(run.created_at) }}</span>
						</button>
					</div>
				</n-spin>
			</aside>

			<!-- Worklist / detail -->
			<section class="corr-main">
				<n-spin :show="loadingIncidents">
					<div v-if="!selectedRunId" class="text-secondary py-16 text-center text-sm">
						Select a run on the left to see its correlated incidents.
					</div>

					<div v-else-if="!worklist.length && !loadingIncidents" class="text-secondary py-16 text-center text-sm">
						This run produced no incidents.
					</div>

					<div v-else class="flex flex-col gap-3">
						<div class="flex items-center justify-between">
							<span class="text-sm font-semibold">Triage worklist — most urgent first</span>
							<span class="text-secondary text-xs">{{ worklist.length }} incident(s)</span>
						</div>

						<button
							v-for="inc in worklist"
							:key="inc.incident_id"
							class="corr-inc-card"
							:class="`band-${inc.band || 'low'}`"
							@click="openIncident(inc.incident_id)"
						>
							<div class="flex items-start justify-between gap-3">
								<div class="flex items-center gap-2">
									<n-tag :type="bandType(inc.band)" size="small" :bordered="false" class="uppercase">
										{{ inc.band || "low" }}
									</n-tag>
									<span class="text-lg font-semibold">{{ inc.score ?? "—" }}</span>
									<span class="text-secondary text-xs">score</span>
								</div>
								<Icon :name="ChevronIcon" :size="18" class="text-secondary" />
							</div>

							<div class="corr-inc-subjects">
								<Icon :name="HostIcon" :size="14" class="text-secondary" />
								<span class="font-mono text-sm">{{ (inc.subjects || []).join(", ") || "—" }}</span>
							</div>

							<div class="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
								<span class="text-secondary">
									<b class="text-default">{{ inc.alert_count ?? 0 }}</b> alerts in
									<b class="text-default">{{ inc.group_count ?? 0 }}</b> groups
								</span>
								<span v-if="inc.followup_hits != null" class="text-secondary">
									<Icon :name="HuntIcon" :size="12" />
									<b class="text-default">{{ inc.followup_hits }}</b> follow-up hits
								</span>
							</div>

							<div v-if="(inc.tactics || []).length" class="flex flex-wrap gap-1">
								<n-tag v-for="t in inc.tactics" :key="t" size="tiny" :bordered="false">{{ t }}</n-tag>
							</div>
						</button>
					</div>
				</n-spin>
			</section>
		</div>

		<!-- Incident detail drawer -->
		<n-drawer v-model:show="showDetail" :width="640" placement="right">
			<n-drawer-content v-if="detail" :title="`Incident #${detail.incident_id}`" closable>
				<div class="flex flex-col gap-5">
					<!-- Summary -->
					<div class="flex flex-wrap items-center gap-3">
						<n-tag :type="bandType(detail.score?.band)" size="small" :bordered="false" class="uppercase">
							{{ detail.score?.band || "low" }}
						</n-tag>
						<span class="text-2xl font-semibold">{{ detail.score?.score ?? "—" }}</span>
						<span class="text-secondary text-xs">correlation score</span>
					</div>

					<div class="corr-kv">
						<div><span class="text-secondary">Subjects</span><span class="font-mono">{{ detail.subjects.join(", ") || "—" }}</span></div>
						<div><span class="text-secondary">Span</span><span>{{ formatTime(detail.first_seen) }} → {{ formatTime(detail.last_seen) }}</span></div>
						<div><span class="text-secondary">Alerts</span><span>{{ detail.alert_count }} in {{ detail.group_count }} groups</span></div>
						<div v-if="detail.copilot_alert_ids.length"><span class="text-secondary">CoPilot alerts</span><span class="font-mono">{{ detail.copilot_alert_ids.join(", ") }}</span></div>
					</div>

					<div v-if="detail.tactics.length" class="flex flex-wrap gap-1">
						<n-tag v-for="t in detail.tactics" :key="t" size="small" :bordered="false" type="warning">{{ t }}</n-tag>
					</div>

					<!-- Score factors -->
					<div v-if="detail.score?.factors?.length" class="corr-section">
						<h4 class="corr-h4">Why it scored {{ detail.score.score }}</h4>
						<div class="flex flex-col gap-1.5">
							<div v-for="f in detail.score.factors" :key="f.name" class="corr-factor">
								<n-tag size="tiny" :bordered="false" :type="f.points >= 0 ? 'success' : 'error'">
									{{ f.points >= 0 ? "+" : "" }}{{ f.points }}
								</n-tag>
								<span class="text-sm font-medium">{{ f.name }}</span>
								<span v-if="f.detail" class="text-secondary text-xs">{{ f.detail }}</span>
							</div>
						</div>
					</div>

					<!-- Groups -->
					<div class="corr-section">
						<h4 class="corr-h4">Detection groups ({{ detail.groups.length }})</h4>
						<div class="flex flex-col gap-2">
							<div v-for="g in detail.groups" :key="g.id" class="corr-group">
								<div class="flex items-center justify-between gap-2">
									<span class="text-sm font-medium">{{ g.detection.title }}</span>
									<n-tag size="tiny" :bordered="false">#{{ g.id }}</n-tag>
								</div>
								<div class="text-secondary flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
									<span><Icon :name="HostIcon" :size="12" /> <span class="font-mono">{{ g.subject }}</span></span>
									<span v-if="g.actor"><Icon :name="ProcIcon" :size="12" /> <span class="font-mono">{{ g.actor }}</span></span>
									<span>{{ g.alert_count }} alert(s)</span>
									<span v-if="g.detection.rule" class="font-mono">rule {{ g.detection.rule }}</span>
								</div>
								<div v-if="g.techniques.length || g.tactics.length" class="flex flex-wrap gap-1">
									<n-tag v-for="t in g.techniques" :key="t" size="tiny" :bordered="false" type="info">{{ t }}</n-tag>
									<n-tag v-for="t in g.tactics" :key="t" size="tiny" :bordered="false">{{ t }}</n-tag>
								</div>
							</div>
						</div>
					</div>

					<!-- Links -->
					<div v-if="detail.links.length" class="corr-section">
						<h4 class="corr-h4">Links ({{ detail.links.length }})</h4>
						<div class="flex flex-col gap-1.5">
							<div v-for="(l, i) in detail.links" :key="i" class="corr-link">
								<span class="font-mono text-xs">#{{ l.a }}</span>
								<Icon :name="LinkIcon" :size="14" class="text-secondary" />
								<span class="font-mono text-xs">#{{ l.b }}</span>
								<n-tag size="tiny" :bordered="false" :type="l.strength >= 2 ? 'success' : 'default'">
									{{ l.type }}
								</n-tag>
								<span class="text-secondary truncate text-xs" :title="l.key">{{ l.key }}</span>
							</div>
						</div>
					</div>

					<!-- Follow-up hunt -->
					<div v-if="detail.followup" class="corr-section">
						<h4 class="corr-h4">
							Follow-up hunt
							<span class="text-secondary text-xs font-normal">
								— {{ detail.followup.with_hits }}/{{ detail.followup.result_count }} searches returned hits
							</span>
						</h4>
						<div v-if="detail.followup.scope" class="corr-scope" :title="detail.followup.scope">
							scope: {{ detail.followup.scope }}
						</div>
						<div class="flex flex-col gap-2">
							<div
								v-for="(res, i) in sortedFollowups"
								:key="i"
								class="corr-followup"
								:class="{ hit: res.hits > 0 }"
							>
								<div class="flex items-center justify-between gap-2">
									<span class="text-sm font-medium">{{ res.name }}</span>
									<n-tag size="small" :bordered="false" :type="res.hits > 0 ? 'success' : 'default'">
										{{ res.hits }} hit{{ res.hits === 1 ? "" : "s" }}
									</n-tag>
								</div>
								<div class="text-secondary flex flex-wrap items-center gap-x-3 text-xs">
									<span>src {{ res.source }}</span>
									<span v-if="res.pivot_on?.length">pivot {{ res.pivot_on.join(", ") }}</span>
									<span v-if="res.window">window {{ res.window }}</span>
									<span v-if="res.expensive" class="text-warning">expensive</span>
								</div>
								<div v-if="res.reason" class="text-secondary text-xs italic">{{ res.reason }}</div>
								<code v-if="res.query" class="corr-query">{{ res.query }}</code>
								<div v-if="res.error" class="text-error text-xs">error: {{ res.error }}</div>
							</div>
						</div>
					</div>

					<div v-else class="text-secondary text-sm">
						No follow-up hunt attached (the indexer was unavailable at run time).
					</div>
				</div>
			</n-drawer-content>
		</n-drawer>
	</div>
</template>

<script setup lang="ts">
import type { SelectOption } from "naive-ui"
import type {
	CorrelationCoverage,
	CorrelationFollowupResult,
	CorrelationIncident,
	CorrelationIncidentSummary,
	CorrelationRunManifest
} from "@/types/correlation.d"
import { NButton, NDrawer, NDrawerContent, NSelect, NSpin, NTag, NTooltip, useMessage } from "naive-ui"
import { computed, onBeforeMount, ref } from "vue"
import { useRoute } from "vue-router"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useAuthStore } from "@/stores/auth"
import { getApiErrorMessage } from "@/utils"
import dayjs from "@/utils/dayjs"

const EngineIcon = "carbon:assembly-cluster"
const RefreshIcon = "carbon:renew"
const SimulateIcon = "carbon:play-filled-alt"
const ChevronIcon = "carbon:chevron-right"
const HostIcon = "carbon:bare-metal-server"
const ProcIcon = "carbon:process"
const HuntIcon = "carbon:search"
const LinkIcon = "carbon:connect"
const CoverageIcon = "carbon:chart-relationship"
const RuleIcon = "carbon:rule"

const message = useMessage()
const route = useRoute()
const authStore = useAuthStore()
const isAdmin = computed(() => authStore.isAdmin)

const customerCode = ref<string | null>(null)
const customerOptions = ref<SelectOption[]>([])
const loadingCustomers = ref(false)

const runs = ref<CorrelationRunManifest[]>([])
const selectedRunId = ref<string | null>(null)
const loadingRuns = ref(false)

const worklist = ref<CorrelationIncidentSummary[]>([])
const loadingIncidents = ref(false)

const detail = ref<CorrelationIncident | null>(null)
const showDetail = ref(false)

const coverage = ref<CorrelationCoverage | null>(null)

const simulating = ref(false)

const coverageTiles = computed(() => {
	const c = coverage.value
	if (!c) return []
	return [
		{ label: "Searches with correlation", value: `${c.with_enrichment_searches + c.with_related_rules}`, icon: CoverageIcon },
		{ label: "Enrichment searches", value: c.total_enrichment_searches.toLocaleString(), icon: HuntIcon },
		{ label: "Related rules", value: c.total_related_rules.toLocaleString(), icon: RuleIcon },
		{ label: "Rules in corpus", value: c.total_rules.toLocaleString(), icon: EngineIcon }
	]
})

const sortedFollowups = computed<CorrelationFollowupResult[]>(() => {
	const results = detail.value?.followup?.results || []
	return [...results].sort((a, b) => b.hits - a.hits)
})

function bandType(band?: string | null): "error" | "warning" | "info" | "default" {
	switch (band) {
		case "critical":
			return "error"
		case "high":
			return "warning"
		case "medium":
			return "info"
		default:
			return "default"
	}
}

function shortId(id: string): string {
	// run ids look like 2026-11-05T10-15-00-123Z-ab12cd; show the tail
	return id.length > 14 ? `…${id.slice(-12)}` : id
}

function formatTime(ts?: string | null): string {
	if (!ts) return "—"
	const d = dayjs(ts)
	return d.isValid() ? d.format("MMM D, HH:mm:ss") : ts
}

async function loadCustomers() {
	loadingCustomers.value = true
	try {
		const res = await Api.customers.getCustomers({})
		const list = res.data?.customers || []
		customerOptions.value = list.map(c => ({ label: `${c.customer_name} (${c.customer_code})`, value: c.customer_code }))
		if (!customerCode.value && list.length) {
			customerCode.value = list[0].customer_code
		}
	} catch (err) {
		message.error(getApiErrorMessage(err))
	} finally {
		loadingCustomers.value = false
	}
}

async function loadCoverage() {
	try {
		const res = await Api.correlation.coverage()
		coverage.value = res.data
	} catch {
		// coverage is a nicety; never block the page over it
		coverage.value = null
	}
}

async function loadRuns() {
	if (!customerCode.value) return
	loadingRuns.value = true
	try {
		const res = await Api.correlation.listRuns(customerCode.value)
		runs.value = res.data || []
		// keep the selection if it still exists, else pick the newest
		if (!runs.value.find(r => r.run_id === selectedRunId.value)) {
			selectedRunId.value = runs.value[0]?.run_id ?? null
		}
		if (selectedRunId.value) await loadWorklist()
		else worklist.value = []
	} catch (err) {
		message.error(getApiErrorMessage(err))
	} finally {
		loadingRuns.value = false
	}
}

async function loadWorklist() {
	if (!customerCode.value || !selectedRunId.value) return
	loadingIncidents.value = true
	try {
		const res = await Api.correlation.triage(customerCode.value, selectedRunId.value)
		worklist.value = res.data || []
	} catch (err) {
		message.error(getApiErrorMessage(err))
		worklist.value = []
	} finally {
		loadingIncidents.value = false
	}
}

async function selectRun(runId: string) {
	selectedRunId.value = runId
	await loadWorklist()
}

async function openIncident(incidentId: number) {
	if (!customerCode.value || !selectedRunId.value) return
	try {
		const res = await Api.correlation.getIncident(customerCode.value, selectedRunId.value, incidentId)
		detail.value = res.data
		showDetail.value = true
	} catch (err) {
		message.error(getApiErrorMessage(err))
	}
}

async function onSimulate() {
	if (!customerCode.value) return
	simulating.value = true
	try {
		const res = await Api.correlation.simulate(customerCode.value)
		const r = res.data
		message.success(
			`Simulated incident: ${r.incident_count} incident(s), ${r.followup_hunts} follow-up hunt(s). Loading…`
		)
		await loadRuns()
		selectedRunId.value = r.run_id
		await loadWorklist()
		// auto-open the top incident so the demo lands on something
		if (worklist.value.length) await openIncident(worklist.value[0].incident_id)
	} catch (err) {
		message.error(getApiErrorMessage(err))
	} finally {
		simulating.value = false
	}
}

async function onCustomerChange() {
	selectedRunId.value = null
	worklist.value = []
	detail.value = null
	showDetail.value = false
	await loadRuns()
}

onBeforeMount(async () => {
	// Deep-link from an alert's Correlation tab: ?customer&run&incident lands on that incident.
	const q = route.query
	if (typeof q.customer === "string" && q.customer) customerCode.value = q.customer
	await Promise.all([loadCustomers(), loadCoverage()])
	if (customerCode.value) {
		await loadRuns()
		if (typeof q.run === "string" && q.run && q.run !== selectedRunId.value) {
			selectedRunId.value = q.run
			await loadWorklist()
		}
		if (typeof q.incident === "string" && q.incident) await openIncident(Number(q.incident))
	}
})
</script>

<style scoped lang="scss">
.corr-tile {
	display: flex;
	align-items: center;
	gap: 10px;
	padding: 10px 14px;
	border-radius: var(--border-radius);
	background: var(--bg-secondary-color);
	border: 1px solid var(--border-color);
}

.corr-body {
	display: grid;
	grid-template-columns: 300px 1fr;
	gap: 16px;
	align-items: start;

	@media (max-width: 900px) {
		grid-template-columns: 1fr;
	}
}

.corr-runs {
	padding: 14px;
	border-radius: var(--border-radius);
	background: var(--bg-secondary-color);
	border: 1px solid var(--border-color);
	position: sticky;
	top: 12px;
}

.corr-run-item {
	display: flex;
	flex-direction: column;
	gap: 2px;
	text-align: left;
	padding: 8px 10px;
	border-radius: var(--border-radius);
	border: 1px solid var(--border-color);
	background: var(--bg-color);
	cursor: pointer;
	transition: all 0.15s;

	&:hover {
		border-color: var(--primary-color);
	}

	&.active {
		border-color: var(--primary-color);
		background: var(--primary-010-color, rgba(0, 0, 0, 0.03));
	}
}

.corr-main {
	min-height: 200px;
}

.corr-inc-card {
	display: flex;
	flex-direction: column;
	gap: 8px;
	text-align: left;
	width: 100%;
	padding: 14px 16px;
	border-radius: var(--border-radius);
	background: var(--bg-secondary-color);
	border: 1px solid var(--border-color);
	border-left: 4px solid var(--border-color);
	cursor: pointer;
	transition: all 0.15s;

	&:hover {
		border-color: var(--primary-color);
		transform: translateY(-1px);
	}

	&.band-critical {
		border-left-color: var(--error-color);
	}
	&.band-high {
		border-left-color: var(--warning-color);
	}
	&.band-medium {
		border-left-color: var(--info-color);
	}
	&.band-low {
		border-left-color: var(--success-color);
	}
}

.corr-inc-subjects {
	display: flex;
	align-items: center;
	gap: 6px;
}

.corr-kv {
	display: flex;
	flex-direction: column;
	gap: 8px;

	> div {
		display: flex;
		justify-content: space-between;
		gap: 12px;
		font-size: 13px;
		border-bottom: 1px dashed var(--border-color);
		padding-bottom: 6px;
	}
}

.corr-section {
	display: flex;
	flex-direction: column;
	gap: 10px;
}

.corr-h4 {
	font-size: 14px;
	font-weight: 600;
	margin: 0;
}

.corr-factor {
	display: flex;
	align-items: center;
	gap: 8px;
}

.corr-group,
.corr-followup {
	display: flex;
	flex-direction: column;
	gap: 6px;
	padding: 10px 12px;
	border-radius: var(--border-radius);
	background: var(--bg-secondary-color);
	border: 1px solid var(--border-color);
}

.corr-followup.hit {
	border-color: var(--success-color);
}

.corr-link {
	display: flex;
	align-items: center;
	gap: 8px;
}

.corr-scope {
	font-family: monospace;
	font-size: 11px;
	color: var(--text-secondary-color);
	background: var(--bg-secondary-color);
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius);
	padding: 6px 8px;
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}

.corr-query {
	display: block;
	font-size: 11px;
	background: var(--code-color, var(--bg-color));
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius);
	padding: 6px 8px;
	white-space: pre-wrap;
	word-break: break-word;
}
</style>
