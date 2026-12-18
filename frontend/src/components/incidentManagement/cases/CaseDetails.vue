<template>
	<n-spin :show="loading" class="flex grow flex-col" content-class="flex grow flex-col">
		<n-tabs
			v-if="caseEntity"
			v-model:value="activeTab"
			type="line"
			animated
			:tabs-padding="fullWidth ? 0 : 24"
			class="grow"
			pane-wrapper-class="flex grow flex-col"
		>
			<n-tab-pane name="Overview" tab="Overview" display-directive="show:lazy" class="flex grow flex-col">
				<div :class="fullWidth ? 'p-0 pt-1' : 'p-6 pt-1'">
					<CaseOverview :case-data="caseEntity" @updated="updateCase($event)" @deleted="emit('deleted')" />
				</div>
			</n-tab-pane>
			<n-tab-pane name="Alerts" tab="Alerts" display-directive="show:lazy">
				<div :class="fullWidth ? 'p-0 pt-3' : 'p-6 pt-3'">
					<div class="flex flex-col gap-2">
						<template v-if="caseEntity.alerts.length">
							<AlertItem
								v-for="alert of caseEntity.alerts"
								:key="alert.id"
								:alert-data="alert"
								embedded
								@deleted="getCase(caseEntity.id)"
								@updated="getCase(caseEntity.id)"
							/>
						</template>
						<template v-else>
							<n-empty v-if="!loading" description="No items found" class="h-48 justify-center" />
						</template>
					</div>
				</div>
			</n-tab-pane>
			<n-tab-pane name="Tasks" tab="Tasks" display-directive="show:lazy">
				<div :class="fullWidth ? 'p-0 pt-3' : 'p-6 pt-3'">
					<CaseTasksList
						:case-id="caseEntity.id"
						:customer-code="caseEntity.customer_code"
						:can-edit="canEditTasks"
						:linked-alerts="caseEntity.alerts || []"
					/>
				</div>
			</n-tab-pane>
			<n-tab-pane name="Timeline" tab="Timeline" display-directive="show:lazy">
				<div :class="fullWidth ? 'p-0 pt-3' : 'p-6 pt-3'">
					<CaseTimelineFeed :case-id="caseEntity.id" />
				</div>
			</n-tab-pane>
			<n-tab-pane name="Comments" tab="Comments" display-directive="show:lazy">
				<div :class="fullWidth ? 'p-0 pt-3' : 'p-6 pt-3'">
					<CaseCommentsList
						:comments="caseEntity.comments || []"
						:case-id="caseEntity.id"
						@updated="updateCaseComments($event)"
					/>
				</div>
			</n-tab-pane>
			<n-tab-pane name="Data Store" tab="Data Store" display-directive="show:lazy">
				<div :class="fullWidth ? 'p-0 pt-3' : 'p-6 pt-3'">
					<CaseDataStore :case-id="caseEntity.id" />
				</div>
			</n-tab-pane>
		</n-tabs>
	</n-spin>
</template>

<script setup lang="ts">
import type { ApiError } from "@/types/common"
import type { Case, CaseComment } from "@/types/incidentManagement/cases"
import _clone from "lodash/cloneDeep"
import { NEmpty, NSpin, NTabPane, NTabs, useMessage } from "naive-ui"
import { computed, defineAsyncComponent, onBeforeMount, ref, toRefs } from "vue"
import Api from "@/api"
import { useAuthStore } from "@/stores/auth"
import { AuthUserRole } from "@/types/auth"
import { getApiErrorMessage } from "@/utils"

const props = defineProps<{
	caseData?: Case
	caseId?: number
	fullWidth?: boolean
}>()
const emit = defineEmits<{
	(e: "deleted"): void
	(e: "loaded", value: Case): void
	(e: "updated", value: Case): void
}>()
const CaseOverview = defineAsyncComponent(() => import("./CaseOverview.vue"))
const CaseDataStore = defineAsyncComponent(() => import("./CaseDataStore.vue"))
const CaseCommentsList = defineAsyncComponent(() => import("./CaseCommentsList.vue"))
const CaseTasksList = defineAsyncComponent(() => import("./CaseTasks/CaseTasksList.vue"))
const CaseTimelineFeed = defineAsyncComponent(() => import("./CaseTimelineFeed.vue"))
const AlertItem = defineAsyncComponent(() => import("../alerts/AlertItem.vue"))

// Customer-portal users see Tasks + Timeline read-only. The /frontend app is
// primarily analyst-facing, but role-conditional rendering keeps it correct
// if a customer_user happens to land on this view.
const authStore = useAuthStore()
const canEditTasks = computed(() => authStore.userRole !== AuthUserRole.CustomerUser)

const { caseData, caseId, fullWidth = false } = toRefs(props)
// The tab shown; the case card opens it on Comments or Tasks.
const activeTab = defineModel<string>("tab", { default: "Overview" })

const message = useMessage()
const loading = ref(false)
const caseEntity = ref<Case | null>(null)

function updateCase(updatedCase: Case) {
	caseEntity.value = updatedCase
	emit("updated", updatedCase)
}

function updateCaseComments(updatedComments: CaseComment[]) {
	if (caseEntity.value) {
		caseEntity.value.comments = updatedComments
		emit("updated", caseEntity.value)
	}
}

function getCase(caseId: number) {
	loading.value = true

	Api.incidentManagement.cases
		.getCase(caseId)
		.then(res => {
			if (res.data.success) {
				caseEntity.value = res.data?.cases?.[0] || null
				if (caseEntity.value) emit("loaded", caseEntity.value)
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			loading.value = false
		})
}

onBeforeMount(() => {
	if (caseId.value) {
		getCase(caseId.value)
	} else if (caseData.value) {
		caseEntity.value = _clone(caseData.value)
		emit("loaded", caseEntity.value)
	}
})
</script>
