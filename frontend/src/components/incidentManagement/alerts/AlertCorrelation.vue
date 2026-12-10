<template>
	<n-spin :show="loading">
		<!-- Not correlated -->
		<div
			v-if="!loading && !incident"
			class="text-secondary flex items-center gap-2 py-4 text-sm opacity-70"
		>
			<Icon :name="EngineIcon" :size="16" class="opacity-60" />
			<span data-testid="correlation-empty">{{ notCorrelatedText }}</span>
		</div>

		<!-- Correlated -->
		<div v-else-if="incident" class="corr" :class="`band-${band}`">
			<!-- Header -->
			<header class="corr-head">
				<div class="corr-head-row">
					<Icon :name="EngineIcon" :size="16" class="corr-head-icon" />
					<span class="corr-title">Correlated incident</span>
					<span class="corr-badge" :class="`b-${band}`">{{ band }}</span>
					<span class="corr-score">{{ score }}</span>
					<span class="corr-score-cap">score</span>
					<span class="grow" />
					<span v-if="followupHits > 0" class="corr-hits">
						<Icon name="carbon:search" :size="12" />{{ followupHits }} hunt {{ followupHits === 1 ? "hit" : "hits" }}
					</span>
				</div>
				<p v-if="singleAlert" class="corr-summary">
					This alert fired <b>{{ incident.group_count }}</b> correlated
					{{ incident.group_count === 1 ? "detection" : "detections" }} on
					<b>{{ (incident.subjects || []).join(", ") }}</b><template v-if="spanLabel"> over <b>{{ spanLabel }}</b></template>.
				</p>
				<p v-else class="corr-summary">
					This alert is one of <b>{{ distinctAlertIds.length }}</b> alerts across
					<b>{{ incident.group_count }}</b> detections on
					<b>{{ (incident.subjects || []).join(", ") }}</b>, fused into one incident<template
						v-if="spanLabel"
					>
						over <b>{{ spanLabel }}</b>
					</template>.
				</p>

				<!-- Kill chain + view toggle -->
				<div v-if="killChain.length || hasTelemetry" class="corr-kc">
					<template v-for="(t, i) in killChain" :key="t">
						<span class="kc-stage" :style="{ '--kc': tacticColor(t) }">
							<Icon :name="tacticIcon(t)" :size="11" />{{ t }}
						</span>
						<span v-if="i < killChain.length - 1" class="kc-arrow">›</span>
					</template>
					<button v-if="hasTelemetry" class="corr-toggle" @click="hideTelemetry = !hideTelemetry">
						<Icon :name="hideTelemetry ? 'carbon:view' : 'carbon:view-off'" :size="12" />
						{{ hideTelemetry ? "Show all events" : "Hide telemetry" }}
					</button>
				</div>

				<!-- Pivot the incident's entities into Event Search, scoped to that host/user/address. -->
				<div v-if="pivots.length" class="corr-pivots">
					<span class="corr-pivots-label"><Icon name="carbon:search" :size="11" />Pivot to Events</span>
					<button v-for="p in pivots" :key="`${p.type}:${p.value}`" class="corr-pivot" @click="pivotToEvents(p)">
						<Icon :name="pivotIcon(p.type)" :size="11" class="corr-pivot-ico" />
						<span class="corr-pivot-v">{{ p.value }}</span>
						<Icon name="carbon:arrow-up-right" :size="10" class="corr-pivot-go" />
					</button>
					<button v-if="morePivots" class="corr-pivot-more" @click="showAllPivots = !showAllPivots">
						{{ showAllPivots ? "fewer" : `+${(incident.pivots?.length || 0) - PIVOT_LIMIT}` }}
					</button>
				</div>

				<!-- Actions on the whole correlated incident (all its alerts), not just this one. -->
				<AlertCorrelationActions
					:alert-ids="distinctAlertIds"
					:customer-code="props.customerCode"
					:primary-alert-id="props.alertId"
					@updated="emit('updated')"
				/>
			</header>

			<!-- Node inspector (sticky; click a card to open) -->
			<transition name="ins">
				<div v-if="selected" ref="inspectEl" class="corr-inspect" :style="{ '--tac': tacticColor(selected.tactic) }">
					<div class="ins-head">
						<span class="ins-ico"><Icon :name="tacticIcon(selected.tactic)" :size="14" /></span>
						<span class="ins-title">{{ prettyTitle(selected.group.detection.title) }}</span>
						<span v-if="selected.current && !singleAlert" class="cnode-here">this alert</span>
						<span class="grow" />
						<button class="ins-x" @click="selected = null"><Icon name="carbon:close" :size="14" /></button>
					</div>
					<div class="ins-grid">
						<CardKV embedded>
							<template #key>when</template>
							<template #value>{{ timeSpan(selected.group) }}</template>
						</CardKV>
						<CardKV v-if="selected.tactic" embedded>
							<template #key>tactic</template>
							<template #value>{{ selected.tactic }}</template>
						</CardKV>
						<CardKV v-if="selected.group.techniques?.length" embedded>
							<template #key>techniques</template>
							<template #value>{{ selected.group.techniques.join(", ") }}</template>
						</CardKV>
						<CardKV v-if="selected.group.severity" embedded>
							<template #key>severity</template>
							<template #value>{{ selected.group.severity }}</template>
						</CardKV>
						<CardKV v-if="selected.linkType" embedded>
							<template #key>linked by</template>
							<template #value>{{ linkLabel(selected.linkType) }}</template>
						</CardKV>
						<CardKV v-if="selected.group.detection.rule" embedded>
							<template #key>rule</template>
							<template #value>{{ selected.group.detection.rule }}</template>
						</CardKV>
						<CardKV v-if="selected.group.families?.length" embedded>
							<template #key>families</template>
							<template #value>{{ selected.group.families.join(", ") }}</template>
						</CardKV>
						<CardKV embedded>
							<template #key>alerts</template>
							<template #value>{{ selected.group.copilot_alert_ids.map(id => `#${id}`).join("  ") }}</template>
						</CardKV>
					</div>
					<!-- the real log that fired this detection (the full set lives on the alert) -->
					<div v-if="selected.group.sample_event" class="ins-log">
						<button class="corr-log-head" @click="toggleLog(`node:${selected.group.id}`)">
							<Icon
								:name="openLogs.has(`node:${selected.group.id}`) ? 'carbon:chevron-down' : 'carbon:chevron-right'"
								:size="12"
								class="corr-log-chev"
							/>
							<span class="corr-log-title">Raw log that fired this detection</span>
							<span class="corr-log-count">{{ logRows(selected.group.sample_event).length }} fields</span>
						</button>
						<div v-if="openLogs.has(`node:${selected.group.id}`)" class="corr-log-body">
							<button class="corr-log-copy" @click="copyLog(selected.group.sample_event)">
								<Icon name="carbon:copy" :size="11" />Copy JSON
							</button>
							<div v-for="row in logRows(selected.group.sample_event)" :key="row.k" class="corr-log-row">
								<span class="corr-log-k">{{ row.k }}</span>
								<span class="corr-log-v">{{ row.v }}</span>
							</div>
						</div>
					</div>
				</div>
			</transition>

			<!-- The graph -->
			<div class="corr-graphwrap">
				<div class="corr-graph" :style="{ width: `${layout.width}px`, height: `${layout.height}px` }">
					<!-- curved connectors -->
					<svg class="corr-edges" :width="layout.width" :height="layout.height">
						<path
							v-for="(e, i) in layout.edges"
							:key="i"
							:d="e.d"
							class="corr-edge"
							:class="{ strong: e.strong }"
						/>
					</svg>

					<!-- node cards -->
					<div
						v-for="n in layout.nodes"
						:key="n.group.id"
						class="cnode"
						:class="{
							current: n.current && !singleAlert,
							root: n.depth === 0,
							selected: selected?.group.id === n.group.id,
							generic: isGeneric(n.group)
						}"
						:style="{ left: `${n.x}px`, top: `${n.y}px`, '--tac': tacticColor(n.tactic) }"
						@click="selectNode(n)"
					>
						<span class="cnode-rail" />
						<span class="cnode-ico"><Icon :name="tacticIcon(n.tactic)" :size="15" /></span>
						<span class="cnode-main">
							<span class="cnode-titlerow">
								<span class="cnode-title">{{ prettyTitle(n.group.detection.title) }}</span>
								<span v-if="n.current && !singleAlert" class="cnode-here">this alert</span>
							</span>
							<span class="cnode-meta">
								<span v-if="n.tactic" class="cnode-tac">{{ n.tactic }}</span>
								<span v-if="n.linkType" class="cnode-link" :class="{ strong: isStrong(n.linkType) }">
									<Icon :name="LinkIcon" :size="10" />{{ linkLabel(n.linkType) }}
								</span>
								<span class="cnode-host"><Icon :name="HostIcon" :size="10" />{{ shortHost(n.group.subject) }}</span>
								<span v-if="n.group.alert_count > 1" class="cnode-count">×{{ n.group.alert_count }}</span>
							</span>
						</span>
					</div>
				</div>
			</div>

			<!-- Link legend -->
			<div v-if="linkLegend.length" class="corr-legend">
				<span class="corr-legend-label">Links</span>
				<span v-for="l in linkLegend" :key="l.type" class="corr-legend-item">
					<span class="corr-legend-line" :class="{ strong: l.strong }" />{{ l.label }}
				</span>
			</div>

			<!-- Follow-up hunts -->
			<div v-if="followups.length" class="corr-hunts">
				<div class="hunts-head">
					<Icon name="carbon:search" :size="14" class="text-primary" />
					<span>Follow-up hunts</span>
					<Badge type="splitted" size="small" class="ml-auto" :color="followupHits > 0 ? 'success' : undefined">
						<template #label>with hits</template>
						<template #value>{{ followupHits }} / {{ followups.length }}</template>
					</Badge>
				</div>
				<n-collapse :default-expanded-names="firstHitName ? [firstHitName] : []" :accordion="false">
					<n-collapse-item v-for="h in visibleHunts" :key="h.rule_id" :name="h.rule_id">
						<template #header>
							<div class="flex items-center gap-2">
								<Icon
									:name="h.hits > 0 ? 'carbon:checkmark-filled' : 'carbon:search'"
									:size="14"
									:class="h.hits > 0 ? 'text-success' : 'text-tertiary opacity-60'"
								/>
								<span :class="{ 'font-semibold': h.hits > 0 }">{{ h.name }}</span>
							</div>
						</template>
						<template #header-extra>
							<div class="flex items-center gap-2">
								<Badge v-if="(h.pivot_on || []).length" type="splitted" size="small">
									<template #label>pivot</template>
									<template #value>{{ h.pivot_on.join(" · ") }}</template>
								</Badge>
								<Badge type="splitted" size="small" :color="h.hits > 0 ? 'success' : undefined">
									<template #label>hits</template>
									<template #value>{{ h.hits }}</template>
								</Badge>
							</div>
						</template>
						<div class="flex flex-col gap-2 pt-1">
							<p v-if="h.reason" class="text-secondary text-sm">{{ h.reason }}</p>
							<CardKV embedded>
								<template #key>
									query<span v-if="h.window" class="text-tertiary"> · window {{ h.window }}</span>
								</template>
								<template #value><span class="hunt-query">{{ h.query }}</span></template>
							</CardKV>
							<div v-if="(h.samples || []).length" class="flex flex-col gap-1.5">
								<span class="hunts-samples-label">
									Matched logs<template v-if="h.hits > h.samples.length">
										· showing {{ h.samples.length }} of {{ h.hits }}</template>
								</span>
								<div v-for="(s, si) in h.samples" :key="si" class="corr-log">
									<button class="corr-log-head" @click="toggleLog(`${h.rule_id}:${si}`)">
										<Icon
											:name="openLogs.has(`${h.rule_id}:${si}`) ? 'carbon:chevron-down' : 'carbon:chevron-right'"
											:size="12"
											class="corr-log-chev"
										/>
										<span class="corr-log-title">{{ logHeadline(s) }}</span>
										<span class="corr-log-count">{{ logRows(s).length }} fields</span>
									</button>
									<div v-if="openLogs.has(`${h.rule_id}:${si}`)" class="corr-log-body">
										<button class="corr-log-copy" @click="copyLog(s)">
											<Icon name="carbon:copy" :size="11" />Copy JSON
										</button>
										<div v-for="row in logRows(s)" :key="row.k" class="corr-log-row">
											<span class="corr-log-k">{{ row.k }}</span>
											<span class="corr-log-v">{{ row.v }}</span>
										</div>
									</div>
								</div>
							</div>
						</div>
					</n-collapse-item>
				</n-collapse>
				<button v-if="followups.length > 6" class="hunts-more" @click="showAllHunts = !showAllHunts">
					{{ showAllHunts ? "Show fewer" : `Show all ${followups.length}` }}
				</button>
			</div>

			<!-- Footer: links + scoring, compact -->
			<footer class="corr-foot">
				<div v-if="linkSummary.length" class="corr-foot-block">
					<span class="corr-foot-label">Linked by</span>
					<Badge
						v-for="l in linkSummary"
						:key="l.type"
						type="splitted"
						size="small"
						:color="l.strong ? 'success' : undefined"
					>
						<template #label>{{ l.label }}</template>
						<template #value>{{ l.count }}</template>
					</Badge>
				</div>

				<div v-if="incident.score?.factors?.length" class="corr-foot-block">
					<span class="corr-foot-label">Scored {{ score }} from</span>
					<n-tooltip v-for="f in incident.score.factors" :key="f.name" :disabled="!f.detail" trigger="hover">
						<template #trigger>
							<Badge type="splitted" size="small" :color="f.points >= 0 ? 'success' : 'danger'">
								<template #label>{{ f.name }}</template>
								<template #value>{{ f.points >= 0 ? "+" : "" }}{{ f.points }}</template>
							</Badge>
						</template>
						{{ f.detail }}
					</n-tooltip>
				</div>
			</footer>
		</div>
	</n-spin>
</template>

<script setup lang="ts">
import type { CorrelationGroup, CorrelationIncident, CorrelationLink, CorrelationPivot } from "@/types/correlation.d"
import { NCollapse, NCollapseItem, NSpin, NTooltip, useMessage } from "naive-ui"
import { computed, nextTick, onBeforeMount, ref } from "vue"
import Api from "@/api"
import Badge from "@/components/common/Badge.vue"
import CardKV from "@/components/common/cards/CardKV.vue"
import Icon from "@/components/common/Icon.vue"
import { useNavigation } from "@/composables/useNavigation"
import AlertCorrelationActions from "./AlertCorrelationActions.vue"

const props = defineProps<{
	alertId: number
	customerCode: string
}>()
const emit = defineEmits<{
	// An incident-level action changed an alert (status/assignee), so the alert view should refetch.
	(e: "updated"): void
}>()

const EngineIcon = "carbon:assembly-cluster"
const HostIcon = "carbon:bare-metal-server"
const LinkIcon = "carbon:connect"

// Link types ranked by how firmly they tie two detections together. Strong links (shared process
// lineage, the same logon session, a shared artifact) are near-certain; weak ones (same host in a
// time window) are circumstantial. The tree is grown preferring the strongest available link.
const LINK_META: Record<string, { label: string; priority: number; strong: boolean }> = {
	process_lineage: { label: "process lineage", priority: 5, strong: true },
	logon_session: { label: "logon session", priority: 5, strong: true },
	shared_file: { label: "shared file", priority: 4, strong: true },
	cross_source: { label: "cross-source", priority: 3, strong: false },
	user_window: { label: "same user", priority: 2, strong: false },
	campaign: { label: "campaign", priority: 2, strong: false },
	asset_window: { label: "same host", priority: 1, strong: false }
}

// ATT&CK tactic ordering so the kill chain reads left-to-right as the attack progresses.
const TACTIC_ORDER = [
	"Reconnaissance",
"Resource Development",
"Initial Access",
"Execution",
"Persistence",
	"Privilege Escalation",
"Defense Evasion",
"Credential Access",
"Discovery",
	"Lateral Movement",
"Collection",
"Command and Control",
"Exfiltration",
"Impact"
]
// A colour per tactic family (SOC palette hues); unknown tactics fall back to neutral.
const TACTIC_COLOR: Record<string, string> = {
	Reconnaissance: "#6366f1",
"Resource Development": "#7c6df0",
"Initial Access": "#8b5cf6",
	Execution: "#a855f7",
Persistence: "#c026d3",
"Privilege Escalation": "#db2777",
	"Defense Evasion": "#e11d48",
"Credential Access": "#ef4444",
Discovery: "#f97316",
	"Lateral Movement": "#f59e0b",
Collection: "#ca8a04",
"Command and Control": "#65a30d",
	Exfiltration: "#dc2626",
Impact: "#b91c1c"
}
const TACTIC_ICON: Record<string, string> = {
	Reconnaissance: "carbon:search",
"Resource Development": "carbon:tools",
"Initial Access": "carbon:login",
	Execution: "carbon:play-filled-alt",
Persistence: "carbon:pin-filled",
"Privilege Escalation": "carbon:up-to-top",
	"Defense Evasion": "carbon:view-off",
"Credential Access": "carbon:password",
Discovery: "carbon:map",
	"Lateral Movement": "carbon:arrows-horizontal",
Collection: "carbon:archive",
	"Command and Control": "carbon:satellite",
Exfiltration: "carbon:data-share",
Impact: "carbon:fire"
}

const message = useMessage()
const loading = ref(false)
const incident = ref<CorrelationIncident | null>(null)

const band = computed(() => incident.value?.score?.band || "low")
const score = computed(() => incident.value?.score?.score ?? "—")
const followupHits = computed(() => incident.value?.followup?.with_hits ?? 0)

// Distinct CoPilot alerts in the incident. When there is only one, every detection belongs to
// the alert being viewed, so the per-node "this alert" marker distinguishes nothing and is dropped;
// the summary also reads "this alert fired N detections" rather than "one of N alerts".
const distinctAlertIds = computed(() => {
	const s = new Set<number>()
	for (const g of incident.value?.groups || []) {
		for (const id of g.copilot_alert_ids || []) s.add(id)
	}
	return [...s]
})
const singleAlert = computed(() => distinctAlertIds.value.length <= 1)

// The incident's host/user/IP entities, each a one-click jump to Event Search scoped to it (the
// backend ships a ready query that matches the value across every source's field names).
const { routeEventSearch } = useNavigation()
const PIVOT_LIMIT = 8
const PIVOT_ICON: Record<string, string> = {
	host: "carbon:bare-metal-server",
	user: "carbon:user",
	ip: "carbon:network-3"
}
const showAllPivots = ref(false)
const pivots = computed(() => {
	const all = incident.value?.pivots || []
	return showAllPivots.value ? all : all.slice(0, PIVOT_LIMIT)
})
const morePivots = computed(() => (incident.value?.pivots?.length || 0) > PIVOT_LIMIT)
function pivotIcon(type: string): string {
	return PIVOT_ICON[type] || "carbon:tag"
}
function pivotToEvents(p: CorrelationPivot) {
	routeEventSearch({ customer_code: props.customerCode, query: p.query }).navigate()
}

// Optionally drop the event-id-only telemetry nodes so only the named detections remain.
const hideTelemetry = ref(false)
const hasTelemetry = computed(() => (incident.value?.groups || []).some(g => isGeneric(g)))

// Clicking a node card opens its inspector; clicking it again closes it.
const selected = ref<LaidNode | null>(null)
const inspectEl = ref<HTMLElement | null>(null)
function selectNode(n: LaidNode) {
	selected.value = selected.value?.group.id === n.group.id ? null : n
	if (selected.value) nextTick(() => inspectEl.value?.scrollIntoView({ behavior: "smooth", block: "nearest" }))
}

// Follow-up enrichment hunts the engine ran around this incident, the ones with hits first.
const followups = computed(() => {
	const r = incident.value?.followup?.results || []
	return [...r].sort((a, b) => b.hits - a.hits || a.priority - b.priority)
})
const showAllHunts = ref(false)
const visibleHunts = computed(() => (showAllHunts.value ? followups.value : followups.value.slice(0, 6)))
// Auto-expand the first hunt that actually found something.
const firstHitName = computed(() => followups.value.find(h => h.hits > 0)?.rule_id || null)

// A matched log — a follow-up hunt's hit, or the raw event that fired a detection — is shown in
// full: a one-line headline, expandable to every field. The backend now keeps the whole document,
// so this is the real log, not a projection. Expansion state is a set of string ids.
const openLogs = ref<Set<string>>(new Set())
function toggleLog(id: string) {
	const next = new Set(openLogs.value)
	if (next.has(id)) next.delete(id)
	else next.add(id)
	openLogs.value = next
}

// Fields to lead the one-line headline with: what happened, best-effort across Windows/Linux shapes.
const HEADLINE_WHAT = [
	"rule_description",
"data_win_eventdata_commandLine",
"data_win_eventdata_image",
	"data_win_eventdata_targetFilename",
"data_win_eventdata_queryName",
	"data_process_exec_process_binary",
"data_process_exec_process_arguments",
"full_log"
]
function logHeadline(doc: Record<string, unknown>): string {
	const t = (doc.timestamp ?? doc["@timestamp"] ?? "") as string
	const who = (doc.agent_name ?? doc.data_win_system_computer ?? doc.data_win_eventdata_user ?? "") as string
	const whatKey = HEADLINE_WHAT.find(k => doc[k] != null && doc[k] !== "")
	const what = whatKey ? String(doc[whatKey]) : ""
	return [t ? fmtTime(t) : "", who, what].filter(Boolean).join("  ·  ").slice(0, 160) || "log entry"
}

interface LogRow {
	k: string
	v: string
}
// Every field, non-empty, meta keys (_index / _id / _copilot_alert_id) sorted last, values stringified.
function logRows(doc: Record<string, unknown> | null | undefined): LogRow[] {
	if (!doc) return []
	return Object.entries(doc)
		.filter(([, v]) => v != null && v !== "")
		.map(([k, v]) => ({ k, v: typeof v === "object" ? JSON.stringify(v) : String(v) }))
		.sort((a, b) => (a.k.startsWith("_") ? 1 : 0) - (b.k.startsWith("_") ? 1 : 0) || a.k.localeCompare(b.k))
}

function copyLog(doc: Record<string, unknown>) {
	try {
		navigator.clipboard?.writeText(JSON.stringify(doc, null, 2))
		message.success("Log copied to clipboard")
	} catch {
		message.warning("Couldn't copy the log")
	}
}

function fmtTime(s?: string | null): string {
	if (!s) return "—"
	const d = new Date(s)
	return Number.isNaN(+d)
		? s
		: d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" })
}
function timeSpan(g: CorrelationGroup): string {
	if (!g.last_seen || g.first_seen === g.last_seen) return fmtTime(g.first_seen)
	return `${fmtTime(g.first_seen)} → ${fmtTime(g.last_seen)}`
}

const killChain = computed(() => {
	const present = new Set(incident.value?.tactics || [])
	const ordered = TACTIC_ORDER.filter(t => present.has(t))
	const extra = [...present].filter(t => !TACTIC_ORDER.includes(t))
	return [...ordered, ...extra]
})

function isStrong(type: string): boolean {
	return LINK_META[type]?.strong ?? false
}
function linkLabel(type: string): string {
	return LINK_META[type]?.label || type.replace(/_/g, " ")
}
function tacticColor(t?: string | null): string {
	return (t && TACTIC_COLOR[t]) || "var(--border-color)"
}
function tacticIcon(t?: string | null): string {
	return (t && TACTIC_ICON[t]) || "carbon:rule"
}
function shortHost(s: string): string {
	return (s || "").replace(/^host:/, "")
}
function prettyTitle(t: string): string {
	if (!t) return "Detection"
	const words = t.replace(/\s*-\s*/g, " ").replace(/\s+/g, " ").trim()
	const isAllCaps = /[A-Z]/.test(words) && words === words.toUpperCase()
	if (isAllCaps) return (words.charAt(0) + words.slice(1).toLowerCase()).replace(/\bid\b/g, "ID")
	return t
}

function isThisAlert(g: CorrelationGroup): boolean {
	return (g.copilot_alert_ids || []).includes(props.alertId)
}

// A detection that grouped only by raw event id (no named rule) — telemetry, not a headline
// detection — is drawn subdued so the named detections carry the story. Titles arrive with
// assorted separators ("EVENT - ID - 1 - + - 11"), so normalise every non-alphanumeric run to
// a single space before matching, exactly as prettyTitle does.
function isGeneric(g: CorrelationGroup): boolean {
	const t = (g.detection?.title || "").replace(/[^a-z0-9]+/gi, " ").trim().toLowerCase()
	return !t || /^event ?id\b/.test(t)
}

function durationLabel(a?: string | null, b?: string | null): string | null {
	if (!a || !b) return null
	const ms = +new Date(b) - +new Date(a)
	if (Number.isNaN(ms) || ms < 0) return null
	const s = Math.round(ms / 1000)
	if (s < 60) return `${s}s`
	const m = Math.floor(s / 60)
	if (m < 60) return `${m}m ${s % 60}s`
	const h = Math.floor(m / 60)
	return `${h}h ${m % 60}m`
}
const spanLabel = computed(() => durationLabel(incident.value?.first_seen, incident.value?.last_seen))

// Distinct link types actually present, for the legend under the tree.
const linkLegend = computed(() => {
	const seen = new Set<string>()
	for (const l of incident.value?.links || []) seen.add(l.type)
	return [...seen]
		.map(type => ({ type, label: linkLabel(type), strong: isStrong(type) }))
		.sort((a, b) => Number(b.strong) - Number(a.strong))
})

interface LaidNode {
	group: CorrelationGroup
	index: number
	depth: number
	parentIndex: number | null
	linkType: string | null
	tactic: string | null
	current: boolean
	x: number
	y: number
}

// Layout constants for the graph canvas.
const INDENT = 30 // px per depth level
const ROW_H = 56 // px per node row
const PAD_X = 10
const PAD_Y = 8
const CARD_H = 44
const RAIL_X = 16 // x of a parent's spine, relative to its own left edge

// Build the tree (each detection hangs off the earliest, most-strongly-linked earlier detection),
// then lay it out: pre-order rows, x by depth, y by order, with curved parent→child edges.
const layout = computed(() => {
	const inc = incident.value
	if (!inc) return { nodes: [] as LaidNode[], edges: [] as { d: string; strong: boolean }[], width: 0, height: 0 }

	const groups = [...(inc.groups || [])].sort((a, b) => (a.first_seen || "").localeCompare(b.first_seen || ""))

	const bestLink = new Map<string, CorrelationLink>()
	for (const l of inc.links || []) {
		const k = l.a < l.b ? `${l.a}:${l.b}` : `${l.b}:${l.a}`
		const prev = bestLink.get(k)
		if (!prev || (LINK_META[l.type]?.priority ?? 0) > (LINK_META[prev.type]?.priority ?? 0)) bestLink.set(k, l)
	}

	// Each detection hangs off the earliest, most-strongly-linked earlier one. groups is sorted by
	// time, so the array index is the time order (earlier = smaller index); no separate order map.
	const parent = new Map<number, { id: number; type: string }>()
	groups.forEach((g, myIdx) => {
		let best: { id: number; type: string; prio: number; idx: number } | null = null
		// A loop, not forEach: TypeScript doesn't see assignments made inside a callback, and would
		// read `best` as never below.
		for (const [oIdx, other] of groups.entries()) {
			if (other.id === g.id || oIdx >= myIdx) continue
			const k = g.id < other.id ? `${g.id}:${other.id}` : `${other.id}:${g.id}`
			const link = bestLink.get(k)
			if (!link) continue
			const prio = LINK_META[link.type]?.priority ?? 0
			// Prefer the strongest link; among equals attach to the EARLIEST such node, so a hub
			// detection collects its related ones as siblings (flat) rather than a deep chain.
			if (!best || prio > best.prio || (prio === best.prio && oIdx < best.idx)) {
				best = { id: other.id, type: link.type, prio, idx: oIdx }
			}
		}
		if (best) parent.set(g.id, { id: best.id, type: best.type })
	})

	const byId = new Map(groups.map(g => [g.id, g]))
	// When hiding telemetry, a kept node re-parents to its nearest kept ancestor.
	const isHidden = (id: number) => {
		if (!hideTelemetry.value) return false
		const g = byId.get(id)
		return g ? isGeneric(g) : false
	}
	const effParent = (id: number) => {
		let p = parent.get(id)
		while (p && isHidden(p.id)) p = parent.get(p.id)
		return p
	}
	const children = new Map<number, number[]>()
	const roots: number[] = []
	for (const g of groups) {
		if (isHidden(g.id)) continue
		const p = effParent(g.id)
		if (p) {
			const kids = children.get(p.id) ?? []
			kids.push(g.id)
			children.set(p.id, kids)
		} else {
			roots.push(g.id)
		}
	}

	// pre-order DFS -> flat, indexed nodes
	const nodes: LaidNode[] = []
	const idxOf = new Map<number, number>()
	let maxDepth = 0
	const walk = (id: number, depth: number) => {
		const g = byId.get(id)
		if (!g) return
		const index = nodes.length
		idxOf.set(id, index)
		maxDepth = Math.max(maxDepth, depth)
		nodes.push({
			group: g,
			index,
			depth,
			parentIndex: null,
			linkType: parent.get(id)?.type ?? null,
			tactic: g.tactics?.[0] ?? null,
			current: isThisAlert(g),
			x: PAD_X + depth * INDENT,
			y: PAD_Y + index * ROW_H
		})
		const kids = children.get(id) || []
		// A single child continues the chain straight down (same indent); a real branch indents.
		const childDepth = kids.length > 1 ? depth + 1 : depth
		for (const kid of kids) walk(kid, childDepth)
	}
	roots.forEach(rid => walk(rid, 0))
	for (const n of nodes) {
		const p = parent.get(n.group.id)
		n.parentIndex = p ? idxOf.get(p.id) ?? null : null
	}

	// curved edges: from a point on the parent's spine down into the child's left edge
	const edges = nodes
		.filter(n => n.parentIndex !== null)
		.map(n => {
			const p = nodes[n.parentIndex as number]
			const strong = isStrong(n.linkType || "")
			// Linear continuation (same indent): a short vertical stitch in the gap between cards.
			if (n.x <= p.x) {
				const x = p.x + RAIL_X
				return { d: `M ${x},${p.y + CARD_H} L ${x},${n.y}`, strong }
			}
			// Branch: a smooth elbow from the parent's spine into the indented child.
			const sx = p.x + RAIL_X
			const sy = p.y + CARD_H
			const ex = n.x
			const ey = n.y + CARD_H / 2
			const midY = (sy + ey) / 2
			return { d: `M ${sx},${sy} C ${sx},${midY} ${sx},${ey} ${ex},${ey}`, strong }
		})

	return {
		nodes,
edges,
		width: PAD_X * 2 + maxDepth * INDENT + 360,
		height: PAD_Y * 2 + nodes.length * ROW_H
	}
})

const linkSummary = computed(() => {
	const by: Record<string, number> = {}
	for (const l of incident.value?.links || []) by[l.type] = (by[l.type] || 0) + 1
	return Object.entries(by)
		.map(([type, count]) => ({ type, count, label: linkLabel(type), strong: isStrong(type) }))
		.sort((a, b) => Number(b.strong) - Number(a.strong) || b.count - a.count)
})

// What the backend says about the scheduled engine, for the text shown when the alert is in no incident.
const engineEnabled = ref<boolean | undefined>(undefined)
const windowDays = ref<number | undefined>(undefined)
const intervalMinutes = ref<number | undefined>(undefined)
const loadFailed = ref(false)

const notCorrelatedText = computed(() => {
	if (loadFailed.value) return "The correlation couldn't be loaded."
	if (engineEnabled.value === false) {
		return "The correlation engine is off on this CoPilot, so no alert is correlated. An admin turns it on with CORRELATION_ENGINE_ENABLED."
	}
	if (engineEnabled.value === true) {
		const days = windowDays.value
			? `the last ${windowDays.value} ${windowDays.value === 1 ? "day" : "days"}`
			: "the last days"
		const every =
			!intervalMinutes.value || intervalMinutes.value === 60
				? "every hour"
				: `every ${intervalMinutes.value} minutes`
		return `Not part of a correlated incident. The engine correlates the alerts raised from Graylog events in ${days}, ${every}, so a newer one shows here after its next run.`
	}
	return "Not part of a correlated incident."
})

onBeforeMount(async () => {
	loading.value = true
	try {
		const res = await Api.correlation.incidentForAlert(props.customerCode, props.alertId)
		engineEnabled.value = res.data?.engine_enabled
		windowDays.value = res.data?.window_days
		intervalMinutes.value = res.data?.interval_minutes
		if (res.data?.found) {
			incident.value = res.data.incident
		}
	} catch {
		incident.value = null
		loadFailed.value = true
	} finally {
		loading.value = false
	}
})
</script>

<style scoped lang="scss">
.corr {
	border: 1px solid var(--border-color);
	border-left: 3px solid var(--border-color);
	border-radius: var(--border-radius);
	background: var(--bg-secondary-color);
	overflow: hidden;

	&.band-critical { border-left-color: var(--error-color); }
	&.band-high { border-left-color: var(--warning-color); }
	&.band-medium { border-left-color: var(--info-color); }
	&.band-low { border-left-color: var(--success-color); }
}

.corr-head {
	padding: 12px 14px 11px;
	border-bottom: 1px solid var(--border-color);

	.corr-head-row { display: flex; align-items: center; gap: 8px; }
	.corr-head-icon { color: var(--primary-color); }
	.corr-title { font-size: 13px; font-weight: 600; }
	.grow { flex: 1; }
	.corr-badge {
		font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em;
		padding: 2px 7px; border-radius: 999px; color: #fff;
		&.b-critical { background: var(--error-color); }
		&.b-high { background: var(--warning-color); }
		&.b-medium { background: var(--info-color); }
		&.b-low { background: var(--success-color); }
	}
	.corr-score { font-size: 19px; font-weight: 700; line-height: 1; }
	.corr-score-cap { font-size: 11px; color: var(--text-color-secondary); }
	.corr-hits {
		display: inline-flex; align-items: center; gap: 4px; font-size: 11px; font-weight: 600;
		color: var(--success-color); background: color-mix(in srgb, var(--success-color) 12%, transparent);
		border: 1px solid color-mix(in srgb, var(--success-color) 35%, transparent);
		padding: 2px 8px; border-radius: 999px;
	}
	.corr-summary {
		margin: 7px 0 0; font-size: 12.5px; color: var(--text-color-secondary);
		b { color: var(--text-color-base); font-weight: 600; }
	}
	.corr-kc {
		display: flex; flex-wrap: wrap; align-items: center; gap: 4px; margin-top: 10px;
		.kc-stage {
			display: inline-flex; align-items: center; gap: 4px; font-size: 10.5px; font-weight: 600;
			padding: 2px 9px 2px 7px; border-radius: 999px; white-space: nowrap;
			color: var(--kc); background: color-mix(in srgb, var(--kc) 12%, transparent);
			border: 1px solid color-mix(in srgb, var(--kc) 35%, transparent);
		}
		.kc-arrow { color: var(--text-color-tertiary, var(--text-color-secondary)); opacity: 0.5; font-size: 14px; }
		.corr-toggle {
			display: inline-flex; align-items: center; gap: 4px; margin-left: 4px;
			font-size: 10.5px; font-weight: 500; color: var(--text-color-secondary);
			background: var(--bg-color); border: 1px solid var(--border-color);
			padding: 2px 9px; border-radius: 999px; cursor: pointer; transition: all 0.15s;
			&:hover { color: var(--primary-color); border-color: var(--primary-color); }
		}
	}
}

/* ---- entity pivots (jump to Event Search) ---- */
.corr-pivots {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	margin-top: 11px;
	padding-top: 11px;
	border-top: 1px solid var(--border-color);

	.corr-pivots-label {
		display: inline-flex; align-items: center; gap: 4px;
		font-size: 10px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em;
		color: var(--text-color-tertiary, var(--text-color-secondary)); margin-right: 2px;
	}
	.corr-pivot {
		display: inline-flex; align-items: center; gap: 5px;
		font-size: 11px; font-family: var(--font-family-mono, monospace);
		color: var(--text-color-base); background: var(--bg-color);
		border: 1px solid var(--border-color); padding: 2px 8px; border-radius: 999px;
		cursor: pointer; transition: all 0.15s;
		.corr-pivot-ico { color: var(--text-color-secondary); }
		.corr-pivot-go { color: var(--text-color-tertiary, var(--text-color-secondary)); opacity: 0.6; }
		&:hover {
			border-color: var(--primary-color); color: var(--primary-color);
			.corr-pivot-ico, .corr-pivot-go { color: var(--primary-color); opacity: 1; }
		}
	}
	.corr-pivot-more {
		font-size: 10.5px; font-weight: 600; color: var(--primary-color);
		background: transparent; border: none; cursor: pointer; padding: 2px 4px;
	}
}

/* ---- graph ---- */
.corr-graphwrap { padding: 8px 10px 10px; overflow-x: auto; }
.corr-graph { position: relative; }

.corr-edges { position: absolute; inset: 0; pointer-events: none; overflow: visible; }
.corr-edge {
	fill: none;
	stroke: var(--border-color);
	stroke-width: 1.5;
	&.strong { stroke: color-mix(in srgb, var(--success-color) 55%, var(--border-color)); stroke-width: 2; }
}

.cnode {
	position: absolute;
	display: flex;
	align-items: center;
	gap: 9px;
	height: 44px;
	padding: 0 12px 0 0;
	min-width: 230px;
	max-width: 440px;
	border-radius: 9px;
	background: var(--bg-color);
	border: 1px solid var(--border-color);
	box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
	transition: box-shadow 0.15s, transform 0.15s, border-color 0.15s;
	overflow: hidden;

	&:hover { box-shadow: 0 3px 10px rgba(0, 0, 0, 0.14); transform: translateY(-1px); z-index: 3; }
	&.current {
		border-color: var(--primary-color);
		box-shadow: 0 0 0 1px var(--primary-color), 0 3px 10px rgba(0, 0, 0, 0.12);
	}
	&.root .cnode-rail { width: 5px; }

	.cnode-rail { width: 4px; align-self: stretch; background: var(--tac); flex-shrink: 0; }
	.cnode-ico {
		display: flex; align-items: center; justify-content: center; width: 26px; height: 26px; flex-shrink: 0;
		border-radius: 7px; margin-left: 7px;
		color: var(--tac); background: color-mix(in srgb, var(--tac) 14%, transparent);
	}
	.cnode-main { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
	.cnode-titlerow { display: flex; align-items: center; gap: 6px; min-width: 0; }
	.cnode-title {
		font-size: 12.5px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
	}
	.cnode-here {
		font-size: 9px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.03em; color: #fff;
		background: var(--primary-color); padding: 1px 6px; border-radius: 999px; flex-shrink: 0;
	}
	.cnode-meta { display: flex; align-items: center; gap: 7px; min-width: 0; }
	.cnode-tac { font-size: 10.5px; font-weight: 500; color: var(--tac); white-space: nowrap; }
	.cnode-link {
		display: inline-flex; align-items: center; gap: 3px; font-size: 10px; color: var(--text-color-secondary);
		white-space: nowrap;
		&.strong { color: var(--success-color); }
	}
	.cnode-host {
		display: inline-flex; align-items: center; gap: 3px; font-size: 10.5px;
		color: var(--text-color-tertiary, var(--text-color-secondary)); white-space: nowrap;
		font-family: var(--font-family-mono, monospace);
	}
	.cnode-count {
		font-size: 10px; font-weight: 600; color: var(--text-color-secondary);
		background: var(--bg-secondary-color); border: 1px solid var(--border-color);
		padding: 0 5px; border-radius: 999px;
	}
}

.cnode { cursor: pointer; }
.cnode.selected {
	border-color: var(--tac);
	box-shadow: 0 0 0 1px var(--tac), 0 4px 14px rgba(0, 0, 0, 0.18);
	z-index: 4;
}
/* telemetry (event-id-only) nodes are drawn quiet so the named detections carry the story */
.cnode.generic {
	min-width: 170px;
	opacity: 0.6;
	.cnode-title { font-weight: 500; }
	.cnode-ico { background: transparent; }
	&:hover { opacity: 1; }
}

/* ---- link legend ---- */
.corr-legend {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 12px;
	padding: 0 14px 10px;

	.corr-legend-label {
		font-size: 10px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em;
		color: var(--text-color-tertiary, var(--text-color-secondary));
	}
	.corr-legend-item {
		display: inline-flex; align-items: center; gap: 6px; font-size: 11px; color: var(--text-color-secondary);
	}
	.corr-legend-line {
		display: inline-block; width: 16px; height: 2px; border-radius: 2px; background: var(--border-color);
		&.strong { background: color-mix(in srgb, var(--success-color) 55%, var(--border-color)); }
	}
}

/* ---- node inspector ---- */
.corr-inspect {
	margin: 10px 12px 2px;
	border: 1px solid var(--border-color);
	border-left: 3px solid var(--tac);
	box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
	border-radius: 9px;
	background: var(--bg-color);
	overflow: hidden;

	.ins-head {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 9px 11px;
		border-bottom: 1px solid var(--border-color);
		.ins-ico {
			display: flex; align-items: center; justify-content: center; width: 24px; height: 24px;
			border-radius: 6px; color: var(--tac); background: color-mix(in srgb, var(--tac) 14%, transparent);
		}
		.ins-title { font-size: 13px; font-weight: 600; }
		.grow { flex: 1; }
		.ins-x {
			display: flex; align-items: center; justify-content: center; width: 24px; height: 24px;
			border-radius: 6px; border: none; background: transparent; color: var(--text-color-secondary); cursor: pointer;
			&:hover { background: var(--bg-secondary-color); color: var(--text-color-base); }
		}
	}
	.ins-grid {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
		gap: 8px 16px;
		padding: 11px;
	}
}
.ins-enter-active, .ins-leave-active { transition: opacity 0.18s, transform 0.18s; }
.ins-enter-from, .ins-leave-to { opacity: 0; transform: translateY(-4px); }

/* ---- full-log view (hunt matches + the raw event behind a detection) ---- */
.ins-log { padding: 0 11px 11px; }
.corr-log {
	border: 1px solid var(--border-color);
	border-radius: 7px;
	background: var(--bg-secondary-color);
	overflow: hidden;
}
.corr-log-head {
	display: flex; align-items: center; gap: 7px; width: 100%; padding: 7px 9px;
	border: none; background: transparent; cursor: pointer; text-align: left;
	color: var(--text-color-base);
	&:hover { background: color-mix(in srgb, var(--primary-color) 6%, transparent); }
	.corr-log-chev { color: var(--text-color-secondary); flex-shrink: 0; }
	.corr-log-title {
		flex: 1; min-width: 0; font-size: 11.5px; line-height: 1.4;
		white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
		font-family: var(--font-family-mono, monospace);
	}
	.corr-log-count {
		flex-shrink: 0; font-size: 10px; font-weight: 600; color: var(--text-color-tertiary, var(--text-color-secondary));
		background: var(--bg-color); border: 1px solid var(--border-color); padding: 0 6px; border-radius: 999px;
	}
}
.corr-log-body {
	border-top: 1px solid var(--border-color);
	padding: 8px 9px; max-height: 340px; overflow: auto;
	background: var(--bg-color);
}
.corr-log-copy {
	display: inline-flex; align-items: center; gap: 4px; margin-bottom: 7px;
	font-size: 10.5px; font-weight: 500; color: var(--text-color-secondary);
	background: var(--bg-secondary-color); border: 1px solid var(--border-color);
	padding: 2px 8px; border-radius: 6px; cursor: pointer;
	&:hover { color: var(--primary-color); border-color: var(--primary-color); }
}
.corr-log-row {
	display: grid; grid-template-columns: minmax(130px, 220px) 1fr; gap: 10px;
	padding: 2px 0; font-size: 11px; line-height: 1.5; border-bottom: 1px solid color-mix(in srgb, var(--border-color) 40%, transparent);
	&:last-child { border-bottom: none; }
	.corr-log-k {
		color: var(--text-color-secondary); font-family: var(--font-family-mono, monospace);
		word-break: break-all;
	}
	.corr-log-v {
		color: var(--text-color-base); font-family: var(--font-family-mono, monospace);
		word-break: break-word; white-space: pre-wrap;
	}
}

/* ---- follow-up hunts ---- */
.corr-hunts {
	margin: 0 12px 10px;
	border: 1px solid var(--border-color);
	border-radius: 9px;
	background: var(--bg-color);
	overflow: hidden;

	.hunts-head {
		display: flex; align-items: center; gap: 7px; padding: 8px 11px;
		border-bottom: 1px solid var(--border-color); font-size: 12.5px; font-weight: 600;
		.hunts-sub { font-size: 11px; font-weight: 500; color: var(--text-color-secondary); margin-left: auto; }
	}
	:deep(.n-collapse) { padding: 0 12px; }
	:deep(.n-collapse-item__header) { padding-top: 10px !important; padding-bottom: 10px !important; font-size: 12.5px; }
	.hunt-query {
		font-family: var(--font-family-mono, monospace);
		font-size: 11px;
		line-height: 1.5;
		white-space: pre-wrap;
		word-break: break-word;
	}
	.hunts-samples-label {
		font-size: 10.5px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em;
		color: var(--text-color-tertiary, var(--text-color-secondary));
	}
	.hunts-more {
		width: 100%; padding: 6px; border: none; border-top: 1px solid var(--border-color);
		background: transparent; color: var(--primary-color); font-size: 11.5px; font-weight: 600; cursor: pointer;
		&:hover { background: var(--bg-secondary-color); }
	}
}

/* ---- footer ---- */
.corr-foot {
	display: flex; flex-direction: column; gap: 7px; padding: 9px 14px 12px;
	border-top: 1px solid var(--border-color);
}
.corr-foot-block { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.corr-foot-label {
	font-size: 10.5px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em;
	color: var(--text-color-tertiary, var(--text-color-secondary)); margin-right: 2px;
}
</style>
