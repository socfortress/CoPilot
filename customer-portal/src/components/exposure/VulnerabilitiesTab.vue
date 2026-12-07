<template>
	<div class="flex flex-col gap-3" data-testid="exposure-vulnerabilities">
		<ExposureDisabled v-if="data && !data.enabled" />

		<template v-else>
			<!-- Counts that are also the filter: distinct CVEs of each severity, all agents together.
				 No figures (—) while loading or when Wazuh could not be read: a 0 would read as "none". -->
			<FilterStrip
				v-model="severityModel"
				:options="severityOptions(data?.severities ?? [], !countsKnown)"
				:loading="!countsKnown"
				:label="$t('exposure.vulnerabilities.severityFilter')"
				testid="exposure-severity"
			/>

			<!-- Narrow: the search on a row of its own, then the filter and the order, then the totals and the export. -->
			<div class="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2 @xl:flex @xl:flex-wrap">
				<n-input
					v-model:value="searchInput"
					size="small"
					clearable
					:placeholder="$t('exposure.vulnerabilities.searchPlaceholder')"
					class="col-span-2 min-w-0 @xl:max-w-80! @xl:min-w-64 @xl:flex-1"
					:maxlength="100"
					data-testid="exposure-search"
				>
					<template #prefix><Icon name="carbon:search" :size="14" /></template>
				</n-input>
				<div class="col-span-2 grid grid-cols-2 gap-2 @xl:contents">
					<n-select
						v-model:value="criticalityModel"
						multiple
						size="small"
						clearable
						:options="criticalityChoices"
						:render-label="renderCriticalityLabel"
						:placeholder="$t('exposure.vulnerabilities.criticalityFilter')"
						:consistent-menu-width="false"
						max-tag-count="responsive"
						class="min-w-0 @xl:w-64!"
						data-testid="exposure-criticality"
					/>
					<n-select
						v-model:value="sortModel"
						size="small"
						:options="sortChoices"
						:consistent-menu-width="false"
						class="min-w-0 @xl:w-52!"
						data-testid="exposure-sort"
					/>
				</div>
				<span
					v-if="data && !data.error"
					class="text-tertiary min-w-0 truncate font-mono text-xs tabular-nums"
					:title="totalsLine(data.totals)"
					data-testid="exposure-totals"
				>
					{{ totalsLine(data.totals) }}
				</span>
				<n-button
					size="small"
					secondary
					class="col-start-2 shrink-0 justify-self-end @xl:ml-auto!"
					:loading="exporting"
					:disabled="!data?.totals.findings"
					data-testid="exposure-export"
					@click="exportCsv()"
				>
					<template #icon><Icon name="carbon:download" /></template>
					{{ $t("exposure.vulnerabilities.exportCsv") }}
				</n-button>
			</div>

			<n-alert v-if="countsKnown && unranked" type="warning" :bordered="false" data-testid="exposure-no-epss">
				{{ $t("exposure.vulnerabilities.noEpss") }}
			</n-alert>
			<n-alert v-if="unassessed" type="info" :bordered="false" data-testid="exposure-unassessed">
				<div class="flex flex-wrap items-center justify-between gap-3">
					<span>
						{{
							$t(
								"exposure.vulnerabilities.unassessed",
								{ count: unassessed.toLocaleString() },
								unassessed
							)
						}}
					</span>
					<n-button size="small" secondary @click="includeUnassessed()">
						{{ $t("exposure.vulnerabilities.includeUnassessed", unassessed) }}
					</n-button>
				</div>
			</n-alert>

			<n-alert v-if="failure" type="error" :bordered="false" data-testid="exposure-error">
				<div class="flex flex-wrap items-center justify-between gap-3">
					<span>{{ failure }}</span>
					<n-button size="small" secondary @click="reload()">{{ $t("common.actions.tryAgain") }}</n-button>
				</div>
			</n-alert>

			<section
				v-else
				class="border-default bg-default @container overflow-hidden rounded-lg border"
				:aria-busy="loading || undefined"
			>
				<div
					class="bg-secondary border-default text-tertiary hidden items-center gap-4 border-b px-4 py-2 @3xl:grid"
					:class="COLUMNS"
				>
					<span :class="HEAD">{{ $t("common.fields.severity") }}</span>
					<span :class="HEAD">{{ $t("exposure.vulnerabilities.columns.vulnerability") }}</span>
					<span :class="HEAD" class="text-right">{{ $t("exposure.vulnerabilities.columns.agents") }}</span>
					<span :class="HEAD" class="text-right">CVSS</span>
					<span :class="HEAD" class="text-right">EPSS</span>
					<span :class="HEAD">{{ $t("exposure.vulnerabilities.columns.firstSeen") }}</span>
					<span />
				</div>

				<div v-if="!data" class="flex flex-col gap-3 p-3" data-testid="exposure-loading">
					<n-skeleton v-for="n of 6" :key="n" :height="44" :sharp="false" class="rounded-md" />
				</div>
				<n-empty
					v-else-if="!data.cves.length"
					:description="
						data.agents_in_scope === 0
							? $t('exposure.vulnerabilities.noAgent')
							: state.severity || state.search || state.criticality.length
								? $t('exposure.vulnerabilities.noMatch')
								: $t('exposure.vulnerabilities.none')
					"
					class="min-h-40 justify-center"
					data-testid="exposure-empty"
				/>
				<div v-else class="divide-border flex flex-col divide-y" :class="{ 'opacity-60': loading }">
					<button
						v-for="row of data.cves"
						:key="row.cve_id"
						type="button"
						class="group hover:bg-secondary/50 focus-visible:outline-primary grid w-full cursor-pointer items-start gap-x-3 gap-y-1.5 px-4 py-2.5 text-left transition-colors focus-visible:outline-2 focus-visible:-outline-offset-2 @3xl:gap-x-4 @3xl:gap-y-0"
						:class="COLUMNS_ROW"
						:data-cve="row.cve_id"
						data-testid="exposure-cve-row"
						@click="openCve(row.cve_id)"
					>
						<!-- Everything sits on the CVE id's line: the chip, the figures and the chevron. -->
						<span class="flex h-5 items-center [grid-area:sev]">
							<span :class="[CHIP, severityClasses(row.severity)]">{{
								row.severity ? severityText(row.severity) : $t("exposure.vulnerabilities.unknownSeverity")
							}}</span>
						</span>
						<span class="flex min-w-0 flex-col gap-0.5 leading-tight [grid-area:vuln]">
							<span class="text-default truncate font-mono text-sm">{{ row.cve_id }}</span>
							<span
								v-if="row.packages.length"
								class="text-secondary truncate text-xs"
								:title="row.packages.join(', ')"
							>
								<bdi>{{ row.packages.join(", ") }}</bdi>
							</span>
						</span>
						<span class="text-default text-right font-mono text-sm tabular-nums [grid-area:hosts]">
							<span class="text-tertiary mr-1 text-xs uppercase @3xl:hidden">{{ $t("exposure.vulnerabilities.agentsShort") }}</span>
							{{ row.hosts.toLocaleString() }}
						</span>
						<span
							class="text-right font-mono text-sm tabular-nums [grid-area:cvss]"
							:class="cvssClass(row.cvss)"
						>
							<span class="text-tertiary mr-1 text-xs font-normal uppercase @3xl:hidden">
								{{ $t("exposure.vulnerabilities.cvssShort") }}
							</span>
							{{ formatCvss(row.cvss) }}
						</span>
						<span class="text-secondary text-right font-mono text-sm tabular-nums [grid-area:epss]">
							<span class="text-tertiary mr-1 text-xs uppercase @3xl:hidden">{{ $t("exposure.vulnerabilities.epssShort") }}</span>
							{{ formatEpss(row.epss) }}
						</span>
						<span
							class="text-secondary hidden text-xs leading-5 whitespace-nowrap [grid-area:seen] @3xl:block"
						>
							{{ row.first_detected ? formatDate(row.first_detected, dFormats.date, { tz: true }) : "—" }}
						</span>
						<Icon
							name="carbon:chevron-right"
							:size="14"
							class="text-tertiary group-hover:text-default mt-[3px] justify-self-end [grid-area:chev]"
						/>
					</button>
				</div>

				<footer
					v-if="data && data.total_cves > PAGE_SIZE"
					class="bg-secondary border-default flex flex-wrap items-center justify-between gap-3 border-t px-4 py-2"
				>
					<span class="text-tertiary font-mono text-xs tabular-nums" data-testid="exposure-range">
						{{ rangeLabel }}
					</span>
					<n-pagination
						:page="state.page"
						:page-count
						:page-slot="6"
						size="small"
						data-testid="exposure-pagination"
						@update:page="setPage"
					/>
				</footer>
				<p
					v-if="data?.truncated"
					class="text-tertiary border-default border-t px-4 py-2 text-xs"
					data-testid="exposure-truncated"
				>
					{{ $t("exposure.vulnerabilities.truncated") }}
				</p>
			</section>
		</template>

		<CveDrawer v-model:show="drawerOpen" :cve-id="drawerCve" :criticality="state.criticality" />
	</div>
</template>

<script setup lang="ts">
import type { VulnerabilityState } from "./exposure"
import type { CriticalityChoice } from "@/components/agents/criticality"
import type { ApiError } from "@/types/common"
import type { CveSort, ExposureSeverity } from "@/types/exposure"
import { refDebounced } from "@vueuse/core"
import { saveAs } from "file-saver"
import { NAlert, NButton, NEmpty, NInput, NPagination, NSelect, NSkeleton, useMessage } from "naive-ui"
import { computed, ref, watch } from "vue"
import { useI18n } from "vue-i18n"
import { useRoute, useRouter } from "vue-router"
import Api from "@/api"
import FilterStrip from "@/components/agents/AgentDetails/FilterStrip.vue"
import { criticalityOptions, NOT_SET, renderCriticalityLabel } from "@/components/agents/criticality"
import Icon from "@/components/common/Icon.vue"
import { useCustomerFilterStore } from "@/stores/customerFilter"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import { formatDate } from "@/utils/format"
import CveDrawer from "./CveDrawer.vue"
import {
	exportFilename,
	formatCvss,
	formatEpss,
	PAGE_SIZE,
	severityClasses,
	severityOptions,
	severityText,
	sortOptions,
	totalsLine,
	vulnerabilityStateFromQuery,
	withExposureQuery
} from "./exposure"
import ExposureDisabled from "./ExposureDisabled.vue"
import { useExposureVulnerabilities } from "./useExposure"

/**
 * The Exposure page's vulnerabilities (#1289): distinct CVEs across all the customer's agents,
 * or those of a criticality, the highest CVSS, the highest EPSS score or the most agents first
 * (#1424). The filters, the order and the page live in the URL; a row opens the CVE with the
 * agents it affects.
 */

const HEAD = "text-xxs font-medium tracking-[0.12em] uppercase"
const CHIP = "inline-flex rounded border px-1.5 py-0.5 text-xxs font-medium tracking-wide uppercase"
const COLUMNS = "grid-cols-[6rem_minmax(0,1fr)_4.5rem_4rem_4.5rem_7rem_1rem]"
const COLUMNS_ROW = [
	"grid-cols-[auto_minmax(0,1fr)_auto]",
	"[grid-template-areas:'sev_vuln_chev'_'hosts_cvss_epss']",
	"@3xl:grid-cols-[6rem_minmax(0,1fr)_4.5rem_4rem_4.5rem_7rem_1rem]",
	"@3xl:[grid-template-areas:'sev_vuln_hosts_cvss_epss_seen_chev']"
]

const route = useRoute()
const router = useRouter()
const message = useMessage()
const { t } = useI18n()
const dFormats = useSettingsStore().dateFormat
const customerFilterStore = useCustomerFilterStore()

const state = computed<VulnerabilityState>(() => vulnerabilityStateFromQuery(route.query))
const { data, error, loading, unranked, reload } = useExposureVulnerabilities(state)

const failure = computed(() => error.value || data.value?.error || null)
const countsKnown = computed(() => !!data.value && !data.value.error)
const pageCount = computed(() => Math.max(1, Math.ceil(Math.min(data.value?.total_cves ?? 0, 10000) / PAGE_SIZE)))
const rangeLabel = computed(() => {
	const total = data.value?.total_cves ?? 0
	const start = (state.value.page - 1) * PAGE_SIZE + 1
	return t("exposure.vulnerabilities.range", {
		start: start.toLocaleString(),
		end: Math.min(start + PAGE_SIZE - 1, total).toLocaleString(),
		total: total.toLocaleString()
	})
})

function write(next: Partial<VulnerabilityState>) {
	const merged = { ...state.value, ...next }
	router.replace({ query: withExposureQuery(route.query, "vulnerabilities", merged) })
}

const severityModel = computed<ExposureSeverity | "All">({
	get: () => state.value.severity ?? "All",
	// A narrower list starts again from its first page.
	set: value => write({ severity: value === "All" ? null : value, page: 1 })
})

const criticalityChoices = computed(() => criticalityOptions())
const criticalityModel = computed<CriticalityChoice[]>({
	get: () => state.value.criticality,
	set: value => write({ criticality: value, page: 1 })
})

const sortChoices = computed(() => sortOptions())
const sortModel = computed<CveSort>({
	get: () => state.value.sort,
	set: value => write({ sort: value, page: 1 })
})

// Agents the filter left out only because nobody has set their criticality. Not saying so would
// make an empty list read as good news.
const unassessed = computed(() => (countsKnown.value && data.value?.agents_without_criticality) || 0)

function includeUnassessed() {
	write({ criticality: [NOT_SET, ...state.value.criticality], page: 1 })
}

function setPage(page: number) {
	write({ page })
}

// Typed, so debounced; the URL changing under us (back, a link) refills the box.
const searchInput = ref(state.value.search)
watch(refDebounced(searchInput, 300), value => {
	if ((value ?? "").trim() !== state.value.search) write({ search: value ?? "", page: 1 })
})
watch(
	() => state.value.search,
	value => {
		if ((searchInput.value ?? "").trim() !== value) searchInput.value = value
	}
)

function cvssClass(score: number | null) {
	if (score == null) return "text-tertiary"
	if (score >= 9) return "text-error font-semibold"
	if (score >= 7) return "text-warning font-semibold"
	return "text-default"
}

const drawerOpen = ref(false)
const drawerCve = ref<string | null>(null)

function openCve(cveId: string) {
	drawerCve.value = cveId
	drawerOpen.value = true
}

const exporting = ref(false)

async function exportCsv() {
	exporting.value = true
	try {
		const { severity, search, criticality } = state.value
		const filters = { severity, search, criticality }
		const response = await Api.exposure.exportVulnerabilities(filters, customerFilterStore.queryCustomerCodes)
		saveAs(response.data, exportFilename(filters))
		if (response.headers?.["x-export-truncated"] === "true") {
			message.warning(t("exposure.vulnerabilities.exportTruncated"))
		}
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || t("exposure.vulnerabilities.exportFailed"))
	} finally {
		exporting.value = false
	}
}
</script>
