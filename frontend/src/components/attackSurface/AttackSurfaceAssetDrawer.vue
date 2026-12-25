<template>
	<n-drawer
		:show="assetId !== null"
		:width="WIDTH"
		placement="right"
		:auto-focus="false"
		@update:show="(open: boolean) => !open && emit('close')"
	>
		<n-drawer-content closable :native-scrollbar="false" :body-content-style="{ padding: '16px 20px' }">
			<template #header>
				<div class="flex min-w-0 flex-col gap-1" data-testid="attack-surface-asset-drawer">
					<span class="text-default font-mono text-base break-all">
						<AttackSurfaceText :text="asset?.value ?? ''" />
					</span>
					<span v-if="asset" class="flex flex-wrap items-center gap-1.5">
						<n-tag size="tiny" round :bordered="false">
							<template #icon><Icon :name="KIND_ICONS[asset.kind]" :size="12" /></template>
							{{ KIND_LABELS[asset.kind] }}
						</n-tag>
						<n-tag :type="SCOPE_TAGS[asset.scope]" size="tiny" round :bordered="false">{{ SCOPE_LABELS[asset.scope] }}</n-tag>
						<n-tag v-if="asset.gone_at" size="tiny" round :bordered="false">gone</n-tag>
						<n-tag v-if="asset.excluded" type="warning" size="tiny" round :bordered="false">excluded: nothing is sent to it</n-tag>
					</span>
				</div>
			</template>

			<n-alert v-if="error" type="error" :bordered="false">{{ error }}</n-alert>
			<n-spin v-else :show="loading && !asset" class="min-h-40">
				<div v-if="asset" class="flex flex-col gap-5">
					<!-- What people decided about it. -->
					<section class="flex flex-col gap-3" data-testid="attack-surface-asset-decisions">
						<div class="flex flex-wrap items-center gap-2">
							<n-button
								v-if="asset.scope === 'in_scope'"
								size="small"
								secondary
								:loading="rechecking"
								:disabled="asset.excluded || recheckUnderWay"
								data-testid="attack-surface-asset-recheck"
								@click="recheck()"
							>
								<template #icon><Icon :name="RecheckIcon" /></template>
								{{ recheckUnderWay ? "Re-check under way" : "Check again now" }}
							</n-button>
							<n-popconfirm
								v-if="isAdmin && asset.scope !== 'dismissed'"
								positive-text="Dismiss"
								:positive-button-props="{ disabled: !dismissReason.trim(), type: 'error' }"
								@positive-click="dismiss()"
							>
								<template #trigger>
									<n-button
										size="small"
										secondary
										type="error"
										:loading="dismissing"
										:disabled="deciding"
										data-testid="attack-surface-asset-dismiss"
									>
										Dismiss…
									</n-button>
								</template>
								<div class="flex w-72 flex-col gap-2">
									<span>
										Never look at this again, whatever the seeds say. Its open exposures are resolved. Say why:
									</span>
									<n-input
										v-model:value="dismissReason"
										type="textarea"
										:autosize="{ minRows: 2, maxRows: 4 }"
										:maxlength="500"
										placeholder="Not the customer's: a supplier's mail server"
										data-testid="attack-surface-asset-dismiss-reason"
									/>
								</div>
							</n-popconfirm>
							<n-popconfirm v-if="isAdmin && asset.scope === 'dismissed'" positive-text="Restore" @positive-click="restore()">
								<template #trigger>
									<n-button
										size="small"
										secondary
										:loading="dismissing"
										:disabled="deciding"
										data-testid="attack-surface-asset-restore"
									>
										Restore
									</n-button>
								</template>
								The seeds decide again whether it is in scope, and the next scan looks at it.
							</n-popconfirm>
							<span v-if="lastRecheck" class="text-tertiary flex items-center gap-1.5 text-xs">
								Last re-check
								<n-tag :type="SCAN_STATUS_TAGS[lastRecheck.status]" size="tiny" round :bordered="false">
									{{ SCAN_STATUS_LABELS[lastRecheck.status] }}
								</n-tag>
								<button type="button" class="text-primary hover:underline" @click="emit('open-scan', lastRecheck.id)">
									{{ dayjs(lastRecheck.ended_at ?? lastRecheck.queued_at).fromNow() }}
								</button>
							</span>
						</div>

						<div class="border-default grid gap-3 rounded-lg border p-3 sm:grid-cols-[12rem_minmax(0,1fr)]">
							<div class="flex flex-col gap-1">
								<span :class="SECTION_LABEL">Criticality</span>
								<n-select
									:value="normalizeCriticality(asset.criticality) ?? NOT_SET"
									:options="CRITICALITY_FILTER_OPTIONS"
									size="small"
									:loading="savingCriticality"
									:disabled="deciding"
									data-testid="attack-surface-asset-criticality"
									@update:value="setCriticality"
								/>
								<span v-if="asset.criticality_by_username" class="text-tertiary text-xs">
									by
									<AttackSurfaceText :text="asset.criticality_by_username" />
									{{ asset.criticality_at ? dayjs(asset.criticality_at).fromNow() : "" }}
								</span>
							</div>
							<div class="flex min-w-0 flex-col gap-1">
								<span :class="SECTION_LABEL">Triage</span>
								<div class="grid gap-2 sm:grid-cols-2">
									<n-select
										v-model:value="triage.status"
										:options="TRIAGE_OPTIONS"
										size="small"
										aria-label="Triage status"
										data-testid="attack-surface-asset-triage-status"
									/>
									<n-select
										v-model:value="triage.assignee"
										:options="assigneeOptions"
										size="small"
										filterable
										clearable
										placeholder="Nobody assigned"
										aria-label="Assigned to"
										:loading="loadingUsers"
										@focus="loadUsers()"
									/>
								</div>
								<n-input
									v-model:value="triage.note"
									size="small"
									:maxlength="500"
									placeholder="A note, such as the ticket that tracks it"
									aria-label="Note"
								/>
								<div class="flex flex-wrap items-center gap-2">
									<n-button
										size="small"
										type="primary"
										:disabled="!triageChanged || deciding"
										:loading="savingTriage"
										data-testid="attack-surface-asset-triage-save"
										@click="saveTriage()"
									>
										Save triage
									</n-button>
									<span v-if="asset.triage_by_username" class="text-tertiary text-xs">
										Last set by
										<AttackSurfaceText :text="asset.triage_by_username" />
										{{ asset.triage_at ? dayjs(asset.triage_at).fromNow() : "" }}
									</span>
								</div>
							</div>
						</div>
						<n-alert v-if="asset.scope === 'dismissed' && asset.dismissed_reason" type="default" :bordered="false" class="text-xs">
							Dismissed
							<template v-if="asset.dismissed_by_username">
								by
								<AttackSurfaceText :text="asset.dismissed_by_username" />
							</template>
							{{ asset.dismissed_at ? dateText(asset.dismissed_at, dFormats.datetime) : "" }}:
							<AttackSurfaceText :text="asset.dismissed_reason" />
						</n-alert>
					</section>

					<AttackSurfaceFacts :facts />

					<!-- How it was found, from the seed. -->
					<section class="flex flex-col gap-2" data-testid="attack-surface-asset-discovery">
						<span :class="SECTION_LABEL">How it was found</span>
						<ol class="m-0 flex list-none flex-col gap-1.5 p-0 text-sm">
							<li v-if="seed" class="flex flex-wrap items-baseline gap-2">
								<n-tag size="tiny" round :bordered="false">seed</n-tag>
								<span class="text-secondary text-xs">{{ SEED_KIND_LABELS[seed.kind as SeedKind] ?? seed.kind }}</span>
								<span class="text-default font-mono text-xs break-all"><AttackSurfaceText :text="seed.value" /></span>
							</li>
							<li v-for="(step, index) of steps" :key="index" class="flex flex-wrap items-baseline gap-2">
								<Icon :name="StepIcon" :size="12" class="text-tertiary" />
								<span class="text-secondary text-xs">{{ stepLabel(step) }}</span>
								<a
									v-if="step.source && SOURCES[step.source]"
									:href="SOURCES[step.source].url"
									target="_blank"
									rel="noopener noreferrer"
									class="text-secondary text-xs underline"
								>
									{{ SOURCES[step.source].label }}
								</a>
								<span v-else-if="step.source" class="text-tertiary font-mono text-xs">
									{{ step.source }}
								</span>
								<span v-if="step.clue" class="text-default text-xs break-all">
									<AttackSurfaceText :text="step.clue" />
								</span>
							</li>
							<li v-if="!seed && !steps.length" class="text-tertiary text-xs">Not recorded</li>
						</ol>
					</section>

					<section v-if="asset.related.length" class="flex flex-col gap-2">
						<span :class="SECTION_LABEL">{{ asset.kind === "ip" ? "Names that lead here" : "Addresses it resolves to" }}</span>
						<div class="flex flex-wrap gap-1.5">
							<n-button
								v-for="other of asset.related"
								:key="other.id"
								size="tiny"
								secondary
								:data-testid="`attack-surface-related-${other.id}`"
								@click="emit('open-asset', other.id)"
							>
								<span class="font-mono"><AttackSurfaceText :text="other.value" /></span>
								<span v-if="other.scope !== 'in_scope'" class="text-tertiary ml-1">({{ SCOPE_LABELS[other.scope].toLowerCase() }})</span>
							</n-button>
						</div>
					</section>

					<!-- Its ports, open ones first. -->
					<section class="flex flex-col gap-2" data-testid="attack-surface-asset-services">
						<div class="flex min-h-6 flex-wrap items-center gap-2">
							<span :class="SECTION_LABEL">Ports</span>
							<AttackSurfaceAgentChooser v-if="hasAgents" :asset :saving="deciding" :say="sayAgents" />
						</div>
						<span v-if="!asset.services.length" class="text-tertiary text-xs">None found open</span>
						<div v-else class="border-default divide-border flex flex-col divide-y overflow-hidden rounded-lg border">
							<button
								v-for="service of asset.services"
								:key="service.id"
								type="button"
								class="hover:bg-secondary/50 flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-left text-sm sm:grid sm:grid-cols-[5.5rem_minmax(0,1fr)_auto]"
								:class="service.state === 'gone' ? 'opacity-60' : ''"
								:data-testid="`attack-surface-asset-service-${service.id}`"
								@click="emit('open-service', service.id)"
							>
								<span class="w-22 font-mono tabular-nums">{{ portText(service) }}</span>
								<span class="min-w-0 flex-1 break-words">
									<AttackSurfaceText v-if="serviceText(service)" :text="serviceText(service)" />
									<span v-else class="text-tertiary text-xs">Not recognised</span>
									<n-tag v-if="isGuess(service)" size="tiny" round :bordered="false" class="ml-1.5">guess</n-tag>
									<span v-if="service.vulnerable" class="mt-0.5 flex flex-wrap items-center gap-1.5">
										<span class="text-tertiary text-xs">Vulnerabilities</span>
										<AttackSurfaceVulnerable :service />
									</span>
								</span>
								<span v-if="service.state === 'gone'" class="text-tertiary text-xs">closed</span>
								<!-- On a phone, on a line of their own. -->
								<span
									v-else-if="service.agents.length"
									class="text-secondary flex min-w-0 basis-full items-center gap-1.5 text-xs sm:max-w-60 sm:justify-end"
								>
									<span class="text-tertiary shrink-0 sm:hidden">Agent</span>
									<AttackSurfaceAgentNames :matches="service.agents" />
								</span>
							</button>
						</div>
						<template v-if="asset.agent_decisions.length">
							<span class="text-secondary text-xs">Agents set by hand</span>
							<AttackSurfaceAgentDecisions
								:decisions="asset.agent_decisions"
								:all="asset.agent_decisions"
								:saving="deciding"
								:say="sayAgents"
							/>
						</template>
					</section>

					<section class="flex flex-col gap-2" data-testid="attack-surface-asset-findings">
						<span :class="SECTION_LABEL">Exposures</span>
						<span v-if="!asset.findings.length" class="text-tertiary text-xs">None</span>
						<article
							v-for="finding of asset.findings"
							:key="finding.id"
							class="border-default flex flex-col gap-1.5 rounded-lg border px-3 py-2"
							:class="finding.status === 'resolved' ? 'opacity-70' : ''"
						>
							<div class="flex flex-wrap items-center gap-2">
								<n-tag :type="SEVERITY_TAGS[finding.severity]" size="tiny" round :bordered="false">
									{{ SEVERITY_LABELS[finding.severity] }}
								</n-tag>
								<span class="text-default text-sm font-medium">{{ finding.title }}</span>
								<span v-if="finding.port !== null" class="text-secondary font-mono text-xs">{{ portText(finding) }}</span>
								<span class="text-tertiary ml-auto text-xs">
									{{ finding.status === "resolved" ? "resolved" : "opened" }}
									{{ dayjs(finding.resolved_at ?? finding.opened_at).fromNow() }}
								</span>
							</div>
							<p class="text-secondary m-0 text-xs">{{ finding.remediation }}</p>
							<AttackSurfaceEvidence v-if="finding.evidence" :evidence="finding.evidence" />
						</article>
					</section>

					<section class="flex flex-col gap-2" data-testid="attack-surface-asset-history">
						<span :class="SECTION_LABEL">History</span>
						<span v-if="!events.length && !loadingEvents" class="text-tertiary text-xs">Nothing recorded</span>
						<ol v-else class="border-default divide-border m-0 flex list-none flex-col divide-y overflow-hidden rounded-lg border p-0">
							<AttackSurfaceEventRow v-for="event of events" :key="event.id" :event />
						</ol>
						<n-button v-if="moreEvents" size="tiny" secondary class="self-start" :loading="loadingEvents" @click="loadEvents(true)">
							Show older
						</n-button>
					</section>
				</div>
			</n-spin>
		</n-drawer-content>
	</n-drawer>
</template>

<script setup lang="ts">
import type { AgentScope } from "./agents"
import type { Segment } from "./attackSurface"
import type { Fact } from "./serviceFacts"
import type { AgentSaid, AttackSurfaceAssetDetail, AttackSurfaceEvent, SeedKind, TriageStatus } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { NAlert, NButton, NDrawer, NDrawerContent, NInput, NPopconfirm, NSelect, NSpin, NTag, useMessage } from "naive-ui"
import { computed, reactive, ref, watch } from "vue"
import Api from "@/api"
import { CRITICALITY_FILTER_OPTIONS, normalizeCriticality, NOT_SET } from "@/components/agents/assetContext/criticality"
import Icon from "@/components/common/Icon.vue"
import { SECTION_LABEL } from "@/components/common/section-label"
import { useAuthStore } from "@/stores/auth"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import dayjs from "@/utils/dayjs"
import { agentsUpdate } from "./agents"
import {
	checkResultText,
	discoverySteps,
	edgeSegments,
	isActiveScan,
	isGuess,
	KIND_ICONS,
	KIND_LABELS,
	portText,
	SCAN_STATUS_LABELS,
	SCAN_STATUS_TAGS,
	SCOPE_LABELS,
	SCOPE_TAGS,
	scopeReasonText,
	SEED_KIND_LABELS,
	serviceText,
	SEVERITY_LABELS,
	SEVERITY_TAGS,
	SOURCES,
	stepLabel,
	TRIAGE_LABELS,
	TRIAGE_STATUSES
} from "./attackSurface"
import AttackSurfaceAgentChooser from "./AttackSurfaceAgentChooser.vue"
import AttackSurfaceAgentDecisions from "./AttackSurfaceAgentDecisions.vue"
import AttackSurfaceAgentNames from "./AttackSurfaceAgentNames.vue"
import AttackSurfaceEventRow from "./AttackSurfaceEventRow.vue"
import AttackSurfaceEvidence from "./AttackSurfaceEvidence.vue"
import AttackSurfaceFacts from "./AttackSurfaceFacts.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import AttackSurfaceVulnerable from "./AttackSurfaceVulnerable.vue"
import { dateText } from "./format"

const { customerCode, assetId } = defineProps<{ customerCode: string; assetId: number | null }>()
const emit = defineEmits<{
	(e: "close"): void
	(e: "open-asset", assetId: number): void
	(e: "open-service", serviceId: number): void
	(e: "open-scan", scanId: number): void
	(e: "changed"): void
}>()

const WIDTH = "min(760px, 100vw)"
const RecheckIcon = "carbon:renew"
const StepIcon = "carbon:arrow-right"
const EVENTS_PAGE = 25
const TRIAGE_OPTIONS = TRIAGE_STATUSES.map(status => ({ label: TRIAGE_LABELS[status], value: status }))

const message = useMessage()
const dFormats = useSettingsStore().dateFormat
const isAdmin = computed(() => useAuthStore().isAdmin)

const loading = ref(false)
const error = ref<string | null>(null)
const asset = ref<AttackSurfaceAssetDetail | null>(null)
const events = ref<AttackSurfaceEvent[]>([])
const moreEvents = ref(false)
const loadingEvents = ref(false)
const users = ref<string[] | null>(null)
const loadingUsers = ref(false)
const rechecking = ref(false)
const dismissing = ref(false)
const dismissReason = ref("")
const savingCriticality = ref(false)
const savingTriage = ref(false)
const savingAgents = ref(false)
/** One decision at a time: each names the version it goes by, and the first of two would make the other stale. */
const deciding = computed(
	() => savingCriticality.value || savingTriage.value || savingAgents.value || dismissing.value
)
const triage = reactive<{ status: TriageStatus; assignee: string | null; note: string }>({
	status: "untriaged",
	assignee: null,
	note: ""
})

const seed = computed(() => {
	const said = asset.value?.discovery?.seed
	return said && typeof said.value === "string" ? { kind: String(said.kind ?? ""), value: said.value } : null
})
const steps = computed(() => discoverySteps(asset.value?.discovery))
/** Only the open ports of what is the customer's have agents. */
const hasAgents = computed(
	() => asset.value?.scope === "in_scope" && asset.value.services.some(service => service.state === "open")
)
const lastRecheck = computed(() => asset.value?.last_recheck ?? null)
const recheckUnderWay = computed(() => isActiveScan(lastRecheck.value?.status))
const triageChanged = computed(() => {
	const current = asset.value
	if (!current) return false
	return (
		triage.status !== current.triage_status ||
		(triage.assignee || null) !== (current.triage_assignee || null) ||
		(triage.note.trim() || null) !== (current.triage_note || null)
	)
})
const assigneeOptions = computed(() => {
	const names = new Set(users.value ?? [])
	if (asset.value?.triage_assignee) names.add(asset.value.triage_assignee)
	return [...names].sort().map(name => ({ label: name, value: name }))
})

function when(value: string | null | undefined): Segment[] {
	return value ? [{ text: `${dateText(value, dFormats.datetime)} (${dayjs(value).fromNow()})` }] : [{ text: "—" }]
}

const facts = computed(() => {
	const current = asset.value
	if (!current) return []
	const list: Fact[] = [
		{
			key: "why",
			label: current.scope === "in_scope" ? "Why it is in scope" : "Why it isn't in scope",
			segments: [{ text: `${scopeReasonText(current.scope_reason)}, ${current.confidence}% sure it is the customer's` }]
		},
		{ key: "first", label: "First seen", segments: when(current.first_seen_at) },
		{ key: "last", label: current.gone_at ? "Gone since" : "Last seen", segments: when(current.gone_at ?? current.last_seen_at) },
		{
			key: "checked",
			label: "Last looked at",
			segments: current.last_checked_at
				? [{ text: `${checkResultText(current.last_check_result)}, ${dayjs(current.last_checked_at).fromNow()}` }]
				: [{ text: "Not yet" }]
		}
	]
	if (current.edge) list.push({ key: "edge", label: "Hosting", segments: edgeSegments(current.edge, current.edge_provider) })
	if (current.all_ports_checked_at) {
		list.push({ key: "all", label: "Every port checked", segments: when(current.all_ports_checked_at) })
	}
	return list
})

function fail(err: unknown, fallback: string): void {
	message.error(getApiErrorMessage(err as ApiError) || fallback)
}

/** Show the asset as it is now. The triage form takes over only what changed there, so what someone is typing stays. */
function take(found: AttackSurfaceAssetDetail) {
	const before = asset.value?.id === found.id ? asset.value : null
	asset.value = found
	if (found.triage_status !== before?.triage_status) triage.status = found.triage_status
	if (found.triage_assignee !== before?.triage_assignee) triage.assignee = found.triage_assignee
	if (found.triage_note !== before?.triage_note) triage.note = found.triage_note ?? ""
}

async function load() {
	if (assetId === null) return
	const wanted = assetId
	loading.value = true
	error.value = null
	try {
		const res = await Api.attackSurface.getAsset(customerCode, wanted)
		if (wanted === assetId) take(res.data.asset)
	} catch (err) {
		if (wanted === assetId) error.value = getApiErrorMessage(err as ApiError) || "The asset couldn't be read."
	} finally {
		loading.value = false
	}
}

async function loadEvents(append = false) {
	if (assetId === null) return
	const wanted = assetId
	loadingEvents.value = true
	try {
		const before = append ? events.value.at(-1)?.id : undefined
		const res = await Api.attackSurface.getEvents({
			customer_codes: [customerCode],
			asset_id: wanted,
			baseline: true,
			before,
			limit: EVENTS_PAGE
		})
		if (wanted !== assetId) return
		events.value = append ? [...events.value, ...res.data.events] : res.data.events
		moreEvents.value = res.data.more
	} catch {
		// The history is a nicety beside the asset: its absence says nothing went wrong with the rest.
	} finally {
		loadingEvents.value = false
	}
}

async function loadUsers() {
	if (users.value !== null || loadingUsers.value) return
	loadingUsers.value = true
	try {
		users.value = (await Api.incidentManagement.alerts.getAvailableUsers()).data.available_users
	} catch {
		users.value = []
	} finally {
		loadingUsers.value = false
	}
}

/**
 * After a decision: the asset as it is now, its history, and the lists behind. A stale version reads it again. The
 * drawer may show another asset by then, as Wazuh is asked before agents are saved.
 */
async function decided(promise: Promise<{ data: { asset: AttackSurfaceAssetDetail; message: string } }>, fallback: string) {
	const about = assetId
	try {
		const res = await promise
		message.success(res.data.message)
		emit("changed")
		if (about === assetId) {
			take(res.data.asset)
			void loadEvents()
		}
		return true
	} catch (err) {
		fail(err, fallback)
		if (about === assetId && (err as ApiError).response?.status === 409) void load()
		return false
	}
}

/** Not set is a value of its own in the picker, and null to the API. */
async function setCriticality(picked: string | null) {
	if (!asset.value) return
	const value = picked === NOT_SET ? null : picked
	savingCriticality.value = true
	await decided(
		Api.attackSurface.setCriticality(customerCode, asset.value.id, { expected_version: asset.value.version, criticality: value }),
		"The criticality couldn't be saved."
	)
	savingCriticality.value = false
}

async function saveTriage() {
	if (!asset.value) return
	savingTriage.value = true
	await decided(
		Api.attackSurface.setTriage(customerCode, asset.value.id, {
			expected_version: asset.value.version,
			status: triage.status,
			assignee: triage.assignee || null,
			note: triage.note.trim() || null
		}),
		"The triage couldn't be saved."
	)
	savingTriage.value = false
}

async function sayAgents(scope: AgentScope, agents: AgentSaid[]): Promise<boolean> {
	if (!asset.value) return false
	savingAgents.value = true
	const done = await decided(
		Api.attackSurface.setAgents(customerCode, asset.value.id, agentsUpdate(asset.value, scope, agents)),
		"The agent couldn't be saved."
	)
	savingAgents.value = false
	return done
}

async function dismiss() {
	if (!asset.value) return
	dismissing.value = true
	const reason = dismissReason.value.trim()
	const done = await decided(
		Api.attackSurface.dismissAsset(customerCode, asset.value.id, { expected_version: asset.value.version, reason }),
		"The asset couldn't be dismissed."
	)
	if (done) dismissReason.value = ""
	dismissing.value = false
}

async function restore() {
	if (!asset.value) return
	dismissing.value = true
	await decided(
		Api.attackSurface.restoreAsset(customerCode, asset.value.id, { expected_version: asset.value.version }),
		"The asset couldn't be restored."
	)
	dismissing.value = false
}

async function recheck() {
	if (!asset.value) return
	rechecking.value = true
	const about = asset.value.id
	try {
		const res = await Api.attackSurface.recheckAsset(customerCode, about)
		message.success("Queued: the asset is checked again ahead of everything else.")
		if (asset.value?.id === about) asset.value = { ...asset.value, last_recheck: res.data.scan }
		emit("changed")
	} catch (err) {
		fail(err, "The asset couldn't be checked again.")
	} finally {
		rechecking.value = false
	}
}

watch(
	() => assetId,
	id => {
		asset.value = null
		events.value = []
		moreEvents.value = false
		dismissReason.value = ""
		if (id !== null) {
			void load()
			void loadEvents()
		}
	},
	{ immediate: true }
)
</script>
