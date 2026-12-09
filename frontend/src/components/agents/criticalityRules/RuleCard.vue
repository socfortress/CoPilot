<template>
	<CardEntity hoverable embedded footer-box-class="items-center!" data-testid="criticality-rule">
		<template #headerMain>
			<span class="text-default font-sans text-base font-medium break-words">{{ rule.name }}</span>
		</template>
		<template #headerExtra>
			<!-- Shows what is stored: it moves once the change has been reviewed and made. -->
			<n-switch
				:value="rule.enabled"
				size="small"
				:aria-label="rule.name"
				data-testid="rule-switch"
				@update:value="emit('change', 'switch')"
			/>
		</template>

		<RuleConditions :rule />

		<template #footerMain>
			<div class="flex flex-wrap gap-x-4 gap-y-1">
				<span data-testid="rule-count">{{ countText(rule) }}</span>
				<span v-if="rule.updated_by && rule.updated_at" class="text-secondary" data-testid="rule-updated">
					Changed {{ formatDate(rule.updated_at, dFormats.datetime) }} by {{ rule.updated_by }}
				</span>
			</div>
		</template>
		<template #footerExtra>
			<div class="flex items-center justify-end gap-2">
				<n-button size="tiny" quaternary data-testid="rule-edit" @click="emit('change', 'edit')">
					<template #icon>
						<Icon :name="EditIcon" :size="14" />
					</template>
					Edit
				</n-button>
				<n-button size="tiny" quaternary data-testid="rule-delete" @click="emit('change', 'delete')">
					<template #icon>
						<Icon :name="DeleteIcon" :size="14" />
					</template>
					Delete
				</n-button>
			</div>
		</template>
	</CardEntity>
</template>

<script setup lang="ts">
// One criticality rule in the list (#1434). Nothing here changes it: every change goes through its review.
import type { RuleAction } from "./rules"
import type { CriticalityRule } from "@/types/criticality-rules"
import { NButton, NSwitch } from "naive-ui"
import CardEntity from "@/components/common/cards/CardEntity.vue"
import Icon from "@/components/common/Icon.vue"
import { useSettingsStore } from "@/stores/settings"
import { formatDate } from "@/utils/format"
import RuleConditions from "./RuleConditions.vue"
import { countText } from "./rules"

const { rule } = defineProps<{ rule: CriticalityRule }>()

const emit = defineEmits<{
	(e: "change", value: RuleAction): void
}>()

const EditIcon = "uil:edit-alt"
const DeleteIcon = "ph:trash"

const dFormats = useSettingsStore().dateFormat
</script>
