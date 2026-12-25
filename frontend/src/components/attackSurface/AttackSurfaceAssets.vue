<template>
	<div class="flex flex-col gap-3 pt-2" data-testid="attack-surface-assets">
		<div class="flex flex-wrap items-center gap-2">
			<n-radio-group v-model:value="scope" size="small" aria-label="Scope" data-testid="attack-surface-assets-scope">
				<n-radio-button v-for="option of SCOPE_OPTIONS" :key="option.value" :value="option.value">
					{{ option.label }}
				</n-radio-button>
			</n-radio-group>
			<n-select v-model:value="kind" :options="KIND_OPTIONS" size="small" class="w-44!" aria-label="Kind" />
			<n-select
				v-model:value="criticality"
				:options="CRITICALITY_FILTER_OPTIONS"
				multiple
				clearable
				size="small"
				max-tag-count="responsive"
				placeholder="Any criticality"
				class="w-48!"
				aria-label="Criticality"
			/>
			<n-select
				v-model:value="triage"
				:options="TRIAGE_OPTIONS"
				multiple
				clearable
				size="small"
				max-tag-count="responsive"
				placeholder="Any triage"
				class="w-48!"
				aria-label="Triage"
			/>
			<n-input
				v-model:value="search"
				clearable
				size="small"
				placeholder="Search addresses and names"
				class="w-60!"
				aria-label="Search addresses and names"
				data-testid="attack-surface-assets-search"
			>
				<template #prefix><Icon :name="SearchIcon" :size="14" /></template>
			</n-input>
			<n-checkbox v-model:checked="gone" size="small">Gone</n-checkbox>
			<n-select v-model:value="sort" :options="SORT_OPTIONS" size="small" class="ml-auto w-48!" aria-label="Order" />
		</div>

		<p v-if="scope === 'candidate'" class="text-secondary m-0 max-w-3xl text-xs" data-testid="attack-surface-candidates-note">
			Candidates are names and addresses the scans came across that no seed covers. Nothing is sent to them. Declare
			one as a seed in the customer's Attack Surface section to scan it, or dismiss it.
		</p>
		<p v-else-if="scope === 'dismissed'" class="text-secondary m-0 max-w-3xl text-xs">
			Dismissed assets are never scanned again, whatever the seeds say, until an administrator restores them.
		</p>

		<n-alert v-if="error" type="error" :bordered="false">{{ error }}</n-alert>

		<section class="border-default bg-default overflow-hidden rounded-lg border" :aria-busy="loading">
			<header class="bg-secondary border-default flex flex-wrap items-baseline justify-between gap-2 border-b px-4 py-2">
				<span :class="SECTION_LABEL">{{ gone ? "Gone" : SCOPE_LABELS[scope] }}</span>
				<span class="text-secondary text-2xs font-mono tabular-nums" data-testid="attack-surface-assets-total">
					{{ total.toLocaleString() }} {{ total === 1 ? "asset" : "assets" }}
				</span>
			</header>
			<div class="text-tertiary hidden items-center gap-4 px-4 py-2 lg:grid" :class="COLUMNS">
				<span :class="HEAD">Asset</span>
				<span :class="HEAD">Criticality</span>
				<span :class="HEAD">Triage</span>
				<span :class="HEAD">Open ports</span>
				<span :class="HEAD">Open exposures</span>
				<span :class="HEAD">{{ gone ? "Gone since" : "Last seen" }}</span>
			</div>
			<div v-if="loading && !assets.length" class="flex flex-col gap-2 p-3">
				<n-skeleton v-for="n of 4" :key="n" :height="40" :sharp="false" class="rounded-md" />
			</div>
			<n-empty v-else-if="!assets.length && !error" :description="emptyText" class="py-10" />
			<div v-else class="divide-border border-default flex flex-col divide-y border-t">
				<button
					v-for="asset of assets"
					:key="asset.id"
					type="button"
					class="hover:bg-secondary/50 flex w-full flex-wrap items-center gap-x-4 gap-y-1.5 px-4 py-2.5 text-left transition-colors lg:grid"
					:class="COLUMNS_ROW"
					:data-testid="`attack-surface-asset-${asset.id}`"
					@click="emit('open-asset', asset.id)"
				>
					<span class="flex min-w-0 basis-full items-start gap-2">
						<Icon :name="KIND_ICONS[asset.kind]" :size="16" class="text-tertiary mt-0.5 shrink-0" :title="KIND_LABELS[asset.kind]" />
						<span class="flex min-w-0 flex-col gap-0.5">
							<span class="text-default font-mono text-sm break-all">
								<AttackSurfaceText :text="asset.value" />
							</span>
							<span class="text-tertiary flex flex-wrap items-center gap-1.5 text-xs">
								<span v-if="asset.scope !== 'in_scope' || scope !== 'in_scope'">
									{{ scopeReasonText(asset.scope_reason) }}
								</span>
								<span v-if="asset.edge"><AttackSurfaceSegments :segments="edgeSegments(asset.edge, asset.edge_provider)" /></span>
								<n-tag v-if="asset.excluded" size="tiny" round :bordered="false" type="warning">excluded</n-tag>
							</span>
						</span>
					</span>
					<span class="flex items-center gap-1.5">
						<span class="text-tertiary text-xs lg:hidden">Criticality</span>
						<CriticalityTag :criticality="normalizeCriticality(asset.criticality)" />
					</span>
					<span class="flex min-w-0 items-center gap-1.5 lg:flex-col lg:items-start lg:gap-0.5">
						<n-tag :type="TRIAGE_TAGS[asset.triage_status]" size="tiny" round :bordered="false">
							{{ TRIAGE_LABELS[asset.triage_status] }}
						</n-tag>
						<span v-if="asset.triage_assignee" class="text-tertiary truncate text-xs">
							<AttackSurfaceText :text="asset.triage_assignee" />
						</span>
					</span>
					<span class="text-secondary flex items-baseline gap-1 text-xs">
						<span class="font-mono tabular-nums">{{ asset.open_ports }}</span>
						<span class="lg:hidden">open {{ asset.open_ports === 1 ? "port" : "ports" }}</span>
					</span>
					<span class="min-w-0" :class="{ 'hidden lg:block': !totalOf(asset.open_findings) }">
						<AttackSurfaceSeverityTags :counts="asset.open_findings" none="—" />
					</span>
					<span class="text-tertiary text-xs" :title="dateText(seenAt(asset), dFormats.datetime)">
						<span class="lg:hidden">{{ gone ? "Gone" : "Seen" }}</span>
						{{ dayjs(seenAt(asset)).fromNow() }}
					</span>
				</button>
			</div>
			<div v-if="total > PAGE_SIZE" class="border-default flex justify-end border-t px-4 py-2">
				<n-pagination v-model:page="page" :page-size="PAGE_SIZE" :item-count="total" size="small" />
			</div>
		</section>
	</div>
</template>

<script setup lang="ts">
import type { AssetKind, AssetQuery, AssetScope, AttackSurfaceAsset, TriageStatus } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { watchDebounced } from "@vueuse/core"
import { NAlert, NCheckbox, NEmpty, NInput, NPagination, NRadioButton, NRadioGroup, NSelect, NSkeleton, NTag } from "naive-ui"
import { computed, onBeforeMount, ref, watch } from "vue"
import Api from "@/api"
import { CRITICALITY_FILTER_OPTIONS, normalizeCriticality } from "@/components/agents/assetContext/criticality"
import CriticalityTag from "@/components/agents/assetContext/CriticalityTag.vue"
import Icon from "@/components/common/Icon.vue"
import { SECTION_LABEL } from "@/components/common/section-label"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import dayjs from "@/utils/dayjs"
import {
	edgeSegments,
	KIND_ICONS,
	KIND_LABELS,
	SCOPE_LABELS,
	scopeReasonText,
	totalOf,
	TRIAGE_LABELS,
	TRIAGE_STATUSES,
	TRIAGE_TAGS
} from "./attackSurface"
import AttackSurfaceSegments from "./AttackSurfaceSegments.vue"
import AttackSurfaceSeverityTags from "./AttackSurfaceSeverityTags.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import { dateText } from "./format"
import { useLatest } from "./useLatest"

const { customerCode, reloadKey } = defineProps<{ customerCode: string; reloadKey: number }>()
const emit = defineEmits<{ (e: "open-asset", assetId: number): void }>()

const SearchIcon = "carbon:search"
const HEAD = "text-2xs font-medium tracking-[0.12em] uppercase"
const COLUMNS = "grid-cols-[minmax(0,2.2fr)_minmax(0,0.8fr)_minmax(0,1fr)_minmax(0,0.6fr)_minmax(0,1.4fr)_minmax(0,0.8fr)]"
// Below the breakpoint a row is lines of words, wrapping, each cell saying what it is.
const COLUMNS_ROW = "lg:grid-cols-[minmax(0,2.2fr)_minmax(0,0.8fr)_minmax(0,1fr)_minmax(0,0.6fr)_minmax(0,1.4fr)_minmax(0,0.8fr)]"
const PAGE_SIZE = 50
const SCOPE_OPTIONS: { label: string; value: AssetScope }[] = [
	{ label: "In scope", value: "in_scope" },
	{ label: "Candidates", value: "candidate" },
	{ label: "Dismissed", value: "dismissed" }
]
const KIND_OPTIONS: { label: string; value: AssetKind | "any" }[] = [
	{ label: "Addresses and names", value: "any" },
	{ label: "Addresses", value: "ip" },
	{ label: "Names", value: "dns_domain" }
]
const TRIAGE_OPTIONS = TRIAGE_STATUSES.map(status => ({ label: TRIAGE_LABELS[status], value: status }))
const SORT_OPTIONS: { label: string; value: NonNullable<AssetQuery["sort"]> }[] = [
	{ label: "Most exposed first", value: "exposure" },
	{ label: "Most critical first", value: "criticality" },
	{ label: "Newest first", value: "newest" },
	{ label: "By address or name", value: "value" }
]

const dFormats = useSettingsStore().dateFormat
const latest = useLatest()

const loading = ref(false)
const error = ref<string | null>(null)
const assets = ref<AttackSurfaceAsset[]>([])
const total = ref(0)
const page = ref(1)
const scope = ref<AssetScope>("in_scope")
const kind = ref<AssetKind | "any">("any")
const criticality = ref<string[]>([])
const triage = ref<TriageStatus[]>([])
const search = ref("")
const gone = ref(false)
const sort = ref<NonNullable<AssetQuery["sort"]>>("exposure")

const emptyText = computed(() => {
	if (search.value.trim() || criticality.value.length || triage.value.length || kind.value !== "any") {
		return "No asset matches the filters"
	}
	if (gone.value) return "Nothing has gone"
	return { in_scope: "No asset in scope yet", candidate: "No candidate", dismissed: "Nothing dismissed" }[scope.value]
})

function seenAt(asset: AttackSurfaceAsset): string {
	return (gone.value && asset.gone_at) || asset.last_seen_at
}

async function load() {
	loading.value = true
	try {
		const query: AssetQuery = {
			customer_codes: [customerCode],
			scope: [scope.value],
			kind: kind.value === "any" ? undefined : kind.value,
			criticality: criticality.value,
			triage: triage.value,
			q: search.value.trim(),
			gone: gone.value,
			sort: sort.value,
			limit: PAGE_SIZE,
			offset: (page.value - 1) * PAGE_SIZE
		}
		const res = await latest.run(signal => Api.attackSurface.getAssets(query, signal))
		if (!res) return
		assets.value = res.data.assets
		total.value = res.data.total
		error.value = null
		// The page can be gone, once its last asset no longer matches.
		page.value = Math.min(page.value, Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
	} catch (err) {
		error.value = getApiErrorMessage(err as ApiError) || "The assets couldn't be read."
	} finally {
		if (!latest.busy()) loading.value = false
	}
}

function reload() {
	if (page.value === 1) void load()
	else page.value = 1
}

watch([scope, kind, criticality, triage, gone, sort], reload)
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
