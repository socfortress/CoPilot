<template>
	<n-popover
		v-if="cases.length"
		v-model:show="show"
		trigger="click"
		placement="bottom-start"
		to="body"
		:show-arrow="false"
		:style="{ padding: 0 }"
	>
		<template #trigger>
			<AlertCardField label="Cases" :extra="cases.length" :open="show" data-testid="alert-card-cases">
				<span class="text-default min-w-0 truncate font-mono text-[12.5px]">{{ shown }}</span>
				<span v-if="cases.length > SHOWN" class="text-primary shrink-0 font-mono text-xs">
					+{{ cases.length - SHOWN }}
				</span>
			</AlertCardField>
		</template>

		<AlertCardPanel title="Linked cases" :count="cases.length" width="380px">
			<template v-if="cases.length > SEARCH_FROM" #search>
				<n-input
					v-model:value="search"
					size="small"
					placeholder="id or name"
					clearable
					aria-label="Find a linked case"
				/>
			</template>
			<div v-for="item of filtered" :key="item.id" class="panel-row" data-testid="alert-card-case-row">
				<span class="panel-row-name">
					<span class="text-primary shrink-0 font-mono">#{{ item.id }}</span>
					<span
						class="size-1.5 shrink-0 rounded-full"
						:style="{ backgroundColor: statusTone(item.case_status) }"
						:title="statusLabel(item.case_status)"
					/>
					<span class="truncate" :title="item.case_name">{{ item.case_name }}</span>
				</span>
				<span class="flex items-center gap-1.5">
					<!-- Inside the panel (`:to="false"`), so confirming isn't a click outside that closes it. -->
					<n-popconfirm positive-text="Unlink" :to="false" @positive-click="unlink(item.id)">
						<template #trigger>
							<n-button
								quaternary
								size="tiny"
								:loading="unlinkingId === item.id"
								:aria-label="`Unlink case #${item.id}`"
								title="Unlink"
							>
								<template #icon>
									<Icon :name="UnlinkIcon" />
								</template>
							</n-button>
						</template>
						Unlink case #{{ item.id }} from this alert?
					</n-popconfirm>
					<EntityDetailsButton
						size="tiny"
						:view-show-label="false"
						:route="routeIncidentManagementCases(item.id)"
						@view="openCase(item.id)"
					/>
				</span>
			</div>
			<div v-if="!filtered.length" class="panel-empty">No linked case matches “{{ search }}”.</div>
		</AlertCardPanel>
	</n-popover>
	<AlertCardField v-else label="Cases" :extra="0" :interactive="false">
		<span class="text-secondary">None</span>
	</AlertCardField>

	<n-modal
		v-model:show="showCase"
		:style="{ maxWidth: 'min(850px, 90vw)', minHeight: 'min(482px, 90vh)', overflow: 'hidden' }"
	>
		<n-card
			content-class="flex flex-col p-0!"
			:title="selectedCase ? truncate(selectedCase.case_name, { length: 50 }) : ''"
			closable
			:bordered="false"
			segmented
			role="modal"
			@close="showCase = false"
		>
			<template #header-extra>
				<ModalPageButton
					:route="selectedCase ? routeIncidentManagementCases(selectedCase.id) : null"
					label="Open the case's page"
					@navigate="showCase = false"
				/>
			</template>
			<CaseDetails v-if="selectedCase" :case-id="selectedCase.id" />
		</n-card>
	</n-modal>
</template>

<script setup lang="ts">
// The alert card's Cases cell: the first two ids and "+N"; a click lists every linked case with its status,
// to view in a modal, open on its page or unlink (asked first). It replaces the row of chips (#1316).
import type { ApiError } from "@/types/common"
import type { Alert } from "@/types/incidentManagement/alerts"
import truncate from "lodash/truncate"
import { NButton, NCard, NInput, NModal, NPopconfirm, NPopover, useMessage } from "naive-ui"
import { computed, defineAsyncComponent, ref, watch } from "vue"
import Api from "@/api"
import EntityDetailsButton from "@/components/common/EntityDetailsButton.vue"
import Icon from "@/components/common/Icon.vue"
import ModalPageButton from "@/components/common/ModalPageButton.vue"
import { statusLabel } from "@/components/incidentManagement/common/status"
import { useNavigation } from "@/composables/useNavigation"
import { getApiErrorMessage } from "@/utils"
import AlertCardField from "./AlertCardField.vue"
import AlertCardPanel from "./AlertCardPanel.vue"
import { statusTone } from "./tone"

const { alert } = defineProps<{ alert: Alert }>()

const emit = defineEmits<{
	(e: "updated", value: Alert): void
}>()

const CaseDetails = defineAsyncComponent(() => import("../../cases/CaseDetails.vue"))

const SHOWN = 2
const SEARCH_FROM = 5
const UnlinkIcon = "carbon:unlink"
const { routeIncidentManagementCases } = useNavigation()
const message = useMessage()
const show = ref(false)
const search = ref("")
const showCase = ref(false)
const selectedId = ref<number | null>(null)
const unlinkingId = ref<number | null>(null)

const cases = computed(() => alert.linked_cases || [])
const shown = computed(() =>
	cases.value
		.slice(0, SHOWN)
		.map(c => `#${c.id}`)
		.join(" ")
)
const filtered = computed(() => {
	const needle = search.value.trim().toLowerCase().replace(/^#/, "")
	if (!needle) return cases.value
	return cases.value.filter(c => String(c.id).includes(needle) || c.case_name.toLowerCase().includes(needle))
})
const selectedCase = computed(() => cases.value.find(c => c.id === selectedId.value) ?? null)

function openCase(caseId: number) {
	selectedId.value = caseId
	show.value = false
	showCase.value = true
}

async function unlink(caseId: number) {
	unlinkingId.value = caseId
	try {
		const res = await Api.incidentManagement.cases.unlinkCase(alert.id, caseId)
		if (res.data.success) {
			emit("updated", { ...alert, linked_cases: cases.value.filter(c => c.id !== caseId) })
			message.success(res.data?.message || "Case unlinked successfully")
		} else {
			message.warning(res.data?.message || "An error occurred. Please try again later.")
		}
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
	} finally {
		unlinkingId.value = null
	}
}

watch(show, open => {
	if (!open) search.value = ""
})
</script>
