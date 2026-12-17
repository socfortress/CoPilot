<template>
	<!-- The folder __INSTALLDIRNAME__ stands for in this customer's paths, where it comes from, and Change. Admin only.
		Words wrap whole: the page's header breaks anywhere (break-all), for its long customer codes. -->
	<div class="flex flex-col gap-1 text-xs [overflow-wrap:anywhere] [word-break:normal]" data-testid="install-dir">
		<div class="text-secondary flex flex-wrap items-center gap-x-2 gap-y-1">
			<span>Install folder:</span>
			<span v-if="loading" data-testid="install-dir-loading">…</span>
			<template v-else-if="value">
				<span v-if="value.install_dir" class="text-default font-mono" data-testid="install-dir-name">
					{{ value.install_dir }}
				</span>
				<span v-else class="text-warning" data-testid="install-dir-name">
					none, so the {{ INSTALL_DIR_PLACEHOLDER }} placeholder stays in
				</span>
				<span v-if="sourceText" data-testid="install-dir-source">({{ sourceText }})</span>
			</template>
			<span v-else-if="failed" class="text-warning" data-testid="install-dir-name">could not be read</span>
			<n-button
				v-if="!editing"
				size="tiny"
				secondary
				:disabled="loading"
				data-testid="install-dir-change"
				@click="startEditing()"
			>
				Change
			</n-button>
		</div>
		<div
			v-for="warning of value?.warnings ?? []"
			:key="warning"
			class="text-warning flex items-start gap-1.5"
			data-testid="install-dir-warning"
		>
			<Icon :name="WarningIcon" :size="14" class="mt-0.5 shrink-0" />
			<span>{{ warning }}</span>
		</div>
		<div v-if="editing" class="flex max-w-xl flex-col gap-1.5" data-testid="install-dir-form">
			<div class="text-secondary">
				The folder this customer's installer puts its tools in: C:\Program Files\&lt;folder&gt;\. New
				configurations from the default fill {{ INSTALL_DIR_PLACEHOLDER }} with it, and the noise statistics
				send it as {{ INSTALL_DIR_PLACEHOLDER }}. Stored configs do not change.
			</div>
			<div class="flex items-center gap-2">
				<n-input
					v-model:value="draft"
					size="small"
					:placeholder="value?.install_dir ?? ''"
					:status="problem ? 'error' : undefined"
					:input-props="{ spellcheck: false, autocomplete: 'off' }"
					data-testid="install-dir-input"
					@keyup.enter="save()"
				/>
				<n-button size="small" :disabled="saving" data-testid="install-dir-cancel" @click="editing = false">
					Cancel
				</n-button>
				<n-button
					size="small"
					type="primary"
					:loading="saving"
					:disabled="!!problem"
					data-testid="install-dir-save"
					@click="save()"
				>
					Save
				</n-button>
			</div>
			<div v-if="problem" class="text-error" data-testid="install-dir-problem">{{ problem }}</div>
			<div v-else class="text-secondary" data-testid="install-dir-empty">Empty: {{ fallback }}.</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import type { ApiError } from "@/types/common"
import type { SysmonInstallDir } from "@/types/sysmon-config"
import { NButton, NInput, useMessage } from "naive-ui"
import { computed, onBeforeUnmount, ref, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { getApiErrorMessage } from "@/utils"
import { INSTALL_DIR_PLACEHOLDER, installDirFallbackText, installDirProblem, installDirSourceText } from "./installDir"

const props = defineProps<{ customerCode: string }>()
const emit = defineEmits<{
	/** The customer's own install folder changed: what it resolves to now. */
	(e: "changed", value: SysmonInstallDir): void
}>()

const WarningIcon = "carbon:warning-alt"
const message = useMessage()
const value = ref<SysmonInstallDir | null>(null)
const loading = ref(false)
const failed = ref(false)
const editing = ref(false)
const saving = ref(false)
const draft = ref("")
const problem = computed(() => installDirProblem(draft.value))
const sourceText = computed(() => installDirSourceText(value.value?.source))
const fallback = computed(() =>
	value.value ? installDirFallbackText(value.value) : "this CoPilot's install folder, else the customer code"
)

// A read for an earlier customer is dropped when another one is picked
let controller: AbortController | null = null

async function load(code: string) {
	controller?.abort()
	const current = new AbortController()
	controller = current
	value.value = null
	failed.value = false
	editing.value = false
	loading.value = true
	try {
		const res = await Api.sysmonConfig.getInstallDir(code, current.signal)
		if (current !== controller) return
		if (res.data.success) {
			value.value = res.data.install_dir
		} else {
			failed.value = true
		}
	} catch {
		if (current !== controller) return
		failed.value = true
	} finally {
		if (current === controller) {
			loading.value = false
			controller = null
		}
	}
}

function startEditing() {
	draft.value = value.value?.customer_value ?? ""
	editing.value = true
}

async function save() {
	if (problem.value || saving.value) return
	const code = props.customerCode
	saving.value = true
	try {
		const res = await Api.sysmonConfig.setInstallDir(code, draft.value.trim() || null)
		if (!res.data.success) {
			message.error(res.data.message || "An error occurred. Please try again later.")
			return
		}
		// The page may have moved on to another customer: the save still happened, and says so
		if (code === props.customerCode) {
			value.value = res.data.install_dir
			failed.value = false
			editing.value = false
		}
		if (res.data.changed) {
			message.success(res.data.message, { duration: 10000, closable: true })
			emit("changed", res.data.install_dir)
		} else {
			message.info(res.data.message, { duration: 6000, closable: true })
		}
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
	} finally {
		saving.value = false
	}
}

watch(
	() => props.customerCode,
	code => {
		load(code)
	},
	{ immediate: true }
)

onBeforeUnmount(() => {
	controller?.abort()
	controller = null
})
</script>
