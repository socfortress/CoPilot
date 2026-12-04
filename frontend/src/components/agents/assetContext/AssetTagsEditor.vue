<template>
	<n-spin :show="removing !== null" size="small" content-class="flex flex-wrap items-center gap-2">
		<n-tag
			v-for="tag of tags"
			:key="tag.id"
			size="small"
			:closable="editable"
			:disabled="removing === tag.id"
			data-testid="asset-tag"
			@close="remove(tag)"
		>
			{{ tagText(tag) }}
		</n-tag>

		<span v-if="!tags.length && !editable" class="text-secondary">-</span>

		<template v-if="editable">
			<n-select
				v-if="adding"
				ref="selectRef"
				:value="null"
				:options="suggestionOptions"
				:loading="saving"
				:disabled="saving"
				filterable
				tag
				size="tiny"
				class="tag-input"
				placeholder="label, or key=value"
				data-testid="asset-tag-input"
				@update:value="add"
				@blur="adding = false"
			/>
			<n-button
				v-else
				size="tiny"
				type="primary"
				dashed
				:disabled="tags.length >= TAGS_MAX"
				data-testid="asset-tag-add"
				@click="open()"
			>
				<template #icon>
					<Icon :name="AddIcon" />
				</template>
				Add tag
			</n-button>
		</template>
	</n-spin>
</template>

<script setup lang="ts">
// An agent's tags (#1410): labels (PCI) or key=value pairs (env=prod), added and removed one at a time.
// Suggestions are the tags already in use on the agents the analyst can see.
import type { SelectInst } from "naive-ui"
import type { AssetContext, AssetTagOut } from "@/types/agents"
import type { ApiError } from "@/types/common"
import { NButton, NSelect, NSpin, NTag, useMessage } from "naive-ui"
import { computed, nextTick, ref, shallowRef } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { getApiErrorMessage } from "@/utils"
import { parseTag, tagProblem, TAGS_MAX, tagText } from "./assetContext"

const {
	agentId,
	tags,
	editable,
	suggestions = []
} = defineProps<{
	agentId: string
	tags: AssetTagOut[]
	editable?: boolean
	/** `key` or `key=value` texts in use elsewhere. */
	suggestions?: string[]
}>()

const emit = defineEmits<{
	(e: "changed", value: AssetContext): void
}>()

const AddIcon = "carbon:add"

const message = useMessage()
const selectRef = ref<SelectInst | null>(null)
const adding = shallowRef(false)
const saving = shallowRef(false)
const removing = shallowRef<number | null>(null)

const suggestionOptions = computed(() => {
	const onAgent = new Set(tags.map(tag => tagText(tag).toLowerCase()))
	return suggestions.filter(text => !onAgent.has(text.toLowerCase())).map(text => ({ label: text, value: text }))
})

async function open() {
	adding.value = true
	await nextTick()
	selectRef.value?.focusInput()
}

async function add(text: string | null) {
	const tag = parseTag(text ?? "")
	const problem = tagProblem(tag, tags)
	if (!tag || problem) {
		if (text?.trim()) message.warning(problem ?? "Type a label, or key=value")
		return
	}

	saving.value = true
	try {
		const res = await Api.agents.addAssetTag(agentId, tag)
		if (res.data.success) {
			emit("changed", res.data.asset_context)
			adding.value = false
		} else {
			message.warning(res.data.message || "Couldn't add the tag")
		}
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Couldn't add the tag")
	} finally {
		saving.value = false
	}
}

async function remove(tag: AssetTagOut) {
	removing.value = tag.id
	try {
		const res = await Api.agents.removeAssetTag(agentId, tag.id)
		if (res.data.success) {
			emit("changed", res.data.asset_context)
		} else {
			message.warning(res.data.message || "Couldn't remove the tag")
		}
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Couldn't remove the tag")
	} finally {
		removing.value = null
	}
}
</script>

<style lang="scss" scoped>
.tag-input {
	width: 200px;
}
</style>
