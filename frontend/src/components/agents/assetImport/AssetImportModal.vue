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
		data-testid="asset-import"
	>
		<template #header>
			<div class="flex min-w-0 flex-col gap-0.5">
				<span class="truncate">Import an asset list</span>
				<span v-if="reviewed" class="text-secondary truncate text-xs font-normal">
					<bdi>{{ reviewed.file.name }}</bdi>
					· {{ reviewed.customerCode }}
				</span>
			</div>
		</template>

		<n-spin :show="loading || saving">
			<!-- 1. the customer and the file -->
			<div v-if="!reviewed" class="flex flex-col gap-4" data-testid="asset-import-choose">
				<!-- No punctuation right after a <code>: Prettier puts it on a line of its own, and it reads "role ,". -->
				<div class="text-secondary flex flex-col gap-2 text-sm" data-testid="asset-import-columns">
					<span>
						A CSV of one customer's agents, with a
						<code>hostname</code>
						column and any of these:
					</span>
					<div class="flex flex-wrap gap-1.5">
						<code v-for="column of OPTIONAL_COLUMNS" :key="column">{{ column }}</code>
					</div>
					<span>An empty cell changes nothing, and services and tags are only added.</span>
				</div>

				<n-form-item label="Customer" :show-feedback="false">
					<n-select
						v-model:value="customerCode"
						:options="customerOptions"
						:loading="loadingCustomers"
						placeholder="Choose a customer"
						filterable
						data-testid="asset-import-customer"
					/>
				</n-form-item>

				<div class="border-default flex flex-col gap-2 rounded-lg border px-4 py-3">
					<div class="flex flex-wrap items-center justify-between gap-2">
						<span class="text-default text-sm">Start from what is recorded now</span>
						<n-button
							secondary
							size="small"
							:disabled="!customerCode"
							:loading="downloading"
							data-testid="asset-import-template"
							@click="downloadTemplate()"
						>
							<template #icon>
								<Icon :name="DownloadIcon" />
							</template>
							Download template
						</n-button>
					</div>
					<span class="text-secondary text-xs">
						The customer's agents with their criticality, role, services, owner and business unit. It leaves
						out tags and notes, which the customer's portal users don't see, so it can be sent to the
						customer to fill in.
					</span>
				</div>

				<n-form-item
					label="Asset list"
					:feedback="problem ?? undefined"
					:validation-status="problem ? 'error' : undefined"
					:show-feedback="!!problem"
				>
					<n-upload
						v-model:file-list="fileList"
						:max="1"
						:default-upload="false"
						accept=".csv,.txt,text/csv,text/plain"
						class="w-full"
						data-testid="asset-import-file"
					>
						<n-upload-dragger>
							<div>
								<Icon :name="UploadIcon" :size="28" :depth="3" />
							</div>
							<div class="font-semibold">Drop a CSV here, or click to choose one</div>
							<p class="text-secondary mt-2 text-xs">
								CSV UTF-8 or Unicode Text from Excel, separated by commas, semicolons or tabs. At most 5
								MB.
							</p>
						</n-upload-dragger>
					</n-upload>
				</n-form-item>

				<div class="flex items-center gap-3">
					<n-switch
						v-model:value="onlyMissing"
						aria-labelledby="asset-import-only-missing"
						data-testid="asset-import-only-missing"
					/>
					<span class="flex flex-col">
						<span id="asset-import-only-missing" class="text-default text-sm">
							Only fill in what's missing
						</span>
						<span class="text-secondary text-xs">
							Keeps the criticality, role, owner and business unit an agent already has.
						</span>
					</span>
				</div>
			</div>

			<!-- 2. what it does -->
			<div v-else class="flex flex-col gap-4" data-testid="asset-import-review">
				<p class="text-default m-0" data-testid="asset-import-summary">{{ summaryText(reviewed.review) }}</p>

				<dl v-if="rows.length" class="border-default divide-border m-0 divide-y rounded-lg border">
					<div
						v-for="row of rows"
						:key="row.key"
						class="grid grid-cols-1 gap-x-4 gap-y-1 px-4 py-2.5 sm:grid-cols-[2fr_3fr]"
						data-testid="asset-import-row"
					>
						<dt class="flex min-w-0 flex-col font-normal">
							<span class="text-secondary text-xs">{{ row.label }}</span>
							<bdi class="text-default break-words">{{ row.value }}</bdi>
						</dt>
						<dd class="m-0 flex min-w-0 flex-col text-sm">
							<span v-for="line of row.lines" :key="line" class="break-words">{{ line }}</span>
						</dd>
					</div>
				</dl>

				<n-alert v-if="reviewed.review.lowered_total" type="warning" data-testid="asset-import-lowered">
					{{ loweredWarning(reviewed.review) }}
				</n-alert>

				<div
					v-if="reviewed.review.problems_total"
					class="flex flex-col gap-2"
					data-testid="asset-import-problems"
				>
					<span>{{ rowsText(reviewed.review.problems_total) }} left out:</span>
					<n-scrollbar class="border-default max-h-52 rounded-lg border">
						<ul class="m-0 flex list-none flex-col gap-1 px-4 py-2.5 text-sm">
							<li
								v-for="item of reviewed.review.problems"
								:key="item.line"
								class="flex flex-wrap gap-x-3"
								data-testid="asset-import-problem"
							>
								<span class="text-secondary font-mono">Line {{ item.line.toLocaleString() }}</span>
								<bdi v-if="item.hostname">{{ item.hostname }}</bdi>
								<span class="text-secondary">{{ item.message }}</span>
							</li>
							<li v-if="unlistedProblems(reviewed.review)" class="text-secondary">
								and {{ rowsText(unlistedProblems(reviewed.review)) }} more
							</li>
						</ul>
					</n-scrollbar>
				</div>

				<p
					v-if="reviewed.review.ignored_columns.length"
					class="text-secondary m-0 text-xs"
					data-testid="asset-import-ignored"
				>
					Not read:
					<bdi>{{ reviewed.review.ignored_columns.join(", ") }}</bdi>
				</p>

				<div v-if="reviewed.review.fields.length" class="flex items-center gap-3">
					<n-switch
						v-model:value="onlyMissing"
						:disabled="loading || saving"
						aria-labelledby="asset-import-only-missing-review"
						data-testid="asset-import-only-missing-review"
						@update:value="loadReview(reviewed.customerCode, reviewed.file)"
					/>
					<span id="asset-import-only-missing-review" class="text-default text-sm">
						Only fill in what's missing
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
					:disabled="!customerCode || !file || !!problem"
					data-testid="asset-import-next"
					@click="customerCode && file && loadReview(customerCode, file)"
				>
					Review import
				</n-button>
			</div>
			<div v-else class="flex items-center justify-between gap-2">
				<n-button :disabled="saving" data-testid="asset-import-back" @click="back()">Back</n-button>
				<n-button
					type="primary"
					:loading="saving"
					:disabled="loading || !reviewed.review.changing"
					data-testid="asset-import-apply"
					@click="apply()"
				>
					Update {{ agentsText(reviewed.review.changing) }}
				</n-button>
			</div>
		</template>
	</n-modal>
</template>

<script setup lang="ts">
// Imports an asset list (#1430) in two steps: choose the customer and the file, then review what the
// rows do, and which are left out and why, before anything is written. The backend reads the file and
// counts; the same file and review are sent back, and a 409 (an agent changed since) shows a new review.
import type { UploadFileInfo } from "naive-ui"
import type { AssetImportReview } from "@/types/agents"
import type { ApiError } from "@/types/common"
import axios from "axios"
import { saveAs } from "file-saver"
import {
	NAlert,
	NButton,
	NFormItem,
	NModal,
	NScrollbar,
	NSelect,
	NSpin,
	NSwitch,
	NUpload,
	NUploadDragger,
	useMessage
} from "naive-ui"
import { computed, onBeforeUnmount, ref, shallowRef, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useCustomerOptions } from "@/composables/useCustomerOptions"
import { useGlobalCustomerFilter } from "@/composables/useGlobalCustomerFilter"
import { getApiErrorMessage } from "@/utils"
import { agentsText, loweredWarning } from "../bulkEdit/bulkEdit"
import {
	attachmentName,
	COLUMNS,
	fileProblem,
	importReviewRows,
	rowsText,
	summaryText,
	templateName,
	unlistedProblems
} from "./assetImport"

const { customer = null } = defineProps<{
	/** The customer to start with: the Agents page's, when it shows one. */
	customer?: string | null
}>()

const emit = defineEmits<{
	(e: "updated"): void
}>()

const show = defineModel<boolean>("show", { default: false })

const UploadIcon = "carbon:document-import"
const DownloadIcon = "carbon:download"
/** Every column but the one a row can't do without. */
const OPTIONAL_COLUMNS = COLUMNS.filter(column => column !== "hostname")

const message = useMessage()
const { options: customerOptions, loading: loadingCustomers, load: loadCustomers } = useCustomerOptions()
const { applyGlobalCustomerPrefill } = useGlobalCustomerFilter()

const customerCode = ref<string | null>(null)
const fileList = ref<UploadFileInfo[]>([])
const file = computed<File | null>(() => fileList.value[0]?.file ?? null)
const problem = computed(() => fileProblem(file.value))
const onlyMissing = ref(false)
/** The review on screen, with what it answers: exactly that is imported. */
const reviewed = shallowRef<{ customerCode: string; file: File; review: AssetImportReview } | null>(null)
const rows = computed(() => (reviewed.value ? importReviewRows(reviewed.value.review) : []))
const loading = shallowRef(false)
const saving = shallowRef(false)
const downloading = shallowRef(false)
let controller: AbortController | null = null

async function downloadTemplate() {
	const code = customerCode.value
	if (!code) return
	downloading.value = true
	try {
		const res = await Api.agents.downloadAssetListTemplate(code)
		saveAs(res.data, attachmentName(res.headers?.["content-disposition"], templateName(code)))
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Couldn't download the template", { duration: 8000 })
	} finally {
		downloading.value = false
	}
}

async function loadReview(code: string, chosen: File) {
	controller?.abort()
	const current = new AbortController()
	controller = current
	loading.value = true
	try {
		const res = await Api.agents.previewAssetImport(code, chosen, onlyMissing.value, current.signal)
		reviewed.value = { customerCode: code, file: chosen, review: res.data.review }
	} catch (err) {
		if (axios.isCancel(err)) return
		// What is on screen no longer answers what was asked for.
		reviewed.value = null
		message.error(getApiErrorMessage(err as ApiError) || "Couldn't read the asset list", { duration: 10000 })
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
	const { customerCode: code, file: chosen, review } = reviewed.value
	saving.value = true
	try {
		const res = await Api.agents.importAssetList(code, chosen, onlyMissing.value, review.review)
		message.success(`${agentsText(res.data.updated)} updated`)
		show.value = false
		emit("updated")
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Couldn't import the asset list", { duration: 10000 })
		if ((err as ApiError).response?.status === 409) await loadReview(code, chosen)
	} finally {
		saving.value = false
	}
}

watch(show, open => {
	controller?.abort()
	if (!open) return
	fileList.value = []
	onlyMissing.value = false
	reviewed.value = null
	const draft = applyGlobalCustomerPrefill("customer_code", { customer_code: customer })
	customerCode.value = (draft.customer_code as string | undefined) ?? null
	loadCustomers()
})

onBeforeUnmount(() => controller?.abort())
</script>
