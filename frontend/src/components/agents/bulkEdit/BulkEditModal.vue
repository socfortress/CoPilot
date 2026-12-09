<template>
	<n-modal
		v-model:show="show"
		preset="card"
		segmented
		:bordered="false"
		:closable="!saving"
		:mask-closable="false"
		:close-on-esc="false"
		:style="{ width: 'min(760px, calc(100vw - 32px))' }"
		data-testid="bulk-edit"
	>
		<template #header>
			<div class="flex min-w-0 flex-col gap-0.5">
				<span class="truncate">Edit {{ agentsText(agents.length) }}</span>
				<span class="text-secondary truncate text-xs font-normal">{{ customersText }}</span>
			</div>
		</template>

		<n-spin :show="loading || saving">
			<!-- 1. the changes -->
			<div v-if="!reviewed" class="flex flex-col gap-4" data-testid="bulk-edit-changes">
				<SelectedAgents :agents @remove="emit('remove', $event)" />

				<p class="text-secondary m-0 text-sm">What you leave alone stays as it is on each agent.</p>

				<n-alert v-if="!oneCustomer" type="info" :show-icon="false" data-testid="bulk-edit-customers">
					These agents belong to several customers, so only their criticality and tags can be edited together.
					Role, services, owner and business unit are shown in the Customer Portal: edit those one customer at
					a time.
				</n-alert>

				<div class="grid grid-cols-1 gap-x-4 gap-y-3 md:grid-cols-2">
					<n-form-item label="Criticality" :show-feedback="false" :class="{ 'md:col-span-2': !oneCustomer }">
						<n-select
							v-model:value="draft.criticality"
							:options="CRITICALITY_CHOICES"
							:render-label
							data-testid="bulk-edit-criticality"
						/>
					</n-form-item>

					<template v-if="oneCustomer">
						<n-form-item
							v-for="{ key, label, max } of TEXT_FIELDS"
							:key
							:label
							:feedback="problems[key]"
							:validation-status="problems[key] ? 'error' : undefined"
							:show-feedback="!!problems[key]"
						>
							<div class="flex w-full items-center gap-3">
								<n-auto-complete
									v-model:value="draft.texts[key].text"
									:options="suggestionsFor(draft.texts[key].text, inUse[key])"
									:maxlength="max"
									:disabled="draft.texts[key].clear"
									:placeholder="draft.texts[key].clear ? 'Will be cleared' : 'No change'"
									clearable
									to="body"
									:data-testid="`bulk-edit-${key}`"
								/>
								<n-checkbox
									v-model:checked="draft.texts[key].clear"
									class="shrink-0"
									:data-testid="`bulk-edit-${key}-clear`"
									@update:checked="draft.texts[key].text = ''"
								>
									Clear
								</n-checkbox>
							</div>
						</n-form-item>
					</template>

					<n-form-item
						v-for="{ key, label, options: choices, typed } of lists"
						:key
						:label
						:feedback="problems[key]"
						:validation-status="problems[key] ? 'error' : undefined"
						:show-feedback="!!problems[key]"
					>
						<n-select
							v-model:value="draft[key]"
							:options="choices"
							:tag="!!typed"
							:disabled="!typed && !choices.length"
							:placeholder="typed || (choices.length ? 'No change' : 'None on these agents')"
							multiple
							filterable
							clearable
							:data-testid="`bulk-edit-${key}`"
						/>
					</n-form-item>
				</div>
			</div>

			<!-- 2. what they do -->
			<div v-else class="flex flex-col gap-4" data-testid="bulk-edit-review">
				<p class="text-default m-0" data-testid="bulk-edit-changing">
					{{
						reviewed.review.changing
							? `${reviewed.review.changing.toLocaleString()} of ${agentsText(reviewed.review.agents)} will change.`
							: "Nothing would change."
					}}
				</p>

				<dl class="border-default divide-border m-0 divide-y rounded-lg border">
					<div
						v-for="row of reviewRows(reviewed.review)"
						:key="row.key"
						class="grid grid-cols-1 gap-x-4 gap-y-1 px-4 py-2.5 sm:grid-cols-[2fr_3fr]"
						data-testid="bulk-edit-row"
					>
						<dt class="flex min-w-0 flex-col font-normal">
							<span class="text-secondary text-xs">{{ row.label }}</span>
							<CriticalityTag
								v-if="row.criticality !== undefined"
								:criticality="row.criticality"
								size="medium"
							/>
							<bdi v-else class="text-default break-words">{{ row.value }}</bdi>
						</dt>
						<dd class="m-0 flex min-w-0 flex-col text-sm">
							<span v-for="line of row.lines" :key="line" class="break-words">{{ line }}</span>
						</dd>
					</div>
				</dl>

				<n-alert v-if="reviewed.review.lowered_total" type="warning" data-testid="bulk-edit-lowered">
					{{ loweredWarning(reviewed.review) }}
				</n-alert>

				<div
					v-if="reviewed.review.left_out.length"
					class="flex flex-col gap-2"
					data-testid="bulk-edit-left-out"
				>
					<span>{{ agentsText(reviewed.review.left_out.length) }} left out:</span>
					<n-scrollbar class="border-default max-h-40 rounded-lg border">
						<ul class="m-0 flex list-none flex-col gap-1 px-4 py-2.5 text-sm">
							<li
								v-for="(agent, index) of reviewed.review.left_out"
								:key="index"
								class="flex flex-wrap gap-x-3"
							>
								<bdi>{{ agent.hostname ?? agent.agent_id }}</bdi>
								<span class="text-secondary">{{ agent.message }}</span>
							</li>
						</ul>
					</n-scrollbar>
				</div>

				<div v-if="reviewed.review.fields.length" class="flex items-center gap-3">
					<n-switch
						v-model:value="onlyMissing"
						:disabled="loading || saving"
						aria-labelledby="bulk-edit-only-missing"
						data-testid="bulk-edit-only-missing"
						@update:value="loadReview()"
					/>
					<span class="flex flex-col">
						<span id="bulk-edit-only-missing" class="text-default text-sm">
							Only fill in what's missing
						</span>
						<span class="text-secondary text-xs">
							Keeps the criticality, role, owner and business unit an agent already has.
						</span>
					</span>
				</div>
			</div>
		</n-spin>

		<template #footer>
			<div v-if="!reviewed" class="flex items-center justify-end gap-2">
				<n-button @click="show = false">Cancel</n-button>
				<n-button
					type="primary"
					:loading
					:disabled="!changes || hasProblems"
					data-testid="bulk-edit-next"
					@click="loadReview()"
				>
					Review changes
				</n-button>
			</div>
			<div v-else class="flex items-center justify-between gap-2">
				<n-button :disabled="saving" data-testid="bulk-edit-back" @click="back()">Back</n-button>
				<n-button
					type="primary"
					:loading="saving"
					:disabled="loading || !reviewed.review.changing"
					data-testid="bulk-edit-apply"
					@click="apply()"
				>
					Update {{ agentsText(reviewed.review.changing) }}
				</n-button>
			</div>
		</template>
	</n-modal>
</template>

<script setup lang="ts">
// Edits the criticality and asset context of every selected agent (#1430), in two steps: choose the
// changes, then review what they do before anything is written. The backend does the counting, and
// refuses (409) when one of the agents changed since: the dialog then shows a new review.
import type { SelectOption } from "naive-ui"
import type { TextField } from "./bulkEdit"
import type { Agent, AssetContextOptions, AssetContextSummary, BulkEditRequest, BulkEditReview } from "@/types/agents"
import type { ApiError } from "@/types/common"
import axios from "axios"
import {
	NAlert,
	NAutoComplete,
	NButton,
	NCheckbox,
	NFormItem,
	NModal,
	NScrollbar,
	NSelect,
	NSpin,
	NSwitch,
	useMessage
} from "naive-ui"
import { computed, onBeforeUnmount, ref, shallowRef, watch } from "vue"
import Api from "@/api"
import { getApiErrorMessage } from "@/utils"
import { ROLE_SUGGESTIONS, suggestionsFor, summariesByAgent, tagFilterOptions } from "../assetContext/assetContext"
import CriticalityTag from "../assetContext/CriticalityTag.vue"
import { renderCriticality } from "../assetContext/renderCriticality"
import SelectedAgents from "../SelectedAgents.vue"
import {
	agentsText,
	changesFrom,
	CRITICALITY_CHOICES,
	customersOf,
	draftProblems,
	emptyDraft,
	itemsInUse,
	loweredWarning,
	NO_CHANGE,
	reviewRows,
	TEXT_FIELDS
} from "./bulkEdit"

const { agents } = defineProps<{ agents: Agent[] }>()

const emit = defineEmits<{
	(e: "remove", value: Agent): void
	(e: "updated"): void
}>()

const show = defineModel<boolean>("show", { default: false })

const message = useMessage()
const draft = ref(emptyDraft())
const onlyMissing = ref(false)
const options = shallowRef<AssetContextOptions | null>(null)
const summaries = shallowRef(new Map<string, AssetContextSummary>())
/** The review on screen, with the request it answers: exactly that is applied. */
const reviewed = shallowRef<{ request: BulkEditRequest; review: BulkEditReview } | null>(null)
const loading = shallowRef(false)
const saving = shallowRef(false)
let controller: AbortController | null = null

const customers = computed(() => customersOf(agents))
const oneCustomer = computed(() => customers.value.length <= 1)
const customersText = computed(() => {
	if (customers.value.length > 3) return `${customers.value.length} customers`
	return customers.value.join(", ") || "No customer"
})

const changes = computed(() => changesFrom(draft.value, oneCustomer.value))
const problems = computed(() => draftProblems(draft.value))
const hasProblems = computed(() => Object.keys(problems.value).length > 0)

/** What is in use on these customers' agents, as suggestions. */
const inUse = computed<Record<TextField, string[]>>(() => ({
	role: [...ROLE_SUGGESTIONS, ...(options.value?.roles ?? [])],
	owner: options.value?.owners ?? [],
	business_unit: options.value?.business_units ?? []
}))

interface ItemList {
	key: "addServices" | "removeServices" | "addTags" | "removeTags"
	label: string
	options: SelectOption[]
	/** The hint of a list that also takes what is typed; the others only offer what the agents hold. */
	typed?: string
}

const lists = computed(() => {
	const held = itemsInUse(agents, summaries.value)
	const services: ItemList[] = [
		{
			key: "addServices",
			label: "Add services",
			options: (options.value?.services ?? []).map(value => ({ label: value, value })),
			typed: "e.g. Print Spooler, then Enter"
		},
		{ key: "removeServices", label: "Remove services", options: held.services }
	]
	const tags: ItemList[] = [
		{
			key: "addTags",
			label: "Add tags",
			options: tagFilterOptions(options.value?.tags ?? []),
			typed: "label or key=value, then Enter"
		},
		{ key: "removeTags", label: "Remove tags", options: held.tags }
	]
	return oneCustomer.value ? [...services, ...tags] : tags
})

function renderLabel(option: SelectOption) {
	return option.value === NO_CHANGE ? "No change" : renderCriticality(option)
}

/** The choices the fields offer: only extras, so a failure leaves them out. */
function loadChoices() {
	Api.agents
		.getAssetContextOptions(customers.value)
		.then(res => {
			options.value = res.data
		})
		.catch(() => {})

	Api.agents
		.getAssetContextSummaries(customers.value)
		.then(res => {
			summaries.value = summariesByAgent(res.data.summaries || [])
		})
		.catch(() => {})
}

async function loadReview() {
	if (!changes.value) return
	controller?.abort()
	const current = new AbortController()
	controller = current
	const request: BulkEditRequest = {
		agents: agents.map(({ agent_id, customer_code, hostname }) => ({ agent_id, customer_code, hostname })),
		changes: changes.value,
		only_missing: onlyMissing.value
	}
	loading.value = true
	try {
		const res = await Api.agents.previewBulkEdit(request, current.signal)
		reviewed.value = { request, review: res.data.review }
	} catch (err) {
		if (axios.isCancel(err)) return
		// What is on screen no longer answers what was asked for.
		reviewed.value = null
		message.error(getApiErrorMessage(err as ApiError) || "Couldn't review the changes", { duration: 8000 })
	} finally {
		if (controller === current) loading.value = false
	}
}

function back() {
	controller?.abort()
	reviewed.value = null
}

async function apply() {
	if (!reviewed.value) return
	saving.value = true
	try {
		const { request, review } = reviewed.value
		const res = await Api.agents.bulkEdit({ ...request, review: review.review })
		message.success(`${agentsText(res.data.updated)} updated`)
		show.value = false
		emit("updated")
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Couldn't update the agents", { duration: 10000 })
		if ((err as ApiError).response?.status === 409) await loadReview()
	} finally {
		saving.value = false
	}
}

watch(show, open => {
	controller?.abort()
	if (!open) return
	draft.value = emptyDraft()
	onlyMissing.value = false
	reviewed.value = null
	loadChoices()
})

// The last agent taken out of the selection leaves nothing to edit.
watch(
	() => agents.length,
	count => {
		if (!count) show.value = false
	}
)

onBeforeUnmount(() => controller?.abort())
</script>
