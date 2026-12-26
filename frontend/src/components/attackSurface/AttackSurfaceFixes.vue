<template>
	<div class="flex flex-col gap-3 pt-2" data-testid="attack-surface-fixes">
		<p class="text-secondary m-0 max-w-3xl text-sm">
			What to fix, the most urgent first: by how bad it is, whether attackers exploit it already or are likely to,
			and how critical the server is. Open one to see why it is where it is, and what to do.
		</p>
		<div class="flex flex-wrap items-center gap-2">
			<n-select
				v-if="!customerCode"
				v-model:value="customers"
				:options="customerOptions"
				multiple
				filterable
				clearable
				size="small"
				max-tag-count="responsive"
				placeholder="Every customer"
				class="w-72!"
				aria-label="Customers"
				data-testid="attack-surface-fixes-customer"
			/>
			<n-select
				v-model:value="kind"
				:options="FIX_KIND_OPTIONS"
				size="small"
				class="w-56!"
				aria-label="Kind"
				data-testid="attack-surface-fixes-kind"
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
				data-testid="attack-surface-fixes-triage"
			/>
			<n-input
				v-model:value="search"
				clearable
				size="small"
				placeholder="Address, agent, software or CVE"
				class="w-76!"
				aria-label="Search by exposure, address, name, agent, software or CVE"
			>
				<template #prefix><Icon :name="SearchIcon" :size="14" /></template>
			</n-input>
		</div>
		<!-- One button a priority, with how many there are: picking none shows them all. -->
		<div class="flex flex-wrap items-center gap-1.5" role="group" aria-label="Priority">
			<n-button
				v-for="priority of FIX_PRIORITIES"
				:key="priority"
				size="tiny"
				round
				:secondary="!priorities.includes(priority)"
				:type="priorities.includes(priority) ? 'primary' : 'default'"
				:aria-pressed="priorities.includes(priority)"
				:data-testid="`attack-surface-fixes-${priority}`"
				@click="togglePriority(priority)"
			>
				<span class="mr-1.5 size-2 rounded-full" :style="{ backgroundColor: PRIORITY_TONE[priority] }" />
				{{ priority }}
				<span class="ml-1 font-mono tabular-nums opacity-80">
					{{ (found?.priorities[priority] ?? 0).toLocaleString() }}
				</span>
			</n-button>
		</div>

		<n-alert v-if="error" type="error" :bordered="false">{{ error }}</n-alert>

		<section class="border-default bg-default overflow-hidden rounded-lg border" :aria-busy="loading">
			<header
				class="bg-secondary border-default flex flex-wrap items-baseline justify-between gap-2 border-b px-4 py-2"
			>
				<span :class="SECTION_LABEL">To fix</span>
				<span class="text-secondary text-2xs font-mono tabular-nums">
					{{ total.toLocaleString() }} matching
				</span>
			</header>
			<div
				class="text-tertiary hidden items-center gap-4 px-4 py-2 xl:grid"
				:class="customerCode ? HEAD_COLUMNS : HEAD_COLUMNS_WITH_CUSTOMER"
			>
				<span :class="HEAD">Priority</span>
				<span :class="HEAD">What</span>
				<span v-if="!customerCode" :class="HEAD">Customer</span>
				<span :class="HEAD">Where</span>
				<span :class="HEAD">Server</span>
				<span :class="HEAD">Triage</span>
			</div>
			<div v-if="loading && !found" class="flex flex-col gap-2 p-3">
				<n-skeleton v-for="n of 4" :key="n" :height="44" :sharp="false" class="rounded-md" />
			</div>
			<n-empty v-else-if="found && !found.fixes.length && !error" :description="nothing" class="py-10" />
			<div v-else-if="found" class="divide-border border-default flex flex-col divide-y border-t">
				<AttackSurfaceFixRow
					v-for="fix of found.fixes"
					:key="fixKey(fix)"
					:fix
					:columns="customerCode ? ROW_COLUMNS : ROW_COLUMNS_WITH_CUSTOMER"
					:with-customer="!customerCode"
					@open-service="openPort(fix, $event)"
				/>
			</div>
			<div v-if="total > PAGE_SIZE" class="border-default flex justify-end border-t px-4 py-2">
				<n-pagination v-model:page="page" :page-size="PAGE_SIZE" :item-count="total" size="small" />
			</div>
			<footer
				v-if="found && notes(found).length"
				class="border-default text-tertiary flex flex-col gap-1 border-t px-4 py-2 text-xs"
				data-testid="attack-surface-fixes-notes"
			>
				<span v-for="note of notes(found)" :key="note">{{ note }}</span>
			</footer>
		</section>
	</div>
</template>

<script setup lang="ts">
// What to fix first (#1468), of one customer or of all the caller sees: exposures and vulnerable software in one list, as
// CoPilot ranks them.
import type {
	AttackSurfaceFix,
	FixKind,
	FixListResponse,
	FixPriority,
	FixQuery,
	TriageStatus
} from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { watchDebounced } from "@vueuse/core"
import { NAlert, NButton, NEmpty, NInput, NPagination, NSelect, NSkeleton } from "naive-ui"
import { computed, nextTick, onActivated, onBeforeMount, ref, shallowRef, watch } from "vue"
import { useRoute } from "vue-router"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { SECTION_LABEL } from "@/components/common/section-label"
import { PRIORITY_TONE } from "@/components/incidentManagement/alerts/priority"
import { useCustomerOptions } from "@/composables/useCustomerOptions"
import { useGlobalCustomerFilter } from "@/composables/useGlobalCustomerFilter"
import { getApiErrorMessage } from "@/utils"
import { TRIAGE_OPTIONS } from "./attackSurface"
import AttackSurfaceFixRow from "./AttackSurfaceFixRow.vue"
import { FIX_KIND_OPTIONS, FIX_PRIORITIES, fixKey, notes, nothingText, placeId } from "./fixes"
import { DRAWERS } from "./navigation"
import { useLatest } from "./useLatest"

const { customerCode = null, reloadKey = 0 } = defineProps<{
	/** Null for every customer. */
	customerCode?: string | null
	reloadKey?: number
}>()
const emit = defineEmits<{ (e: "open-service", serviceId: number, customerCode: string): void }>()

const SearchIcon = "carbon:search"
const PAGE_SIZE = 25
const HEAD = "text-2xs font-medium tracking-[0.12em] uppercase"
// One grid for the head and every row, written out in full: Tailwind finds classes by reading the source. Below the
// breakpoint a row is lines of words, wrapping. The last but one has room for "Not the customer's".
const HEAD_COLUMNS = "grid-cols-[4.5rem_minmax(0,2.6fr)_minmax(0,1.6fr)_minmax(0,1.5fr)_minmax(7.5rem,1fr)_1rem]"
const ROW_COLUMNS = "xl:grid-cols-[4.5rem_minmax(0,2.6fr)_minmax(0,1.6fr)_minmax(0,1.5fr)_minmax(7.5rem,1fr)_1rem]"
const HEAD_COLUMNS_WITH_CUSTOMER =
	"grid-cols-[4.5rem_minmax(0,2.4fr)_minmax(0,1fr)_minmax(0,1.5fr)_minmax(0,1.4fr)_minmax(7.5rem,0.9fr)_1rem]"
const ROW_COLUMNS_WITH_CUSTOMER =
	"xl:grid-cols-[4.5rem_minmax(0,2.4fr)_minmax(0,1fr)_minmax(0,1.5fr)_minmax(0,1.4fr)_minmax(7.5rem,0.9fr)_1rem]"

const route = useRoute()
const { globalCustomerCodes, onGlobalCustomerFilterChange } = useGlobalCustomerFilter()
const { options: customerOptions, load: loadCustomers } = useCustomerOptions()
const latest = useLatest()

const loading = ref(false)
const error = ref<string | null>(null)
const found = shallowRef<FixListResponse | null>(null)
const page = ref(1)
const customers = ref<string[]>([...globalCustomerCodes.value])
const priorities = ref<FixPriority[]>([])
const kind = ref<FixKind | "all">("all")
const triage = ref<TriageStatus[]>([])
const search = ref("")

const total = computed(() => found.value?.total ?? 0)
const nothing = computed(() => {
	const narrowed = priorities.value.length || kind.value !== "all" || triage.value.length || search.value.trim()
	return narrowed || !found.value ? "Nothing matches the filters" : nothingText(found.value)
})

function togglePriority(priority: FixPriority) {
	priorities.value = priorities.value.includes(priority)
		? priorities.value.filter(item => item !== priority)
		: [...priorities.value, priority]
}

async function load() {
	loading.value = true
	try {
		const query: FixQuery = {
			customer_codes: customerCode ? [customerCode] : customers.value,
			priority: priorities.value,
			kind: kind.value === "all" ? undefined : kind.value,
			triage: triage.value,
			q: search.value.trim(),
			limit: PAGE_SIZE,
			offset: (page.value - 1) * PAGE_SIZE
		}
		const res = await latest.run(signal => Api.attackSurface.getFixes(query, signal))
		if (!res) return
		found.value = res.data
		error.value = null
		// The page can be gone, once the last thing on it is fixed.
		page.value = Math.min(page.value, Math.max(1, Math.ceil(res.data.total / PAGE_SIZE)))
	} catch (err) {
		error.value = getApiErrorMessage(err as ApiError) || "What to fix couldn't be read."
	} finally {
		if (!latest.busy()) loading.value = false
	}
}

function reload() {
	if (page.value === 1) void load()
	else page.value = 1
}

watch([customers, priorities, kind, triage], reload)
watchDebounced(search, reload, { debounce: 300 })
watch(page, () => void load())
watch(
	() => reloadKey,
	() => void load()
)

// The sidebar's customers narrow the list live; emptied, every customer shows again.
onGlobalCustomerFilterChange(codes => {
	if (!customerCode) customers.value = codes
})

onBeforeMount(() => {
	void load()
	if (!customerCode) void loadCustomers()
})

/** The port that was opened last, by its id in the page. */
let left: string | null = null

function openPort(fix: AttackSurfaceFix, serviceId: number) {
	left = placeId(fix, serviceId)
	emit("open-service", serviceId, fix.customer_code)
}

/** Back to that port. Each change of the URL scrolls the page to its top. */
async function goBack() {
	await nextTick()
	if (left) document.getElementById(left)?.scrollIntoView?.({ block: "center" })
	left = null
}

// A customer's list stays under what is opened from it.
const covered = computed(() => DRAWERS.some(drawer => route.query[drawer]))
watch(covered, now => {
	if (customerCode && !now) void goBack()
})

// That of every customer is kept as it was meanwhile. What people did there can have changed it.
let shownBefore = false
onActivated(() => {
	if (shownBefore) void load()
	shownBefore = true
	void goBack()
})
</script>
