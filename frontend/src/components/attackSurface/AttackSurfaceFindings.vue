<template>
	<div class="flex flex-col gap-3 pt-2" data-testid="attack-surface-findings">
		<div class="flex flex-wrap items-center gap-2">
			<n-radio-group v-model:value="status" size="small" aria-label="Status">
				<n-radio-button value="open">Open</n-radio-button>
				<n-radio-button value="resolved">Resolved</n-radio-button>
			</n-radio-group>
			<n-select
				v-model:value="rules"
				:options="ruleOptions"
				multiple
				clearable
				size="small"
				max-tag-count="responsive"
				placeholder="Every rule"
				class="w-72!"
				aria-label="Rule"
			/>
			<n-input
				v-model:value="search"
				clearable
				size="small"
				placeholder="Search addresses and names"
				class="w-60!"
				aria-label="Search addresses and names"
			>
				<template #prefix><Icon :name="SearchIcon" :size="14" /></template>
			</n-input>
		</div>
		<!-- One button a severity, with how many there are: picking none shows them all. -->
		<div class="flex flex-wrap items-center gap-1.5" role="group" aria-label="Severity">
			<n-button
				v-for="severity of SEVERITIES"
				:key="severity"
				size="tiny"
				round
				:secondary="!severities.includes(severity)"
				:type="severities.includes(severity) ? SEVERITY_BUTTONS[severity] : 'default'"
				:aria-pressed="severities.includes(severity)"
				:data-testid="`attack-surface-severity-${severity}`"
				@click="toggleSeverity(severity)"
			>
				{{ SEVERITY_LABELS[severity] }}
				<span class="ml-1 font-mono tabular-nums opacity-80">{{ counts[severity] ?? 0 }}</span>
			</n-button>
		</div>

		<n-alert v-if="error" type="error" :bordered="false">{{ error }}</n-alert>

		<section class="border-default bg-default overflow-hidden rounded-lg border" :aria-busy="loading">
			<header class="bg-secondary border-default flex flex-wrap items-baseline justify-between gap-2 border-b px-4 py-2">
				<span :class="SECTION_LABEL">{{ status === "open" ? "Open exposures" : "Resolved exposures" }}</span>
				<span class="text-secondary text-2xs font-mono tabular-nums">{{ total.toLocaleString() }} matching</span>
			</header>
			<div v-if="loading && !findings.length" class="flex flex-col gap-2 p-3">
				<n-skeleton v-for="n of 4" :key="n" :height="48" :sharp="false" class="rounded-md" />
			</div>
			<n-empty
				v-else-if="!findings.length && !error"
				:description="status === 'open' ? 'Nothing open' : 'Nothing resolved yet'"
				class="py-10"
			/>
			<div v-else class="divide-border flex flex-col divide-y">
				<article v-for="finding of findings" :key="finding.id" class="flex flex-col gap-2 px-4 py-3" :data-testid="`attack-surface-finding-${finding.id}`">
					<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
						<n-tag :type="SEVERITY_TAGS[finding.severity]" size="small" round :bordered="false">
							{{ SEVERITY_LABELS[finding.severity] }}
						</n-tag>
						<span class="text-default text-sm font-medium">{{ finding.title }}</span>
						<span class="text-tertiary ml-auto text-xs" :title="dateText(when(finding), dFormats.datetime)">
							{{ status === "open" ? "opened" : "resolved" }} {{ dayjs(when(finding)).fromNow() }}
						</span>
					</div>
					<div class="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
						<button
							type="button"
							class="text-primary font-mono break-all hover:underline"
							:data-testid="`attack-surface-finding-asset-${finding.id}`"
							@click="emit('open-asset', finding.asset.id)"
						>
							<AttackSurfaceText :text="finding.asset.value" />
						</button>
						<span v-if="finding.port !== null" class="text-secondary font-mono">{{ portText(finding) }}</span>
						<CriticalityTag
							v-if="finding.asset.criticality"
							:criticality="normalizeCriticality(finding.asset.criticality)"
						/>
						<template v-if="finding.agents.length">
							<span class="text-tertiary">on</span>
							<AttackSurfaceAgentNames :matches="finding.agents" linked />
						</template>
					</div>
					<p class="text-secondary m-0 text-sm">{{ finding.remediation }}</p>
					<AttackSurfaceEvidence v-if="finding.evidence" :evidence="finding.evidence" />
				</article>
			</div>
			<div v-if="total > PAGE_SIZE" class="border-default flex justify-end border-t px-4 py-2">
				<n-pagination v-model:page="page" :page-size="PAGE_SIZE" :item-count="total" size="small" />
			</div>
		</section>
	</div>
</template>

<script setup lang="ts">
import type { AttackSurfaceFinding, ExposureSeverity, FindingQuery, FindingStatus, SeverityCounts } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { watchDebounced } from "@vueuse/core"
import { NAlert, NButton, NEmpty, NInput, NPagination, NRadioButton, NRadioGroup, NSelect, NSkeleton, NTag } from "naive-ui"
import { computed, onBeforeMount, ref, watch } from "vue"
import Api from "@/api"
import { normalizeCriticality } from "@/components/agents/assetContext/criticality"
import CriticalityTag from "@/components/agents/assetContext/CriticalityTag.vue"
import Icon from "@/components/common/Icon.vue"
import { SECTION_LABEL } from "@/components/common/section-label"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import dayjs from "@/utils/dayjs"
import { portText, SEVERITIES, SEVERITY_LABELS, SEVERITY_TAGS } from "./attackSurface"
import AttackSurfaceAgentNames from "./AttackSurfaceAgentNames.vue"
import AttackSurfaceEvidence from "./AttackSurfaceEvidence.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import { dateText } from "./format"
import { useLatest } from "./useLatest"

const { customerCode, reloadKey } = defineProps<{ customerCode: string; reloadKey: number }>()
const emit = defineEmits<{ (e: "open-asset", assetId: number): void }>()

const SearchIcon = "carbon:search"
const PAGE_SIZE = 25
const SEVERITY_BUTTONS: Record<ExposureSeverity, "error" | "warning" | "info" | "default"> = {
	critical: "error",
	high: "error",
	medium: "warning",
	low: "info",
	informational: "default"
}

const dFormats = useSettingsStore().dateFormat
const latest = useLatest()

const loading = ref(false)
const error = ref<string | null>(null)
const findings = ref<AttackSurfaceFinding[]>([])
const total = ref(0)
const page = ref(1)
const counts = ref<Partial<SeverityCounts>>({})
const ruleCounts = ref<{ rule: string; title: string; count: number }[]>([])
const status = ref<FindingStatus>("open")
const severities = ref<ExposureSeverity[]>([])
const rules = ref<string[]>([])
const search = ref("")

const ruleOptions = computed(() => {
	const listed = ruleCounts.value.map(entry => ({ label: `${entry.title} (${entry.count})`, value: entry.rule }))
	// A rule picked earlier that has nothing left still shows, so it can be taken off.
	for (const rule of rules.value) {
		if (!listed.some(option => option.value === rule)) listed.push({ label: rule, value: rule })
	}
	return listed
})

function when(finding: AttackSurfaceFinding): string {
	return (status.value === "resolved" && finding.resolved_at) || finding.opened_at
}

function toggleSeverity(severity: ExposureSeverity) {
	severities.value = severities.value.includes(severity)
		? severities.value.filter(item => item !== severity)
		: [...severities.value, severity]
}

async function load() {
	loading.value = true
	try {
		const query: FindingQuery = {
			customer_codes: [customerCode],
			status: status.value,
			severity: severities.value,
			rule: rules.value,
			q: search.value.trim(),
			limit: PAGE_SIZE,
			offset: (page.value - 1) * PAGE_SIZE
		}
		const res = await latest.run(signal => Api.attackSurface.getFindings(query, signal))
		if (!res) return
		findings.value = res.data.findings
		total.value = res.data.total
		counts.value = res.data.severities
		ruleCounts.value = res.data.rules
		error.value = null
	} catch (err) {
		error.value = getApiErrorMessage(err as ApiError) || "The exposures couldn't be read."
	} finally {
		if (!latest.busy()) loading.value = false
	}
}

function reload() {
	if (page.value === 1) void load()
	else page.value = 1
}

watch([status, severities, rules], reload)
watchDebounced(search, reload, { debounce: 300 })
watch(page, () => void load())
watch(
	() => reloadKey,
	() => void load()
)

onBeforeMount(() => {
	void load()
})
</script>
