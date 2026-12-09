<template>
	<div class="flex flex-col gap-1.5" data-testid="asset-context-form">
		<div class="grid grid-cols-1 gap-x-4 gap-y-1.5 md:grid-cols-2">
			<n-form-item
				label="Role"
				:feedback="problems.role"
				:validation-status="problems.role ? 'error' : undefined"
				:show-feedback="!!problems.role"
			>
				<n-auto-complete
					v-model:value="draft.role"
					:options="roleOptions"
					:maxlength="ROLE_MAX"
					placeholder="e.g. Domain controller"
					clearable
					to="body"
					data-testid="asset-context-role"
				/>
			</n-form-item>
			<n-form-item
				label="Hosted services"
				:feedback="problems.services"
				:validation-status="problems.services ? 'error' : undefined"
				:show-feedback="!!problems.services"
			>
				<n-select
					v-model:value="draft.services"
					:options="serviceOptions"
					multiple
					filterable
					tag
					clearable
					placeholder="e.g. Active Directory, DNS"
					to="body"
					data-testid="asset-context-services"
				/>
			</n-form-item>
			<n-form-item
				label="Owner"
				:feedback="problems.owner"
				:validation-status="problems.owner ? 'error' : undefined"
				:show-feedback="!!problems.owner"
			>
				<n-auto-complete
					v-model:value="draft.owner"
					:options="ownerOptions"
					:maxlength="NAME_MAX"
					placeholder="e.g. IT Infrastructure"
					clearable
					to="body"
					data-testid="asset-context-owner"
				/>
			</n-form-item>
			<n-form-item
				label="Business unit"
				:feedback="problems.businessUnit"
				:validation-status="problems.businessUnit ? 'error' : undefined"
				:show-feedback="!!problems.businessUnit"
			>
				<n-auto-complete
					v-model:value="draft.businessUnit"
					:options="businessUnitOptions"
					:maxlength="NAME_MAX"
					placeholder="e.g. Finance"
					clearable
					to="body"
					data-testid="asset-context-business-unit"
				/>
			</n-form-item>
		</div>

		<n-form-item
			label="Notes"
			:feedback="problems.notes"
			:validation-status="problems.notes ? 'error' : undefined"
			:show-feedback="!!problems.notes"
		>
			<n-input
				v-model:value="draft.notes"
				type="textarea"
				:autosize="{ minRows: 2, maxRows: 8 }"
				:maxlength="NOTES_MAX"
				show-count
				placeholder="What an analyst should know about this asset. Shown with its alerts; never to the customer."
				data-testid="asset-context-notes"
			/>
		</n-form-item>

		<div class="flex flex-wrap items-center justify-end gap-2">
			<n-button :disabled="saving" @click="emit('close')">Cancel</n-button>
			<n-button
				type="primary"
				:loading="saving"
				:disabled="hasProblems"
				data-testid="asset-context-save"
				@click="save()"
			>
				Save
			</n-button>
		</div>
	</div>
</template>

<script setup lang="ts">
// Edits an agent's role, hosted services, owner, business unit and notes (#1410). The backend checks
// every value again; a 409 means someone else saved first, and the card reads the latest again.
import type { AssetContext, AssetContextOptions } from "@/types/agents"
import type { ApiError } from "@/types/common"
import { NAutoComplete, NButton, NFormItem, NInput, NSelect, useMessage } from "naive-ui"
import { computed, reactive, shallowRef } from "vue"
import Api from "@/api"
import { getApiErrorMessage } from "@/utils"
import {
	draftFrom,
	draftProblems,
	NAME_MAX,
	NOTES_MAX,
	payloadFrom,
	ROLE_MAX,
	ROLE_SUGGESTIONS,
	suggestionsFor
} from "./assetContext"

const { agentId, context, options } = defineProps<{
	agentId: string
	context: AssetContext
	options?: AssetContextOptions | null
}>()

const emit = defineEmits<{
	(e: "saved", value: AssetContext): void
	(e: "stale"): void
	(e: "close"): void
}>()

const message = useMessage()
const saving = shallowRef(false)
const draft = reactive(draftFrom(context))

const problems = computed(() => draftProblems(draft))
const hasProblems = computed(() => Object.keys(problems.value).length > 0)

const roleOptions = computed(() => suggestionsFor(draft.role, [...ROLE_SUGGESTIONS, ...(options?.roles ?? [])]))
const ownerOptions = computed(() => suggestionsFor(draft.owner, options?.owners ?? []))
const businessUnitOptions = computed(() => suggestionsFor(draft.businessUnit, options?.business_units ?? []))
const serviceOptions = computed(() =>
	[...new Set([...(options?.services ?? []), ...draft.services])].map(value => ({ label: value, value }))
)

async function save() {
	if (hasProblems.value) return
	saving.value = true
	try {
		const res = await Api.agents.saveAssetContext(agentId, payloadFrom(draft, context.version))
		if (res.data.success) {
			message.success("Asset context saved")
			emit("saved", res.data.asset_context)
		} else {
			message.warning(res.data.message || "Couldn't save the asset context")
		}
	} catch (err) {
		const text = getApiErrorMessage(err as ApiError) || "Couldn't save the asset context"
		if ((err as ApiError).response?.status === 409) {
			// Saving again can't work: the card has to show the latest version first.
			message.warning(text, { duration: 8000 })
			emit("stale")
			return
		}
		message.error(text, { duration: 8000 })
	} finally {
		saving.value = false
	}
}
</script>
