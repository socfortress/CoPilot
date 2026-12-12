<template>
	<div class="page page-wrapped page-mobile-full page-without-footer flex flex-col">
		<SegmentedPage
			main-content-class="p-0! overflow-hidden grow flex flex-col h-full"
			:use-main-scroll="false"
			padding="18px"
			enable-resize
			toolbar-height="54px"
			sidebar-content-class="p-0!"
		>
			<template #sidebar-header>Customers</template>
			<template #sidebar-content>
				<n-spin :show="loadingList" class="min-h-48">
					<template v-if="customers.length">
						<div class="divide-border flex flex-col divide-y">
							<div
								v-for="customer of customers"
								:key="customer"
								class="hover:text-warning flex cursor-pointer items-center justify-between px-4.5 py-2.5 text-sm break-all"
								:class="{ 'bg-warning/10': customer === currentConfig?.customer_code }"
								@click.stop="loadConfig(customer)"
							>
								<div class="font-mono">{{ customer }}</div>
								<n-tooltip class="px-2! py-1.5! text-xs!">
									<template #trigger>
										<n-button
											size="tiny"
											secondary
											@click.stop="routeCustomer({ code: customer }).navigate()"
										>
											<template #icon>
												<Icon :name="LinkIcon" />
											</template>
										</n-button>
									</template>
									Go to Customer
								</n-tooltip>
							</div>
						</div>
					</template>
					<template v-else>
						<n-empty v-if="!loadingList" description="No items found" class="h-48 justify-center" />
					</template>
					<div class="p-4">
						<n-dropdown
							v-if="isAdmin && hasCustomersAvailable"
							placement="bottom-start"
							trigger="click"
							:options="customersOptions"
							@select="newConfig($event)"
						>
							<n-button secondary class="mt-4! w-full!" size="large">
								<template #icon>
									<Icon :size="18" :name="NewConfigIcon" />
								</template>
								<span class="ml-1.5 truncate">Add new Configuration</span>
							</n-button>
						</n-dropdown>
						<!-- Where this CoPilot's default comes from: the SOCFortress default sync. -->
						<div
							v-if="isAdmin && defaultSyncLine"
							class="mt-4 flex flex-col gap-2 text-xs"
							data-testid="default-sync"
						>
							<div class="flex items-start gap-1.5">
								<Icon
									:name="defaultSyncLine.icon"
									:size="14"
									class="mt-0.5 shrink-0"
									:class="defaultSyncLine.iconClass"
								/>
								<span data-testid="default-sync-line">{{ defaultSyncLine.text }}</span>
							</div>
							<div v-if="defaultSyncLine.detail" class="text-secondary" data-testid="default-sync-detail">
								{{ defaultSyncLine.detail }}
							</div>
							<n-button
								size="small"
								secondary
								:loading="syncingDefault"
								:disabled="!defaultSyncLine.canSync"
								data-testid="default-sync-now"
								@click="syncDefaultNow()"
							>
								<template #icon>
									<Icon :name="SyncIcon" />
								</template>
								Sync now
							</n-button>
						</div>
						<!-- The weekly, redacted Sysmon noise statistics this CoPilot sends SOCFortress. -->
						<div v-if="isAdmin && statsLineValue" class="mt-4 flex flex-col gap-2 text-xs" data-testid="stats-sharing">
							<div class="flex items-start gap-1.5">
								<Icon
									:name="statsLineValue.icon"
									:size="14"
									class="mt-0.5 shrink-0"
									:class="statsLineValue.iconClass"
								/>
								<span data-testid="stats-line">{{ statsLineValue.text }}</span>
							</div>
							<div v-if="statsLineValue.detail" class="text-secondary" data-testid="stats-detail">
								{{ statsLineValue.detail }}
							</div>
							<div class="flex gap-2">
								<n-button size="small" secondary data-testid="stats-manage" @click="showStatsDialog = true">
									Manage
								</n-button>
								<n-button
									v-if="statsLineValue.latched"
									size="small"
									secondary
									:loading="sendingStats"
									data-testid="stats-resume"
									@click="confirmSendStats(true)"
								>
									Resume
								</n-button>
								<n-button
									v-else
									size="small"
									secondary
									:loading="sendingStats"
									:disabled="!statsLineValue.canSend"
									data-testid="stats-send-now"
									@click="confirmSendStats(false)"
								>
									Send now
								</n-button>
							</div>
						</div>
					</div>
				</n-spin>
			</template>
			<template #main-toolbar>
				<div v-if="currentConfig" class="@container flex items-center justify-between">
					<div class="flex items-center gap-2 md:gap-3">
						<n-button
							v-if="xmlEditorRef"
							size="small"
							:disabled="!xmlEditorRef.canUndo()"
							@click="xmlEditorRef.undo"
						>
							<div class="flex items-center gap-2">
								<Icon :name="UndoIcon" />
								<span class="hidden @sm:flex">Undo</span>
							</div>
						</n-button>
						<n-button
							v-if="xmlEditorRef"
							size="small"
							:disabled="!xmlEditorRef.canRedo()"
							@click="xmlEditorRef.redo"
						>
							<div class="flex items-center gap-2">
								<span class="hidden @sm:flex">Redo</span>
								<Icon :name="RedoIcon" />
							</div>
						</n-button>
					</div>
					<div class="flex items-center gap-2 md:gap-3">
						<n-popover v-if="xmlErrors.length && xmlEditorRef" class="p-1!">
							<template #trigger>
								<div class="flex items-center justify-end gap-2">
									<Icon
										name="carbon:warning-alt"
										:size="20"
										class="text-warning animate-fade cursor-help"
									/>
									<span class="text-warning hidden font-mono text-xs @lg:flex">Errors detected</span>
								</div>
							</template>

							<n-scrollbar class="max-h-100">
								<div class="flex max-w-80 flex-col gap-1">
									<div
										v-for="item of xmlErrors"
										:key="JSON.stringify(item)"
										class="bg-secondary hover:bg-body flex cursor-pointer flex-col gap-0.5 rounded-sm p-1 font-mono"
										@click="xmlEditorRef.scrollToLine(item.line)"
									>
										<div class="text-secondary text-[8px]">line: {{ item.line }}</div>
										<div class="text-xs">{{ item.message }}</div>
									</div>
								</div>
							</n-scrollbar>
						</n-popover>

						<!-- Saves the editor's text as this CoPilot's default, which pre-fills "Add new Configuration". The
							customer's stored config, and whether the editor has unsaved changes, stay as they are. -->
						<n-button
							v-if="isAdmin && currentConfig.config_content"
							:loading="savingDefault"
							size="small"
							type="info"
							data-testid="save-as-default"
							@click="confirmSaveAsDefault()"
						>
							<div class="flex items-center gap-2">
								<Icon :name="SaveDefaultIcon" />
								<span class="hidden @xs:flex">Save as default</span>
							</div>
						</n-button>
						<n-button
							v-if="isAdmin"
							:loading="uploadingConfig"
							size="small"
							type="primary"
							:disabled="!isDirty"
							@click="uploadConfigFile()"
						>
							<div class="flex items-center gap-2">
								<Icon :name="UploadIcon" />
								<span class="hidden @xs:flex">Upload</span>
							</div>
						</n-button>
						<!-- Deploy ships the stored copy, not the editor's text: unsaved changes must be uploaded first. -->
						<n-button
							:loading="deployingConfig"
							size="small"
							type="success"
							:disabled="!currentConfig.config_content || isDirty"
							@click="deployConfig()"
						>
							<div class="flex items-center gap-2">
								<Icon :name="DeployIcon" />
								<span class="hidden @xs:flex">Deploy</span>
							</div>
						</n-button>
					</div>
				</div>
			</template>
			<template #main-content>
				<div v-if="currentConfig" class="px-4.5 py-2.5 text-sm break-all">
					<div class="font-mono">Customer: {{ currentConfig?.customer_code }}</div>
					<!-- The folder __INSTALLDIRNAME__ stands for in this customer's paths, and where it comes from. -->
					<SysmonInstallDir
						v-if="isAdmin"
						:customer-code="currentConfig.customer_code"
						class="mt-1"
						@changed="onInstallDirChanged($event)"
					/>
					<!-- This customer's noise statistics: sharing, its pseudonym in the reports, the last report. -->
					<div
						v-if="isAdmin && currentStatsCustomer"
						class="text-secondary mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs"
						data-testid="stats-customer"
					>
						<span class="flex items-center gap-1.5">
							<n-switch
								size="small"
								:value="currentStatsCustomer.sharing"
								:loading="savingSharing"
								:disabled="statsStatus?.mode === 'off'"
								data-testid="stats-customer-switch"
								@update:value="setCustomerSharing($event)"
							/>
							Noise statistics
						</span>
						<span v-if="currentStatsCustomer.pseudonym" class="flex items-center gap-1 font-mono">
							{{ currentStatsCustomer.pseudonym }}
							<n-button size="tiny" text data-testid="stats-copy-pseudonym" @click="copy(currentStatsCustomer.pseudonym)">
								<template #icon>
									<Icon :name="CopyIcon" />
								</template>
							</n-button>
						</span>
						<n-tooltip :disabled="!currentStatsReport?.message">
							<template #trigger>
								<span data-testid="stats-customer-last">{{ currentStatsReportText }}</span>
							</template>
							{{ currentStatsReport?.message }}
						</n-tooltip>
						<n-button
							size="tiny"
							secondary
							:disabled="statsStatus?.mode === 'off'"
							data-testid="stats-customer-preview"
							@click="openStatsPreview(currentStatsCustomer.customer_code)"
						>
							Preview
						</n-button>
					</div>
				</div>
				<n-spin
					:show="loadingConfig || uploadingConfig || deployingConfig"
					class="flex h-full w-full overflow-hidden"
					content-class="flex h-full grow flex-col overflow-hidden"
				>
					<template v-if="currentConfig">
						<!-- A responder deploys their customers' configs; writing one stays admin (#1219). -->
						<XMLEditor
							ref="xmlEditorRef"
							v-model="currentConfig.config_content"
							:readonly="!isAdmin"
							class="scrollbar-styled text-sm"
							@errors="xmlErrors = $event"
						/>
					</template>
					<template v-else>
						<n-empty v-if="!loadingConfig" description="Select a customer" class="h-48 justify-center" />
					</template>
				</n-spin>
			</template>
		</SegmentedPage>
		<SysmonStatsDialog v-model:show="showStatsDialog" :status="statsStatus" @customer="onStatsCustomer($event)" />
		<SysmonStatsPreview v-model:show="showStatsPreview" :customer-code="statsPreviewCode" />
	</div>
</template>

<script setup lang="ts">
import type { MessageReactive } from "naive-ui"
import type { DropdownMixedOption } from "naive-ui/es/dropdown/src/interface"
import type { XMLEditorCtx, XMLError } from "@/components/common/XMLEditor.vue"
import type { ApiError } from "@/types/common"
import type { Customer } from "@/types/customers"
import type {
	ConfigContent,
	DefaultSyncStatus,
	StatsCustomer,
	StatsStatus,
	SysmonInstallDir as SysmonInstallDirValue
} from "@/types/sysmon-config"
import { useClipboard } from "@vueuse/core"
import _clone from "lodash/cloneDeep"
import {
	NButton,
	NDropdown,
	NEmpty,
	NPopover,
	NScrollbar,
	NSpin,
	NSwitch,
	NTooltip,
	useDialog,
	useMessage
} from "naive-ui"
import { computed, h, onBeforeMount, onBeforeUnmount, ref } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import SegmentedPage from "@/components/common/SegmentedPage.vue"
import XMLEditor from "@/components/common/XMLEditor.vue"
import { prefillMessage } from "@/components/sysmon/installDir"
import { statsLine, toggleSharing, weekStateText } from "@/components/sysmon/statsSharing"
import SysmonInstallDir from "@/components/sysmon/SysmonInstallDir.vue"
import SysmonStatsDialog from "@/components/sysmon/SysmonStatsDialog.vue"
import SysmonStatsPreview from "@/components/sysmon/SysmonStatsPreview.vue"
import { useNavigation } from "@/composables/useNavigation"
import { useAuthStore } from "@/stores/auth"
import { useSettingsStore } from "@/stores/settings"
import { getApiErrorMessage } from "@/utils"
import { formatDate } from "@/utils/format"

const message = useMessage()
const dialog = useDialog()
const { routeCustomer } = useNavigation()
const isAdmin = computed(() => useAuthStore().isAdmin)
const dFormats = useSettingsStore().dateFormat
const loadingList = ref(false)
const loadingConfig = ref(false)
const uploadingConfig = ref(false)
const deployingConfig = ref(false)
const savingDefault = ref(false)
const syncingDefault = ref(false)
const defaultSync = ref<DefaultSyncStatus | null>(null)
const customers = ref<string[]>([])
const currentConfig = ref<ConfigContent | null>(null)
const backupConfig = ref<ConfigContent | null>(null)
const xmlEditorRef = ref<XMLEditorCtx | null>(null)
const UndoIcon = "carbon:undo"
const RedoIcon = "carbon:redo"
const LinkIcon = "carbon:launch"
const DeployIcon = "carbon:deploy"
const UploadIcon = "carbon:cloud-upload"
const NewConfigIcon = "carbon:document-add"
const SaveDefaultIcon = "carbon:template"
const SyncIcon = "carbon:renew"

const isDirty = computed(() => currentConfig.value?.config_content !== backupConfig.value?.config_content)
const xmlErrors = ref<XMLError[]>([])

const loadingCustomersList = ref(false)
const customersList = ref<Customer[]>([])
const hasCustomersAvailable = computed<boolean>(() =>
	customersList.value.some(o => !customers.value.includes(o.customer_code))
)

const customersOptions = computed(() => {
	const options: DropdownMixedOption[] = []

	options.push({
		label: () => h("div", { class: "pl-2" }, `Select a Customer${loadingCustomersList.value ? "..." : ""}`),
		type: "group",
		children: customersList.value
			.filter(o => !customers.value.includes(o.customer_code))
			.map(o => ({
				label: `#${o.customer_code} - ${o.customer_name}`,
				key: o.customer_code
			}))
	})

	return options
})

function getCustomers() {
	loadingCustomersList.value = true

	Api.customers
		.getCustomers({})
		.then(res => {
			if (res.data.success) {
				customersList.value = res.data?.customers || []
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			loadingCustomersList.value = false
		})
}

const EMPTY_CONFIG = `<Sysmon schemaversion="4.60">
	<EventFiltering>
		<RuleGroup groupRelation="or"></RuleGroup>
	</EventFiltering>
</Sysmon>`

// Which customer the editor is being opened for: a response for an earlier pick (another customer was chosen while it
// was in flight) is dropped.
let editorRequest = 0
let defaultConfigController: AbortController | null = null
let prefillNotice: MessageReactive | null = null
// The customer the editor's default was rendered for, the install folder it was rendered with, and the content as it
// opened. Only then does "Save as default" turn that folder's install-folder paths back into the placeholder: for any
// other content (a stored config, pasted XML) it would guess, and could rewrite a real vendor folder that happens to
// share the name.
let prefilledFor: string | null = null
let prefilledInstallDir: string | null = null
let prefilledContent: string | null = null

function startEditorRequest() {
	defaultConfigController?.abort()
	defaultConfigController = null
	prefillNotice?.destroy()
	prefillNotice = null
	prefilledFor = null
	prefilledInstallDir = null
	prefilledContent = null
	return ++editorRequest
}

// A new configuration opens as unsaved content (Upload enabled, Deploy disabled): this CoPilot's default Sysmon config
// rendered for the customer when one is set, else an empty skeleton. Nothing is stored until an admin uploads a real
// config (the backend refuses one without event filters).
function newConfig(customerCode: string) {
	const request = startEditorRequest()
	const controller = new AbortController()
	defaultConfigController = controller
	currentConfig.value = null
	backupConfig.value = null
	loadingConfig.value = true

	const open = (content: string) => {
		currentConfig.value = { customer_code: customerCode, config_content: content }
		backupConfig.value = null
	}

	Api.sysmonConfig
		.getDefaultConfig(customerCode, controller.signal)
		.then(res => {
			if (request !== editorRequest) return

			if (res.data.success && res.data.present && res.data.config_content) {
				const content = res.data.config_content.replace(/\r\n?/g, "\n")
				open(content)
				// Names an install folder only when the backend put one in. A default without the placeholder comes
				// back as stored, so its paths may name another customer's folder.
				if (res.data.rendered_for && res.data.placeholders > 0) {
					prefilledFor = res.data.rendered_for
					prefilledInstallDir = res.data.install_dir ?? res.data.rendered_for
					prefilledContent = content
				}
				const notice = prefillMessage(customerCode, res.data)
				prefillNotice = message[notice.tone](notice.text, { duration: 0, closable: true })
			} else {
				open(EMPTY_CONFIG)
				message.info(
					`No default Sysmon config is set on this CoPilot, so the editor starts from an empty skeleton. An admin can set one with "Save as default".`,
					{ duration: 10000, closable: true }
				)
			}
		})
		.catch(err => {
			if (request !== editorRequest) return

			open(EMPTY_CONFIG)
			message.warning(
				`This CoPilot's default Sysmon config could not be loaded: ${getApiErrorMessage(err as ApiError)} The editor starts from an empty skeleton. An admin can set a default with "Save as default".`,
				{ duration: 10000, closable: true }
			)
		})
		.finally(() => {
			if (request === editorRequest) {
				loadingConfig.value = false
				defaultConfigController = null
			}
		})
}

function loadConfig(customerCode: string) {
	if (customerCode !== currentConfig.value?.customer_code) {
		getConfigContent(customerCode)
	}
}

function getList() {
	loadingList.value = true

	Api.sysmonConfig
		.getAll()
		.then(res => {
			if (res.data.success) {
				customers.value = res.data.customer_codes || []
			} else {
				message.error(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			loadingList.value = false
		})
}

function getConfigContent(customerCode: string) {
	const request = startEditorRequest()
	loadingConfig.value = true

	Api.sysmonConfig
		.getConfigContent(customerCode)
		.then(res => {
			if (request !== editorRequest) return

			if (res.data.success) {
				// The editor keeps "\n" line breaks only, and hands a CRLF file back as changed as soon as it takes
				// it. That would mark the stored config unsaved and keep Deploy disabled, so both copies start
				// from the editor's line breaks.
				const config = { ...res.data, config_content: res.data.config_content?.replace(/\r\n?/g, "\n") }
				currentConfig.value = _clone(config)
				backupConfig.value = _clone(config)
			} else {
				message.error(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			if (request !== editorRequest) return

			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			if (request === editorRequest) {
				loadingConfig.value = false
			}
		})
}

function uploadConfigFile() {
	if (currentConfig.value) {
		uploadingConfig.value = true
		// What is uploaded is what becomes "saved": the editor may have moved on (more edits, another customer) by
		// the time the response arrives.
		const uploaded = _clone(currentConfig.value)

		Api.sysmonConfig
			.uploadConfigFile(
				uploaded.customer_code,
				new File([uploaded.config_content], `sysmon_config-${uploaded.customer_code}.xml`, {
					type: "text/xml;charset=utf-8"
				})
			)
			.then(res => {
				if (res.data.success) {
					if (currentConfig.value?.customer_code === uploaded.customer_code) {
						backupConfig.value = uploaded
					}
					if (!customers.value.includes(res.data.customer_code)) {
						customers.value.push(res.data.customer_code)
					}
					message.success("Sysmon Config uploaded Successfully")
				} else {
					message.error("An error occurred. Please try again later.")
				}
			})
			.catch(err => {
				message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
			})
			.finally(() => {
				uploadingConfig.value = false
			})
	}
}

function deployConfig() {
	if (currentConfig.value) {
		deployingConfig.value = true

		Api.sysmonConfig
			.deployConfig(currentConfig.value.customer_code)
			.then(res => {
				if (res.data.success) {
					message.success(res.data.message || "Sysmon Config deployed successfully")
					// The endpoints only apply the config through the group's sysmon-reload wodle.
					if (res.data.sysmon_health_warning) {
						message.warning(res.data.sysmon_health_warning, { duration: 0, closable: true })
					}
				} else {
					message.error(res.data?.message || "An error occurred. Please try again later.")
				}
			})
			.catch(err => {
				message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
			})
			.finally(() => {
				deployingConfig.value = false
			})
	}
}

// What the dialog names is what gets saved, whatever the editor holds by the time it is confirmed.
function confirmSaveAsDefault() {
	if (!currentConfig.value?.config_content) return

	const { customer_code: customerCode, config_content: configContent } = currentConfig.value
	// Only a config pre-filled from the default has its install-folder paths turned back into the placeholder: those of
	// the folder it was pre-filled with.
	const restoreFor = prefilledFor === customerCode ? customerCode : undefined
	const restoreDir = restoreFor ? (prefilledInstallDir ?? undefined) : undefined

	dialog.warning({
		title: "Save as default",
		// Plain text, never HTML: the customer code and the folder are data.
		content: restoreDir
			? `Replace this CoPilot's default Sysmon config? "Add new Configuration" pre-fills new customers with it. Install-folder paths for "${restoreDir}" are turned back into the __INSTALLDIRNAME__ placeholder.`
			: `Replace this CoPilot's default Sysmon config? "Add new Configuration" pre-fills new customers with it. The editor's content is saved exactly as it is: keep the __INSTALLDIRNAME__ placeholder in its install-folder paths so each new customer gets their own.`,
		positiveText: "Save as default",
		negativeText: "Cancel",
		onPositiveClick: () => {
			saveAsDefault(configContent, restoreFor, restoreDir)
		}
	})
}

// Leaves the customer's stored config and the editor (including its unsaved state) as they are.
function saveAsDefault(configContent: string, customerCode?: string, installDir?: string) {
	savingDefault.value = true

	Api.sysmonConfig
		.saveDefaultConfig(configContent, customerCode, installDir)
		.then(res => {
			if (res.data.success) {
				// Without a placeholder, every new configuration gets these exact install-folder paths.
				if (res.data.placeholders === 0) {
					message.warning(res.data.message, { duration: 0, closable: true })
				} else {
					message.success(res.data.message || "Saved as this CoPilot's default Sysmon config", {
						duration: 10000,
						closable: true
					})
				}
				// A default saved here is no longer SOCFortress's release: the status line says sync now leaves it alone.
				getDefaultSync()
			} else {
				message.error(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			savingDefault.value = false
		})
}

// A customer's install folder changed. A new configuration still as it opened is pre-filled again with the new folder;
// one already edited keeps its paths, and says so. A stored config never changes.
function onInstallDirChanged(value: SysmonInstallDirValue) {
	const config = currentConfig.value
	getStatsStatus()
	if (!config || config.customer_code !== value.customer_code || prefilledFor !== value.customer_code) return
	if (prefilledInstallDir === value.install_dir) return
	if (config.config_content === prefilledContent) {
		newConfig(value.customer_code)
		return
	}
	message.warning(
		`The editor's install-folder paths still use "${prefilledInstallDir}": change them by hand before uploading, or open "Add new Configuration" for ${value.customer_code} again (your edits are lost).`,
		{ duration: 0, closable: true }
	)
}

// The SOCFortress default sync: this CoPilot pulls the signed default from SOCFortress every 6 hours, unless an admin
// changed the default here. One line says which release the default is, or why it is not.
interface DefaultSyncLine {
	text: string
	detail: string | null
	icon: string
	iconClass: string
	canSync: boolean
	/** The default was changed on this CoPilot: Sync now asks before replacing it (force). */
	differs: boolean
}

const defaultSyncLine = computed<DefaultSyncLine | null>(() => {
	const status = defaultSync.value
	if (!status) return null

	const { applied, last_check: lastCheck } = status
	const line = (
		text: string,
		tone: "success" | "warning" | "info",
		detail: string | null,
		extra: Partial<DefaultSyncLine> = {}
	): DefaultSyncLine => ({
		text,
		detail: status.read_error || detail,
		icon: { success: "carbon:checkmark-outline", warning: "carbon:warning-alt", info: "carbon:information" }[tone],
		iconClass: { success: "text-success", warning: "text-warning", info: "text-secondary" }[tone],
		canSync: true,
		differs: false,
		...extra
	})

	if (status.mode === "off") {
		return line("SOCFortress default sync off", "info", "SYSMON_DEFAULT_SYNC=off on this CoPilot.", {
			canSync: false
		})
	}
	if (!status.configured) {
		return line("SOCFortress default sync not configured", "info", null, { canSync: false })
	}
	// What failed last, unless that is the guard itself (the line says it)
	const failed =
		lastCheck && !lastCheck.ok && lastCheck.outcome !== "local_default_differs" ? lastCheck.message : null
	const newest = Math.max(applied?.sequence ?? 0, lastCheck?.sequence ?? 0)
	if (status.local_default_differs || (!applied && lastCheck?.outcome === "local_default_differs")) {
		return line(`Local default differs from SOCFortress release #${newest}: not updated`, "warning", failed, {
			differs: true
		})
	}
	if (applied) {
		const synced = applied.applied_at ? `, synced ${formatDate(applied.applied_at, dFormats.datetime)}` : ""
		return line(
			`Default: SOCFortress release #${applied.sequence} (${applied.commit.slice(0, 7)})${synced}`,
			failed ? "warning" : "success",
			failed ? `Last check: ${failed}` : null
		)
	}
	return line("Default not synced from SOCFortress yet", failed ? "warning" : "info", lastCheck?.message ?? null)
})

function getDefaultSync() {
	if (!isAdmin.value) return

	Api.sysmonConfig
		.getDefaultSyncStatus()
		.then(res => {
			if (res.data.success) {
				defaultSync.value = res.data.status
			}
		})
		.catch(() => {
			// Only an information line: the page works without it
			defaultSync.value = null
		})
}

function syncDefaultNow() {
	if (!defaultSyncLine.value?.differs) {
		runDefaultSync(false)
		return
	}
	dialog.warning({
		title: "Replace with SOCFortress's default",
		content:
			"This CoPilot's default Sysmon config was changed here, so sync does not update it. Replace it with SOCFortress's latest release? Customers' stored configs do not change.",
		positiveText: "Replace",
		negativeText: "Cancel",
		onPositiveClick: () => {
			runDefaultSync(true)
		}
	})
}

function runDefaultSync(force: boolean) {
	syncingDefault.value = true

	Api.sysmonConfig
		.syncDefaultConfig(force)
		.then(res => {
			if (res.data.success) {
				defaultSync.value = res.data.status
				const { result } = res.data
				if (result.ok) {
					message.success(result.message, { duration: 10000, closable: true })
				} else if (result.outcome === "local_default_differs" || result.outcome === "off") {
					message.warning(result.message, { duration: 10000, closable: true })
				} else {
					message.error(result.message, { duration: 0, closable: true })
				}
			} else {
				message.error(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			syncingDefault.value = false
		})
}

// The weekly Sysmon noise statistics sent to SOCFortress: a status line, per customer a sharing switch, the preview.
const statsStatus = ref<StatsStatus | null>(null)
const showStatsDialog = ref(false)
const showStatsPreview = ref(false)
const statsPreviewCode = ref<string | null>(null)
const sendingStats = ref(false)
const savingSharing = ref(false)
const CopyIcon = "carbon:copy"
const { copy: copyText } = useClipboard({ legacy: true })

const statsLineValue = computed(() => statsLine(statsStatus.value))
const currentStatsCustomer = computed<StatsCustomer | null>(
	() => statsStatus.value?.customers.find(c => c.customer_code === currentConfig.value?.customer_code) ?? null
)
const currentStatsReport = computed(() => {
	const customer = currentStatsCustomer.value
	return customer?.target_week_state ?? customer?.last_sent_state ?? null
})
const currentStatsReportText = computed(() => {
	const customer = currentStatsCustomer.value
	if (!customer) return ""
	const week = customer.target_week_state ? statsStatus.value?.target_week ?? null : customer.last_sent_week
	return weekStateText(week, currentStatsReport.value, iso => formatDate(iso, dFormats.datetime) as string)
})

function copy(text: string | null) {
	if (!text) return
	Promise.resolve(copyText(text))
		.then(() => message.success("Copied"))
		.catch(() => message.warning("Could not copy"))
}

// Send now runs in the background: the status is asked again every few seconds while a run is in progress
const STATS_POLL_MS = 5000
let statsPollTimer: ReturnType<typeof setTimeout> | null = null
// The last_tick a Send now started after: its result is announced once a newer one is in
let statsSentAfter: string | null | undefined

function stopStatsPolling() {
	if (statsPollTimer !== null) {
		clearTimeout(statsPollTimer)
		statsPollTimer = null
	}
}

function announceStatsRun(status: StatsStatus) {
	const tick = status.last_tick
	if (!tick || tick.started_at === statsSentAfter || !tick.outcome) {
		message.info("The noise statistics run has finished.", { duration: 10000, closable: true })
		return
	}
	const text = tick.message || tick.outcome.replace(/_/g, " ")
	if (tick.outcome === "completed" && tick.pending === 0 && tick.terminal === 0 && tick.sent > 0) {
		message.success(text, { duration: 10000, closable: true })
	} else if (["completed", "nothing_due", "service_not_accepting", "sharing_off"].includes(tick.outcome)) {
		message.warning(text, { duration: 10000, closable: true })
	} else {
		message.error(text, { duration: 0, closable: true })
	}
}

function applyStatsStatus(status: StatsStatus | null) {
	statsStatus.value = status
	stopStatsPolling()
	if (status?.running) {
		sendingStats.value = true
		statsPollTimer = setTimeout(getStatsStatus, STATS_POLL_MS)
		return
	}
	if (sendingStats.value) {
		sendingStats.value = false
		if (status && statsSentAfter !== undefined) announceStatsRun(status)
	}
	statsSentAfter = undefined
}

function getStatsStatus() {
	if (!isAdmin.value) return
	// Only an information block: the page works without it
	Promise.resolve()
		.then(() => Api.sysmonConfig.getStatsStatus())
		.then(res => {
			applyStatsStatus(res.data.success ? res.data.status : null)
		})
		.catch(() => {
			applyStatsStatus(null)
		})
}

function onStatsCustomer(updated: StatsCustomer) {
	if (!statsStatus.value) return
	statsStatus.value = {
		...statsStatus.value,
		customers: statsStatus.value.customers.map(c => (c.customer_code === updated.customer_code ? updated : c))
	}
}

function setCustomerSharing(value: boolean) {
	const customer = currentStatsCustomer.value
	if (!customer) return
	savingSharing.value = true
	toggleSharing(dialog, message, customer, value).then(updated => {
		savingSharing.value = false
		if (updated) onStatsCustomer(updated)
	})
}

function openStatsPreview(code: string) {
	statsPreviewCode.value = code
	showStatsPreview.value = true
}

function confirmSendStats(resume: boolean) {
	dialog.warning({
		title: resume ? "Resume noise statistics" : "Send noise statistics now",
		content: resume
			? `SOCFortress refused a report (${statsStatus.value?.latch?.reason ?? ""}), so reports are paused. Resume and send the due reports now? Update CoPilot first if a newer version is available.`
			: "Send every due weekly report now, without waiting for its scheduled time? A week already sent for a customer is not sent again.",
		positiveText: resume ? "Resume" : "Send now",
		negativeText: "Cancel",
		onPositiveClick: () => {
			sendStats(resume)
		}
	})
}

function sendStats(resume: boolean) {
	sendingStats.value = true
	statsSentAfter = statsStatus.value?.last_tick?.started_at ?? null

	Api.sysmonConfig
		.sendStatsNow({ resume })
		.then(res => {
			if (!res.data.success) {
				sendingStats.value = false
				message.error(res.data?.message || "An error occurred. Please try again later.")
				return
			}
			const { result } = res.data
			if (result.outcome === "started") {
				message.info(result.message, { duration: 10000, closable: true })
			} else {
				sendingStats.value = false
				statsSentAfter = undefined
				message.warning(result.message, { duration: 10000, closable: true })
			}
			applyStatsStatus(res.data.status)
		})
		.catch(err => {
			sendingStats.value = false
			statsSentAfter = undefined
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
}

onBeforeMount(() => {
	getList()
	getCustomers()
	getDefaultSync()
	getStatsStatus()
})

onBeforeUnmount(() => {
	// Drops a default still loading, so its message never shows up on another page.
	startEditorRequest()
	stopStatsPolling()
})
</script>
