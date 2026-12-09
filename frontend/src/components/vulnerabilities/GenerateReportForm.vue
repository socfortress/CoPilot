<template>
	<n-form ref="formRef" :model="formData" :rules label-placement="top">
		<n-form-item label="Report Name" path="report_name">
			<n-input v-model:value="formData.report_name" placeholder="Leave empty for auto-generated name" clearable />
		</n-form-item>

		<n-form-item label="Customer" path="customer_code" required>
			<n-select
				v-model:value="formData.customer_code"
				:options="customersOptions"
				placeholder="Select customer"
				filterable
				data-testid="vulnerability-report-customer"
			/>
		</n-form-item>

		<n-divider>Optional Filters</n-divider>

		<n-form-item label="Agent Name" path="agent_name">
			<n-input v-model:value="formData.agent_name" placeholder="Filter by agent hostname" clearable />
		</n-form-item>

		<n-form-item label="Severity" path="severity">
			<n-select
				v-model:value="formData.severity"
				:options="severityOptions"
				placeholder="Filter by severity"
				clearable
			/>
		</n-form-item>

		<n-form-item label="Asset Criticality" path="criticality">
			<n-select
				v-model:value="formData.criticality"
				:options="CRITICALITY_FILTER_OPTIONS"
				:render-label="renderCriticality"
				placeholder="Filter by the agents' criticality"
				multiple
				clearable
				data-testid="vulnerability-report-criticality"
			/>
			<template v-if="leavesOutUnassessed" #feedback>
				Agents with no criticality set are left out. Add Not set to include them.
			</template>
		</n-form-item>

		<n-form-item label="Tags" path="tags">
			<n-select
				v-model:value="formData.tags"
				:options="limitTagFilter(tagOptions, formData.tags)"
				:loading="loadingTags"
				:disabled="!formData.customer_code"
				placeholder="Filter by the agents' tags"
				multiple
				filterable
				clearable
				data-testid="vulnerability-report-tags"
			/>
			<template v-if="(formData.tags?.length ?? 0) > 1" #feedback>
				Only agents with every one of these tags.
			</template>
		</n-form-item>

		<n-form-item label="EPSS Score at Least" path="epss_min">
			<n-select
				v-model:value="formData.epss_min"
				:options="EPSS_MIN_OPTIONS"
				placeholder="Filter by EPSS score"
				clearable
				data-testid="vulnerability-report-epss"
			/>
		</n-form-item>

		<n-form-item label="CVE ID" path="cve_id">
			<n-input v-model:value="formData.cve_id" placeholder="Filter by CVE ID" clearable />
		</n-form-item>

		<n-form-item label="Package Name" path="package_name">
			<n-input v-model:value="formData.package_name" placeholder="Filter by package name" clearable />
		</n-form-item>

		<n-form-item label="Sort By" path="sort_by">
			<n-select
				v-model:value="formData.sort_by"
				:options="SORT_OPTIONS"
				data-testid="vulnerability-report-sort"
			/>
		</n-form-item>

		<n-form-item label="Include EPSS Scores" path="include_epss">
			<n-switch v-model:value="formData.include_epss">
				<template #checked>Enabled</template>
				<template #unchecked>Disabled</template>
			</n-switch>
		</n-form-item>

		<n-form-item label="Include Tags" path="include_tags">
			<n-switch v-model:value="formData.include_tags" data-testid="vulnerability-report-include-tags">
				<template #checked>Enabled</template>
				<template #unchecked>Disabled</template>
			</n-switch>
			<template #feedback>
				The Customer Portal never shows tags: turn this off for a report you hand to the customer.
			</template>
		</n-form-item>

		<div class="mt-6 flex justify-end gap-3">
			<n-button @click="$emit('cancel')">Cancel</n-button>
			<n-button type="primary" :loading @click="handleSubmit">Generate Report</n-button>
		</div>
	</n-form>
</template>

<script setup lang="ts">
import type { FormInst, FormRules } from "naive-ui"
import type { AssetContextOptions } from "@/types/agents"
import type { ApiError } from "@/types/common"
import type { VulnerabilityReportGenerateRequest } from "@/types/vulnerabilities"
import { NButton, NDivider, NForm, NFormItem, NInput, NSelect, NSwitch, useMessage } from "naive-ui"
import { computed, onBeforeMount, ref, watch } from "vue"
import Api from "@/api"
import { allTagFilterOptions, limitTagFilter } from "@/components/agents/assetContext/assetContext"
import { CRITICALITY_FILTER_OPTIONS, NOT_SET } from "@/components/agents/assetContext/criticality"
import { renderCriticality } from "@/components/agents/assetContext/renderCriticality"
import { useGlobalCustomerFilter } from "@/composables/useGlobalCustomerFilter"
import { VulnerabilitySeverity } from "@/types/vulnerabilities"
import { getApiErrorMessage } from "@/utils"
import { EPSS_MIN_OPTIONS, SORT_OPTIONS } from "./findings"

interface Props {
	customersOptions: Array<{ label: string; value: string }>
	loadingCustomers?: boolean
}

const props = defineProps<Props>()

const emit = defineEmits<{
	(e: "generated", reportId: number): void
	(e: "cancel"): void
}>()

const message = useMessage()
const { applyGlobalCustomerPrefill } = useGlobalCustomerFilter()

const formRef = ref<FormInst | null>(null)
const generating = ref(false)
const formData = ref<VulnerabilityReportGenerateRequest>({
	customer_code: null,
	report_name: undefined,
	agent_name: null,
	severity: undefined,
	cve_id: null,
	package_name: null,
	criticality: [],
	tags: [],
	epss_min: null,
	sort_by: "epss",
	include_epss: true,
	include_tags: true
})

const loading = computed(() => generating.value || props.loadingCustomers || false)
const leavesOutUnassessed = computed(
	() => !!formData.value.criticality?.length && !formData.value.criticality.includes(NOT_SET)
)

const loadingTags = ref(false)
/** The tags in use on the report's customer's agents, added by a person or automatic (#1434). */
const assetOptions = ref<AssetContextOptions | null>(null)
const tagOptions = computed(() => allTagFilterOptions(assetOptions.value))
let tagsAsked = 0

/** The customer's tags. A picked one its agents don't have is let go, or the report would find nothing. */
async function getTagOptions(customerCode: string | null | undefined) {
	const asked = ++tagsAsked
	assetOptions.value = null
	if (!customerCode) return
	loadingTags.value = true
	try {
		const res = await Api.agents.getAssetContextOptions([customerCode])
		if (asked !== tagsAsked) return
		if (!res.data.success) {
			message.warning(res.data?.message || "Failed to load the tags.")
			return
		}
		assetOptions.value = res.data
		const offered = new Set(tagOptions.value.map(option => option.value.toLowerCase()))
		formData.value.tags = (formData.value.tags ?? []).filter(tag => offered.has(tag.toLowerCase()))
	} catch (err) {
		if (asked === tagsAsked) message.error(getApiErrorMessage(err as ApiError) || "Failed to load the tags.")
	} finally {
		if (asked === tagsAsked) loadingTags.value = false
	}
}

watch(() => formData.value.customer_code, getTagOptions, { immediate: true })

const severityOptions = [
	{ label: "Critical", value: VulnerabilitySeverity.Critical },
	{ label: "High", value: VulnerabilitySeverity.High },
	{ label: "Medium", value: VulnerabilitySeverity.Medium },
	{ label: "Low", value: VulnerabilitySeverity.Low }
]

const rules: FormRules = {
	customer_code: [
		{
			required: true,
			message: "Please select a customer",
			trigger: ["blur", "change"]
		}
	]
}

async function handleSubmit() {
	if (!formRef.value) return

	try {
		await formRef.value.validate()

		// Clean up empty strings
		const request: VulnerabilityReportGenerateRequest = {
			customer_code: formData.value.customer_code,
			sort_by: formData.value.sort_by,
			include_epss: formData.value.include_epss,
			include_tags: formData.value.include_tags
		}

		if (formData.value.report_name?.trim()) {
			request.report_name = formData.value.report_name.trim()
		}
		if (formData.value.agent_name?.trim()) {
			request.agent_name = formData.value.agent_name.trim()
		}
		if (formData.value.severity) {
			request.severity = formData.value.severity
		}
		if (formData.value.criticality?.length) {
			request.criticality = formData.value.criticality
		}
		if (formData.value.tags?.length) {
			request.tags = formData.value.tags
		}
		if (formData.value.epss_min) {
			request.epss_min = formData.value.epss_min
		}
		if (formData.value.cve_id?.trim()) {
			request.cve_id = formData.value.cve_id.trim()
		}
		if (formData.value.package_name?.trim()) {
			request.package_name = formData.value.package_name.trim()
		}

		generating.value = true
		try {
			const response = await Api.vulnerabilities.generateReportBackground(request)

			if (response.data.success) {
				message.success(response.data.message)
				emit("generated", response.data.report_id)
			} else {
				message.error("Failed to queue report generation")
			}
		} catch (error) {
			message.error(getApiErrorMessage(error as ApiError) || "Failed to generate report")
		} finally {
			generating.value = false
		}
	} catch (error) {
		console.error("Form validation failed:", error)
	}
}

onBeforeMount(() => {
	applyGlobalCustomerPrefill("customer_code", formData.value)
})
</script>
