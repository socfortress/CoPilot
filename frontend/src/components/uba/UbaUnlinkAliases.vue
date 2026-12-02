<template>
	<n-button size="tiny" quaternary @click="open">{{ label }}</n-button>
	<n-modal
		v-model:show="visible"
		preset="card"
		title="Correct account links"
		style="width: min(32rem, 94vw)"
		:mask-closable="!saving"
		:closable="!saving"
		:close-on-esc="!saving"
	>
		<div class="flex flex-col gap-4">
			<p class="m-0">
				Select the aliases to remove from
				<strong>{{ ownerName || ownerId }}</strong>
				for future events. Earlier findings and risk history keep their recorded owner.
			</p>
			<n-form-item label="Aliases" :show-feedback="false">
				<n-select
					v-model:value="selected"
					multiple
					filterable
					:loading
					:options="aliases"
					placeholder="Choose one or more aliases"
				/>
			</n-form-item>
			<n-form-item label="Destination" :show-feedback="false">
				<n-select v-model:value="mode" :options="modes" />
			</n-form-item>
			<n-select
				v-if="mode === 'existing'"
				v-model:value="target"
				filterable
				remote
				clearable
				:options="matches"
				:loading="searching"
				placeholder="Search accounts by name or alias"
				aria-label="Destination account"
				@search="search"
			/>
			<p v-if="error" role="alert" class="text-error m-0">{{ error }}</p>
			<div class="flex justify-end gap-2">
				<n-button :disabled="saving" @click="visible = false">Cancel</n-button>
				<n-button
					type="primary"
					:loading="saving"
					:disabled="loading || !selected.length || (mode === 'existing' && !target)"
					@click="save"
				>
					{{ mode === "new" ? "Unlink" : "Move aliases" }}
				</n-button>
			</div>
		</div>
	</n-modal>
</template>

<script setup lang="ts">
import type { ApiError } from "@/types/common"
import { NButton, NFormItem, NModal, NSelect, useMessage } from "naive-ui"
import { ref, watch } from "vue"
import Api from "@/api"
import { getApiErrorMessage } from "@/utils"
import { identityLabel } from "./utils"

const props = defineProps<{
	customerCode: string
	ownerId: string
	ownerName?: string | null
	initialIds?: string[] | null
	label: string
}>()
const emit = defineEmits<{ queued: [] }>()
const modes = [
	{ value: "new", label: "Separate account" },
	{ value: "existing", label: "Another existing account" }
]
const visible = ref(false)
const selected = ref<string[]>([])
const mode = ref("new")
const target = ref<string | null>(null)
const aliases = ref<{ value: string; label: string }[]>([])
const matches = ref<{ value: string; label: string }[]>([])
const loading = ref(false)
const saving = ref(false)
const searching = ref(false)
const error = ref("")
const message = useMessage()
let dialogRequest = 0
let searchRequest = 0
watch(
	() => [props.customerCode, props.ownerId],
	() => {
		visible.value = false
		dialogRequest++
		searchRequest++
		saving.value = false
	}
)

async function open() {
	const request = ++dialogRequest
	searchRequest++
	visible.value = true
	selected.value = []
	aliases.value = []
	mode.value = "new"
	target.value = null
	matches.value = []
	searching.value = false
	error.value = ""
	loading.value = true
	try {
		const { data } = await Api.uba.getEntity(props.customerCode, props.ownerId)
		if (request !== dialogRequest) return
		aliases.value = (data.identity?.aliases || []).flatMap(a =>
			a.id ? [{ value: a.id, label: `${a.type} · ${a.value}` }] : []
		)
		selected.value = aliases.value.filter(a => props.initialIds?.includes(a.value)).map(a => a.value)
		if (!aliases.value.length) error.value = "This account has no editable aliases."
		else if (props.initialIds?.length && selected.value.length !== props.initialIds.length)
			error.value = "Some aliases have moved. Review the current list."
	} catch (err) {
		if (request === dialogRequest)
			error.value = getApiErrorMessage(err as ApiError) || "Could not load the current aliases."
	} finally {
		if (request === dialogRequest) loading.value = false
	}
}

async function search(q: string) {
	const request = ++searchRequest
	matches.value = []
	searching.value = false
	if (q.trim().length < 2) return
	searching.value = true
	try {
		const { data } = await Api.uba.searchIdentities(props.customerCode, q.trim())
		if (request === searchRequest) {
			matches.value = data.identities
				.filter(i => i.id !== props.ownerId)
				.map(i => ({ label: identityLabel(i), value: i.id }))
		}
	} catch (err) {
		if (request === searchRequest) error.value = getApiErrorMessage(err as ApiError) || "Account search failed."
	} finally {
		if (request === searchRequest) searching.value = false
	}
}

async function save() {
	if (saving.value || !selected.value.length || (mode.value === "existing" && !target.value)) return
	const request = dialogRequest
	saving.value = true
	error.value = ""
	try {
		await Api.uba.unlinkAliases(
			props.customerCode,
			props.ownerId,
			selected.value,
			mode.value === "existing" ? target.value : null
		)
		if (request !== dialogRequest) return
		visible.value = false
		message.success("Correction queued. Track it in Directory → Identity review.")
		emit("queued")
	} catch (err) {
		if (request === dialogRequest)
			error.value = getApiErrorMessage(err as ApiError) || "Could not queue the correction."
	} finally {
		if (request === dialogRequest) saving.value = false
	}
}
</script>
