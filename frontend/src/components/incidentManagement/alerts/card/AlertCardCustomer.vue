<template>
	<n-popover
		v-if="customerCode"
		v-model:show="show"
		trigger="click"
		placement="bottom-start"
		to="body"
		:show-arrow="false"
		:style="{ padding: 0 }"
	>
		<template #trigger>
			<AlertCardField label="Customer" :open="show" data-testid="alert-card-customer">
				<span class="text-primary min-w-0 truncate font-mono text-[12.5px]">{{ customerCode }}</span>
			</AlertCardField>
		</template>

		<AlertCardPanel title="Customer" width="300px" max-height="none">
			<div class="flex flex-col gap-3 px-3.5 py-3.5" data-testid="alert-card-customer-panel">
				<div class="flex items-center gap-3">
					<n-avatar
						round
						:size="40"
						:src="customer?.logo_file || fallbackAvatar"
						:fallback-src="fallbackAvatar"
					/>
					<div class="flex min-w-0 flex-col gap-0.5">
						<span class="text-default truncate text-[15px] font-semibold">
							{{ customer?.customer_name || customerCode }}
						</span>
						<span class="text-secondary font-mono text-xs">#{{ customerCode }}</span>
					</div>
				</div>

				<n-skeleton v-if="loading && !customer" text :repeat="3" />
				<template v-else-if="customer">
					<div
						v-if="customer.customer_type || customer.is_provisioned !== undefined"
						class="flex flex-wrap gap-1.5"
					>
						<span v-if="customer.customer_type" class="customer-tag">{{ customer.customer_type }}</span>
						<span v-if="customer.is_provisioned !== undefined" class="customer-tag">
							<span
								class="size-1.5 rounded-full"
								:class="customer.is_provisioned ? 'bg-success' : 'bg-current'"
							/>
							{{ customer.is_provisioned ? "Provisioned" : "Not provisioned" }}
						</span>
					</div>

					<div v-if="details.length" class="customer-details">
						<div v-for="row of details" :key="row.key" class="customer-detail" :title="row.label">
							<Icon :name="row.icon" :size="14" class="customer-detail-icon" />
							<span class="truncate" :class="{ 'font-mono text-xs': row.mono }">{{ row.value }}</span>
						</div>
					</div>
				</template>
				<span v-else-if="failure" class="text-secondary text-xs">{{ failure }}</span>
			</div>

			<template #footer>
				<div class="flex items-center gap-2">
					<n-button
						v-if="list === 'alerts' || filterByCustomer"
						quaternary
						size="tiny"
						:data-testid="`alert-card-customer-${list}`"
						@click="showList()"
					>
						<template #icon>
							<Icon :name="FilterIcon" />
						</template>
						{{ list === "alerts" ? "Alerts" : "Cases" }} of {{ customerCode }}
					</n-button>
					<span class="grow" />
					<EntityDetailsButton
						size="tiny"
						:route="routeCustomer({ code: customerCode })"
						@view="openCustomer()"
					/>
				</div>
			</template>
		</AlertCardPanel>
	</n-popover>
	<AlertCardField v-else label="Customer" :interactive="false">
		<span class="text-secondary">n/d</span>
	</AlertCardField>

	<CustomerDetailsModal
		v-model:show="showCustomer"
		:customer-code="customerCode ?? null"
		:title="customer?.customer_name || customerCode || undefined"
	/>
</template>

<script setup lang="ts">
// The Customer cell of the alert and case cards: the code; a click opens the customer's contact card (logo
// or initials, type, provisioning, contact, phone, place), a shortcut to the alerts (or cases) of that customer and the same
// View (modal) / open-page pair as the card.
import type { ApiError } from "@/types/common"
import type { Customer } from "@/types/customers"
import { NAvatar, NButton, NPopover, NSkeleton } from "naive-ui"
import { computed, defineAsyncComponent, inject, ref, watch } from "vue"
import { useRouter } from "vue-router"
import EntityDetailsButton from "@/components/common/EntityDetailsButton.vue"
import Icon from "@/components/common/Icon.vue"
import { useNavigation } from "@/composables/useNavigation"
import { getApiErrorMessage, getAvatar, getNameInitials } from "@/utils"
import AlertCardField from "./AlertCardField.vue"
import AlertCardPanel from "./AlertCardPanel.vue"
import { ALERTS_FILTER_BY_CUSTOMER, CASES_FILTER_BY_CUSTOMER, readCustomer } from "./customer"

// `list` is the list the card sits in: its shortcut filters that list by the customer.
const { customerCode, list = "alerts" } = defineProps<{
	customerCode: string | null | undefined
	list?: "alerts" | "cases"
}>()

const CustomerDetailsModal = defineAsyncComponent(() => import("@/components/customers/CustomerDetailsModal.vue"))

const FilterIcon = "carbon:filter"
const ContactIcon = "carbon:user"
const PhoneIcon = "carbon:phone"
const PlaceIcon = "carbon:location"

const { routeCustomer } = useNavigation()
const router = useRouter()
// The list filters itself in place; anywhere else the alerts shortcut opens the alerts list filtered (the
// cases list reads no filter from its URL, so a case card away from it offers no shortcut).
const filterByCustomer = inject<((code: string) => void) | null>(
	list === "alerts" ? ALERTS_FILTER_BY_CUSTOMER : CASES_FILTER_BY_CUSTOMER,
	null
)
const show = ref(false)
const showCustomer = ref(false)
const customer = ref<Customer | null>(null)
const loading = ref(false)
const failure = ref<string | null>(null)

const fallbackAvatar = computed(() => {
	const initials = getNameInitials(customer.value?.customer_name || customerCode || "")
	return getAvatar({ seed: initials, text: initials })
})

/** Only the rows the record fills: a customer with no contact shows none rather than empty labels. */
const details = computed(() => {
	const c = customer.value
	if (!c) return []
	const contact = [c.contact_first_name, c.contact_last_name].filter(Boolean).join(" ")
	const place = [c.city, c.country].filter(Boolean).join(", ")
	return [
		{ key: "contact", label: "Contact", icon: ContactIcon, value: contact, mono: false },
		{ key: "phone", label: "Phone", icon: PhoneIcon, value: c.phone, mono: true },
		{ key: "place", label: "Location", icon: PlaceIcon, value: place, mono: false }
	].filter(row => !!row.value?.trim())
})

async function load(code: string) {
	loading.value = true
	failure.value = null
	try {
		customer.value = await readCustomer(code)
	} catch (err) {
		failure.value = getApiErrorMessage(err as ApiError) || "Couldn't read the customer"
	} finally {
		loading.value = false
	}
}

function showList() {
	if (!customerCode) return
	show.value = false
	if (filterByCustomer) {
		filterByCustomer(customerCode)
	} else if (list === "alerts") {
		router.push({ name: "IncidentManagement-Alerts", query: { customerCode } })
	}
}

function openCustomer() {
	show.value = false
	showCustomer.value = true
}

watch(show, open => {
	if (open && customerCode && customer.value?.customer_code !== customerCode) load(customerCode)
})
</script>

<style lang="scss" scoped>
.customer-tag {
	display: inline-flex;
	align-items: center;
	gap: 5px;
	height: 20px;
	padding: 0 7px;
	border: 1px solid var(--border-color);
	border-radius: var(--border-radius-small);
	font-family: var(--font-family-mono);
	font-size: 11px;
	color: var(--fg-secondary-color);
}

.customer-details {
	display: flex;
	flex-direction: column;
	gap: 8px;
	padding-top: 12px;
	border-top: 1px solid var(--border-color);

	.customer-detail {
		display: grid;
		grid-template-columns: 14px minmax(0, 1fr);
		align-items: center;
		gap: 10px;
		font-size: 12.5px;
		color: var(--fg-default-color);
	}

	.customer-detail-icon {
		color: var(--fg-secondary-color);
	}
}
</style>
