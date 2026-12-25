<template>
	<div class="flex flex-col gap-4" data-testid="attack-surface-overview">
		<!-- The headline figures, over the customers the filters keep. Six fill every row of two, three or six columns. -->
		<dl
			class="bg-border border-default m-0 grid grid-cols-2 gap-px overflow-hidden rounded-lg border sm:grid-cols-3 xl:grid-cols-6"
		>
			<div
				v-for="tile of tiles"
				:key="tile.key"
				class="bg-default flex flex-col gap-1 px-4 py-3"
				:data-testid="`attack-surface-tile-${tile.key}`"
			>
				<dt :class="SECTION_LABEL">{{ tile.label }}</dt>
				<dd class="m-0 mt-auto flex flex-wrap items-baseline gap-x-2">
					<span class="text-default text-2xl font-semibold">{{ tile.value }}</span>
					<span v-if="tile.hint" class="text-tertiary text-xs">{{ tile.hint }}</span>
				</dd>
			</div>
		</dl>

		<div class="flex flex-wrap items-center gap-2">
			<n-select
				v-model:value="customerFilter"
				:options="customerOptions"
				multiple
				filterable
				clearable
				max-tag-count="responsive"
				placeholder="Every customer"
				class="w-72!"
				aria-label="Customers"
				data-testid="attack-surface-filter-customer"
			/>
			<n-select
				v-model:value="stateFilter"
				:options="STATE_OPTIONS"
				class="w-72!"
				aria-label="Which customers"
				data-testid="attack-surface-filter-state"
			/>
			<n-input v-model:value="search" clearable placeholder="Search customers" class="w-60!" aria-label="Search customers">
				<template #prefix><Icon :name="SearchIcon" :size="14" /></template>
			</n-input>
		</div>

		<n-alert v-if="error" type="error" :bordered="false">{{ errorText }}</n-alert>

		<section class="border-default bg-default overflow-hidden rounded-lg border" :aria-busy="loading">
			<div class="text-tertiary hidden items-end gap-4 px-4 py-2 xl:grid" :class="COLUMNS">
				<span :class="HEAD">Customer</span>
				<span :class="HEAD">Scanning</span>
				<span :class="HEAD">In scope</span>
				<span :class="HEAD">Open exposures</span>
				<span :class="HEAD">Vulnerable ports</span>
				<span :class="HEAD">Changes, {{ changesDays }}&nbsp;days</span>
				<span :class="HEAD">Last scan</span>
				<span :class="HEAD">Next window</span>
			</div>
			<div v-if="loading && !customers.length" class="flex flex-col gap-2 p-3">
				<n-skeleton v-for="n of 3" :key="n" :height="48" :sharp="false" class="rounded-md" />
			</div>
			<n-empty
				v-else-if="!customers.length && !error"
				description="No customer to show"
				class="py-10"
				data-testid="attack-surface-overview-empty"
			/>
			<n-empty v-else-if="!shown.length" description="No customer matches the filters" class="py-10" />
			<div v-else class="divide-border border-default flex flex-col divide-y border-t">
				<button
					v-for="customer of shown"
					:key="customer.customer_code"
					type="button"
					class="hover:bg-secondary/50 flex w-full flex-wrap items-center gap-x-4 gap-y-1.5 px-4 py-3 text-left transition-colors xl:grid"
					:class="COLUMNS_ROW"
					:data-testid="`attack-surface-row-${customer.customer_code}`"
					@click="emit('open', customer.customer_code)"
				>
					<span class="flex min-w-0 basis-full flex-col">
						<span class="text-default truncate text-sm font-medium" :title="customer.customer_name || undefined">
							<AttackSurfaceText :text="customer.customer_name || customer.customer_code" />
						</span>
						<span class="text-tertiary truncate font-mono text-xs">{{ customer.customer_code }}</span>
					</span>
					<span class="flex min-w-0 flex-wrap items-center gap-1.5">
						<n-tag
							:type="customerState(customer).type"
							size="small"
							round
							:bordered="false"
							:title="heldBecause(customer)"
						>
							<template #icon><Icon :name="customerState(customer).icon" :size="12" /></template>
							{{ customerState(customer).label }}
						</n-tag>
					</span>
					<span class="text-secondary text-xs" :class="{ 'hidden xl:block': !customer.set_up }">
						<template v-if="customer.set_up">
							<span class="text-default font-mono tabular-nums">{{ customer.addresses }}</span>
							{{ customer.addresses === 1 ? "address" : "addresses" }},
							<span class="text-default font-mono tabular-nums">{{ customer.names }}</span>
							{{ customer.names === 1 ? "name" : "names" }},
							<span class="text-default font-mono tabular-nums">{{ customer.open_ports }}</span>
							open {{ customer.open_ports === 1 ? "port" : "ports" }}
							<span v-if="customer.candidates" class="text-warning block">
								{{ customer.candidates }} {{ customer.candidates === 1 ? "candidate" : "candidates" }} to look at
							</span>
						</template>
						<template v-else>—</template>
					</span>
					<span class="min-w-0 items-center gap-1.5" :class="customer.set_up ? 'flex' : 'hidden xl:flex'">
						<span class="text-tertiary text-xs xl:hidden">Exposures</span>
						<AttackSurfaceSeverityTags v-if="customer.set_up" :counts="customer.open_findings" />
						<span v-else class="text-tertiary text-xs">—</span>
					</span>
					<span
						class="min-w-0 items-center gap-1.5"
						:class="totalOf(customer.vulnerable_ports) ? 'flex' : 'hidden xl:flex'"
						:data-testid="`attack-surface-vulnerable-${customer.customer_code}`"
					>
						<span class="text-tertiary text-xs xl:hidden">Vulnerable ports</span>
						<AttackSurfaceSeverityTags
							v-if="customer.set_up"
							:counts="customer.vulnerable_ports"
							of="ports"
							none="None known"
						/>
						<span v-else class="text-tertiary text-xs">—</span>
					</span>
					<span class="text-secondary items-baseline gap-1 text-xs" :class="customer.set_up ? 'flex' : 'hidden xl:block'">
						<span class="font-mono tabular-nums">{{ customer.set_up ? customer.changes : "—" }}</span>
						<span v-if="customer.set_up" class="xl:hidden">
							{{ customer.changes === 1 ? "change" : "changes" }} in {{ changesDays }} days
						</span>
					</span>
					<span class="flex min-w-0 flex-wrap items-center gap-1.5 text-xs">
						<template v-if="customer.last_scan">
							<n-tag :type="SCAN_STATUS_TAGS[customer.last_scan.status]" size="tiny" round :bordered="false">
								{{ SCAN_STATUS_LABELS[customer.last_scan.status] }}
							</n-tag>
							<span
								v-if="customer.last_scan.ended_at"
								class="text-tertiary"
								:title="dateText(customer.last_scan.ended_at, dFormats.datetime)"
							>
								{{ dayjs(customer.last_scan.ended_at).fromNow() }}
							</span>
						</template>
						<span v-else class="text-tertiary">Never scanned</span>
					</span>
					<span
						v-if="customer.next_window_at"
						class="text-tertiary flex flex-wrap gap-x-1 text-xs"
						:title="`${dateText(customer.next_window_at, dFormats.datetime)} your time`"
					>
						<span class="xl:hidden">Next window</span>
						<span v-for="(parts, index) of nextWindow(customer)" :key="index">
							<span v-for="part of parts" :key="part" class="inline-block">{{ part }}</span>
						</span>
					</span>
					<span v-else class="text-tertiary hidden text-xs xl:block">—</span>
				</button>
			</div>
		</section>
	</div>
</template>

<script setup lang="ts">
import type { Counts } from "./attackSurface"
import type { AttackSurfaceCustomer } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { NAlert, NEmpty, NInput, NSelect, NSkeleton, NTag } from "naive-ui"
import { computed, onBeforeMount, onBeforeUnmount, ref, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { SECTION_LABEL } from "@/components/common/section-label"
import { useGlobalCustomerFilter } from "@/composables/useGlobalCustomerFilter"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import dayjs from "@/utils/dayjs"
import { BLOCK_TEXT, customerState, SCAN_STATUS_LABELS, SCAN_STATUS_TAGS, totalOf } from "./attackSurface"
import AttackSurfaceSeverityTags from "./AttackSurfaceSeverityTags.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import { dateText, zonedTime, zoneParts } from "./format"

const { scanningEnabled } = defineProps<{
	/** The deployment's switch; null while unknown. */
	scanningEnabled: boolean | null
}>()
const emit = defineEmits<{ (e: "open", customerCode: string): void }>()

type StateFilter = "all" | "on" | "attention" | "vulnerable" | "held" | "not_set_up"

const SearchIcon = "carbon:search"
const HEAD = "text-2xs font-medium tracking-[0.12em] uppercase"
// One grid for the head and every row, so the columns line up. Written out in full, not composed:
// Tailwind finds classes by reading the source.
const COLUMNS =
	"grid-cols-[minmax(0,1.2fr)_minmax(0,1.25fr)_minmax(0,1.3fr)_minmax(0,1.1fr)_minmax(0,1.1fr)_minmax(0,0.8fr)_minmax(0,1fr)_minmax(0,1.15fr)]"
// Below the breakpoint a row is lines of words, wrapping, each cell saying what it is.
const COLUMNS_ROW =
	"xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1.25fr)_minmax(0,1.3fr)_minmax(0,1.1fr)_minmax(0,1.1fr)_minmax(0,0.8fr)_minmax(0,1fr)_minmax(0,1.15fr)]"
const STATE_OPTIONS: { label: string; value: StateFilter }[] = [
	{ label: "Any state", value: "all" },
	{ label: "On", value: "on" },
	{ label: "With open exposures", value: "attention" },
	{ label: "With vulnerable ports", value: "vulnerable" },
	{ label: "Off, paused or needing approval", value: "held" },
	{ label: "Not set up", value: "not_set_up" }
]
/** While a customer is being scanned the list is read again this often (and only while the page is shown). */
const POLL_MS = 30_000

const dFormats = useSettingsStore().dateFormat
const { globalCustomerCodes, onGlobalCustomerFilterChange } = useGlobalCustomerFilter()

const loading = ref(false)
const error = ref<ApiError | null>(null)
const customers = ref<AttackSurfaceCustomer[]>([])
const changesDays = ref(7)
const customerFilter = ref<string[]>([...globalCustomerCodes.value])
const stateFilter = ref<StateFilter>("all")
const search = ref("")
let timer: ReturnType<typeof setInterval> | null = null

const errorText = computed(() => (error.value ? getApiErrorMessage(error.value) || "The customers couldn't be read." : ""))
const customerOptions = computed(() =>
	customers.value.map(customer => ({
		label: customer.customer_name ? `${customer.customer_name} (${customer.customer_code})` : customer.customer_code,
		value: customer.customer_code
	}))
)

function keeps(customer: AttackSurfaceCustomer, state: StateFilter): boolean {
	switch (state) {
		case "on":
			return customer.set_up && !customer.blocked_by.length
		case "attention":
			return totalOf(customer.open_findings) > 0
		case "vulnerable":
			return totalOf(customer.vulnerable_ports) > 0
		case "held":
			return customer.set_up && customer.blocked_by.length > 0
		case "not_set_up":
			return !customer.set_up
		default:
			return true
	}
}

const shown = computed(() => {
	const needle = search.value.trim().toLocaleLowerCase()
	return customers.value.filter(
		customer =>
			(!customerFilter.value.length || customerFilter.value.includes(customer.customer_code)) &&
			keeps(customer, stateFilter.value) &&
			(!needle ||
				customer.customer_code.toLocaleLowerCase().includes(needle) ||
				(customer.customer_name ?? "").toLocaleLowerCase().includes(needle))
	)
})

const tiles = computed(() => {
	const list = shown.value
	const sum = (pick: (customer: AttackSurfaceCustomer) => number) => list.reduce((total, customer) => total + pick(customer), 0)
	/** How many there are by severity, and how many of those are critical or high, or what to say when none is. */
	const bySeverity = (pick: (customer: AttackSurfaceCustomer) => Counts, otherwise = "") => {
		const severe = sum(customer => (pick(customer)?.critical ?? 0) + (pick(customer)?.high ?? 0))
		return {
			value: sum(customer => totalOf(pick(customer))).toLocaleString(),
			hint: severe ? `${severe.toLocaleString()} critical or high` : otherwise
		}
	}
	const on = list.filter(customer => customer.set_up && !customer.blocked_by.length).length
	return [
		{ key: "customers", label: "Scanning on", value: on.toLocaleString(), hint: `of ${list.length} customers` },
		{ key: "assets", label: "In scope", value: sum(c => c.addresses + c.names).toLocaleString(), hint: "addresses, names" },
		{ key: "ports", label: "Open ports", value: sum(c => c.open_ports).toLocaleString(), hint: "" },
		{ key: "exposures", label: "Open exposures", ...bySeverity(customer => customer.open_findings) },
		{ key: "vulnerable", label: "Vulnerable ports", ...bySeverity(customer => customer.vulnerable_ports, "known") },
		{ key: "changes", label: "Changes", value: sum(c => c.changes).toLocaleString(), hint: `in ${changesDays.value} days` }
	]
})

/** Why nothing is scanned for it, on hover: the tag has room for a word or two. */
function heldBecause(customer: AttackSurfaceCustomer): string | undefined {
	return customer.blocked_by.map(block => BLOCK_TEXT[block]).join(" ") || undefined
}

/** When its next window opens, by the customer's own clocks, and whose clocks those are: each in the parts it may wrap in. */
function nextWindow(customer: AttackSurfaceCustomer): string[][] {
	if (!customer.next_window_at) return []
	const { text, zone } = zonedTime(customer.next_window_at, customer.timezone, dFormats.datetime)
	return [[text], zoneParts(zone)]
}

async function load(quiet = false) {
	if (!quiet) loading.value = true
	error.value = null
	try {
		const res = await Api.attackSurface.getOverview()
		customers.value = res.data.customers
		changesDays.value = res.data.changes_days
	} catch (err) {
		if (!quiet) error.value = err as ApiError
	} finally {
		loading.value = false
	}
}

// The sidebar's customers filter the list live; emptied, every customer shows again.
onGlobalCustomerFilterChange(codes => {
	customerFilter.value = codes
})

// Switched for the whole deployment, every customer's state and next window changed.
watch(
	() => scanningEnabled,
	(_now, before) => {
		if (before !== null) void load(true)
	}
)

onBeforeMount(() => {
	void load()
	timer = setInterval(() => {
		if (document.visibilityState === "visible" && customers.value.some(customer => customer.scanning)) void load(true)
	}, POLL_MS)
})

onBeforeUnmount(() => {
	if (timer) clearInterval(timer)
})
</script>
