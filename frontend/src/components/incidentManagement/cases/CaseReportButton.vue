<template>
	<n-button v-if="!hideButton" :size type="primary" :loading="exporting" secondary @click="showForm = true">
		<template #icon>
			<Icon :name="ReportIcon" />
		</template>
		Generate Report
	</n-button>

	<n-modal
		v-model:show="showForm"
		display-directive="show"
		preset="card"
		:style="{ maxWidth: 'min(600px, 90vw)', minHeight: 'min(240px, 90vh)', overflow: 'hidden' }"
		title="Generate Report"
		:bordered="false"
		segmented
	>
		<n-spin :show="exporting" class="creation-report-form">
			<n-form ref="formRef" :model="form" :rules>
				<div class="flex flex-col gap-2">
					<n-form-item label="Template" path="template_name">
						<CaseReportTemplateSelect v-model:value="form.template_name" />
					</n-form-item>
					<n-collapse-transition :show="!!form.template_name">
						<n-form-item label="Filename" path="file_name">
							<n-input-group>
								<n-input
									v-model:value.trim="form.file_name"
									placeholder="Please insert File Name"
									clearable
								/>
								<n-input-group-label v-if="reportType">.{{ reportType }}</n-input-group-label>
							</n-input-group>
						</n-form-item>
					</n-collapse-transition>

					<div class="mt-3 flex justify-between gap-4">
						<n-button :disabled="exporting" @click="reset()">Reset</n-button>
						<n-button
							type="primary"
							:disabled="!isValid"
							:loading="exporting"
							@click="validate(() => exportCases())"
						>
							Generate
						</n-button>
					</div>
				</div>
			</n-form>
		</n-spin>
	</n-modal>
</template>

<script setup lang="ts">
import type { ButtonSize, FormInst, FormRules, FormValidationError } from "naive-ui"
import type { CaseReportPayload } from "@/api/endpoints/incidentManagement/cases"
import type { ApiError, DeepNullable } from "@/types/common"
import { saveAs } from "file-saver"
import {
	NButton,
	NCollapseTransition,
	NForm,
	NFormItem,
	NInput,
	NInputGroup,
	NInputGroupLabel,
	NModal,
	NSpin,
	useMessage
} from "naive-ui"
import { computed, ref } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import { formatDate } from "@/utils/format"
import CaseReportTemplateSelect from "./CaseReportTemplateSelect.vue"

// `hideButton` leaves only the form, opened through `v-model:show` (the case card opens it from a menu).
const { size, caseId, hideButton = false } = defineProps<{ size?: ButtonSize; caseId: number; hideButton?: boolean }>()

const ReportIcon = "carbon:report-data"
const dFormats = useSettingsStore().dateFormat
const exporting = ref(false)
const showForm = defineModel<boolean>("show", { default: false })
const message = useMessage()
const form = ref<DeepNullable<CaseReportPayload>>(getClearForm())
const formRef = ref<FormInst | null>(null)
const reportType = computed<"docx" | "pdf" | null>(() => {
	const ext = form.value.template_name?.split(".").pop()?.toLowerCase() || null
	switch (ext) {
		case "docx":
			return "docx"
		case "html":
			return "pdf"
		default:
			return null
	}
})

const rules: FormRules = {
	template_name: {
		required: true,
		message: "Please input the Report Template",
		trigger: ["input", "blur"]
	},
	file_name: {
		required: true,
		message: "Please input the Report Filename",
		trigger: ["input", "blur"]
	}
}

const isValid = computed(() => {
	if (!form.value.template_name) {
		return false
	}
	if (!form.value.file_name) {
		return false
	}

	return true
})

function validate(cb?: () => void) {
	if (!formRef.value) return

	formRef.value.validate((errors?: Array<FormValidationError>) => {
		if (!errors) {
			if (cb) cb()
		} else {
			message.warning("You must fill in the required fields correctly.")
			return false
		}
	})
}

function getClearForm(): DeepNullable<CaseReportPayload> {
	return {
		case_id: caseId,
		file_name: null,
		template_name: null
	}
}

function reset(force?: boolean) {
	if (!exporting.value || force) {
		resetForm()
		formRef.value?.restoreValidation()
	}
}

function resetForm() {
	form.value = getClearForm()
}

function exportCases() {
	if (!form.value.file_name || !form.value.template_name || !reportType.value) return

	exporting.value = true

	const extension = reportType.value === "pdf" ? "pdf" : "docx"
	const mimeType =
		reportType.value === "pdf"
			? "application/pdf"
			: "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

	const fileName = form.value.file_name
		? `${form.value.file_name}.${extension}`
		: `case:${caseId}_report_${formatDate(new Date(), dFormats.datetimesec)}.${extension}`

	Api.incidentManagement.cases
		.generateCaseReport(
			{
				case_id: caseId,
				file_name: form.value.file_name,
				template_name: form.value.template_name
			},
			reportType.value
		)
		.then(res => {
			if (res.data) {
				saveAs(
					new Blob([res.data], {
						type: mimeType
					}),
					fileName
				)
				reset(true)
			} else {
				message.warning("An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			exporting.value = false
		})
}
</script>
