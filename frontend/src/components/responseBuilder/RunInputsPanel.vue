<template>
	<section class="rb-run-inputs">
		<!-- PB-10: the alert's indicators the server dropped as run inputs (a count only: their values never arrive) -->
		<p v-if="droppedText" class="rb-ri-note" data-test="ri-dropped-iocs">{{ droppedText }}</p>

		<p class="rb-ri-hint">The entities your blocks read from: pre-filled from the alert, or typed here.</p>

		<div class="rbc-fld rb-field" data-run-input="customer">
			<label :id="CUSTOMER_LABEL_ID" class="rbc-lb" :for="CUSTOMER_INPUT_ID"><Icon name="carbon:enterprise" :size="12" />Customer code</label>
			<!-- RB-23: picked from the caller's customers (list only: a launch refuses a customer they aren't assigned) -->
			<!-- the chosen "Name (code)" wraps in the trigger (rb-wrap-trigger, tokens.scss), never cut -->
			<n-select
				v-select-label="{ labelledby: CUSTOMER_LABEL_ID, expanded: customerMenuOpen }"
				v-bind="WIDE_SELECT"
				size="small"
				filterable
				clearable
				class="rb-wrap-trigger"
				data-test="ri-customer"
				:value="customerCode || null"
				:options="customerOptions"
				:disabled="customerLocked"
				:loading="customersLoading"
				:placeholder="customerLocked ? '' : 'Pick a customer'"
				:input-props="{ id: CUSTOMER_INPUT_ID, 'aria-labelledby': CUSTOMER_LABEL_ID }"
				@update:value="onCustomer"
				@update:show="customerMenuOpen = $event"
			>
				<template #empty>
					<span class="rb-ri-empty" data-test="ri-customer-menu-empty">{{ customersLoading ? CUSTOMERS_LOADING_TEXT : NO_CUSTOMERS_TEXT }}</span>
				</template>
			</n-select>
			<span v-if="customerLocked" class="rb-field-help">
				<Icon name="carbon:locked" :size="11" /> locked to the alert's customer
			</span>
			<span v-else-if="customersLoading && !customerOptions.length" class="rb-field-help" role="status" data-test="ri-customer-loading">
				{{ CUSTOMERS_LOADING_TEXT }}
			</span>
			<span v-else-if="noCustomers" class="rb-field-help rb-ri-none" role="status" data-test="ri-customer-none">
				<span>{{ NO_CUSTOMERS_TEXT }}</span>
				<button type="button" class="rbc-link rb-ri-retry" data-test="ri-customer-retry" @click="onRetryCustomers">Retry</button>
			</span>
		</div>

		<div v-for="ent in ENTITY_TYPES" :key="ent.key" class="rbc-fld rb-field">
			<label class="rbc-lb" :for="entityInputId(ent.key)"><Icon :name="ent.icon" :size="12" />{{ ent.label }}</label>
			<!-- a hash, URL or domain can be long: an autosize textarea shows the whole value, never a side-scrolling line -->
			<n-input
				v-if="AUTOSIZE_ENTITIES.has(ent.key)"
				v-model:value="entities[ent.key]"
				type="textarea"
				size="small"
				:autosize="{ minRows: 1 }"
				:maxlength="entityValueMax"
				:placeholder="ent.placeholder"
				:input-props="{ id: entityInputId(ent.key) }"
			/>
			<n-input
				v-else
				v-model:value="entities[ent.key]"
				size="small"
				:maxlength="entityValueMax"
				:placeholder="ent.placeholder"
				:input-props="{ id: entityInputId(ent.key) }"
			/>
			<div v-if="candidatesFor(ent.key).length" class="rb-chips">
				<button
					v-for="c in candidatesFor(ent.key)"
					:key="c.value"
					type="button"
					class="rb-chip"
					:class="{ active: entities[ent.key] === c.value }"
					:aria-pressed="entities[ent.key] === c.value ? 'true' : 'false'"
					:title="`from ${c.source}`"
					@click="entities[ent.key] = c.value"
				>
					<span class="rb-chip-val">{{ visibleText(c.value) }}</span>
					<span class="rb-chip-src">{{ c.source }}</span>
				</button>
			</div>
			<!-- PB-8: why the server that received the alert's log isn't offered as its host -->
			<p v-if="ent.key === 'host' && collectorText" class="rb-field-help" data-test="ri-collector-note">
				{{ collectorText }}
			</p>
		</div>
	</section>
</template>

<script setup lang="ts">
// The run-inputs editor (D10, SOAR_BUILDER_DESIGN.md section 5.5): the customer (locked to the alert's) and the
// entities the blocks read from, each with the candidate values pre-filled from the alert and correlation. The Run
// pane opens it from "Runs on" (Change), under the alert's card: the card names the alert, and the alert number with
// Load and Clear alert sit above this editor (DebuggerPanel's `run` half). RB-23: the customer is picked from the
// caller's customers (useBuilder's runCustomerOptions); RB-20: every label names its control, the chips say which
// value is chosen (aria-pressed), with ids unique per panel.
import { NInput, NSelect } from "naive-ui"
import { computed, onMounted, ref, useId } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { collectorNote, droppedIocsNote } from "./alertAssets"
import { DEFAULT_FIELD_LIMITS } from "./playbookLimits"
import { vSelectLabel } from "./selectLabel"
import { WIDE_SELECT } from "./selectMenu"
import { visibleText } from "./untrustedText"

// Entity values that can run long (a SHA-256, a URL, a domain): shown in an autosize textarea so the whole
// value is readable without a side-scrolling single line (SOAR_BUILDER_DESIGN.md item 4).
const AUTOSIZE_ENTITIES = new Set(["hash", "url", "domain"])

const {
	alertSummary,
	alertCollectors,
	customerCode,
	customerLocked,
	ENTITY_TYPES,
	entities,
	candidatesFor,
	runCustomerOptions,
	loadScopeCustomers,
	reloadScopeCustomers,
	scopeCustomersLoading,
	scopeCustomersLoaded,
	cat
} = useBuilderContext()

/** PB-8: why the alert's collector (the server that received its log) isn't offered as the host; none with a partial context. */
const collectorText = computed(() => collectorNote((alertCollectors?.value ?? []).map(visibleText)))

/** PB-10: how many of the alert's indicators the server dropped as run inputs, said under the alert. */
const droppedText = computed(() => droppedIocsNote(alertSummary?.value?.dropped_iocs))

/** RB-27D: the longest entity value a launch may carry (the server's limit, served on /node-types). */
const entityValueMax = computed(() => (cat?.fieldLimits?.value ?? DEFAULT_FIELD_LIMITS).entity_value_max)

/** RB-23: said while the caller's customers are read. */
const CUSTOMERS_LOADING_TEXT = "Loading your customers"
/** RB-23: said when the list answered empty (useCustomerOptions doesn't tell a failure from no customer). */
const NO_CUSTOMERS_TEXT = "No customer to pick: none is assigned to you, or your customers couldn't be loaded"

const uid = useId()
const CUSTOMER_INPUT_ID = `rb-ri-customer-${uid}`
const CUSTOMER_LABEL_ID = `rb-ri-customer-label-${uid}`
function entityInputId(key: string): string {
	return `rb-ri-${key}-${uid}`
}

// optional reads: a partial context (a spec's) may lack them
const customerOptions = computed(() => runCustomerOptions?.value ?? [])
const customersLoading = computed(() => scopeCustomersLoading?.value === true)
// the list answered and holds nothing (no code in play either): say so beside the select, with a way to ask again
const noCustomers = computed(() => !customersLoading.value && scopeCustomersLoaded?.value === true && !customerOptions.value.length)
const customerMenuOpen = ref(false)
onMounted(() => loadScopeCustomers?.())

function onRetryCustomers() {
	reloadScopeCustomers?.()
}

function onCustomer(v: string | null) {
	customerCode.value = v ?? ""
}
</script>

<style scoped lang="scss">
.rb-run-inputs {
	display: flex; flex-direction: column; gap: 10px; min-width: 0;
	/* the Console's 13px in the fields (naive's small size is 14px) */
	:deep(.n-input), :deep(.n-base-selection) { --n-font-size: 13px !important; }
}
.rb-ri-hint, .rb-ri-note { margin: 0; font-size: 11px; line-height: 1.4; color: var(--rb-fg-2); overflow-wrap: anywhere; }

.rb-field {
	gap: 4px;
	label { display: flex; align-items: center; gap: 4px; min-width: 0; overflow-wrap: anywhere; }
	.rb-field-help {
		display: flex; align-items: flex-start; flex-wrap: wrap; gap: 3px; min-width: 0; margin: 0; overflow-wrap: anywhere;
		font-size: 11px; line-height: 1.4; color: var(--rb-fg-2);
	}
}
.rb-ri-retry { font-size: 11px; font-weight: 600; }
.rb-ri-empty { display: block; padding: 8px 12px; font-size: 12px; color: var(--rb-fg-2); overflow-wrap: anywhere; }
.rb-chips { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 2px; }
.rb-chip {
	display: inline-flex; align-items: center; flex-wrap: wrap; gap: 5px; max-width: 100%; min-width: 0;
	padding: 2px 8px; border: 1px solid var(--rb-line); border-radius: var(--rb-rs); cursor: pointer; text-align: left;
	background: var(--rb-surface); font-size: 11px; color: var(--rb-fg); transition: border-color 0.12s;
	.rb-chip-val { min-width: 0; overflow-wrap: anywhere; font-family: var(--rb-mono); }
	.rb-chip-src { font-size: 11px; color: var(--rb-fg-2); }
	&:hover { border-color: var(--primary-color); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
	&.active {
		border-color: var(--primary-color); background: color-mix(in srgb, var(--primary-color) 12%, var(--rb-surface));
		.rb-chip-src { color: var(--rb-ink-primary); }
	}
}
</style>
