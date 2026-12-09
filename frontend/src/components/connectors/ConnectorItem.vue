<template>
	<div class="connector-item h-full" :data-connector="connector.connector_name" :data-state="view.state">
		<CardEntity :loading size="small" :highlighted class="h-full">
			<template #default>
				<div class="flex items-start gap-3">
					<ConnectorLogo :src="view.logo" :size="40" />

					<div class="flex min-w-0 flex-col gap-1">
						<h3
							class="truncate text-base font-semibold"
							:title="connector.connector_name"
							data-testid="connector-name"
						>
							{{ connector.connector_name }}
						</h3>
						<p
							v-if="view.summary"
							class="text-secondary line-clamp-2 text-sm"
							:title="view.summary"
							data-testid="connector-summary"
						>
							{{ view.summary }}
						</p>
						<p
							v-if="view.setting"
							class="text-secondary truncate text-xs"
							:title="`${view.setting.label}: ${view.setting.value}`"
							data-testid="connector-setting"
						>
							{{ view.setting.label }}:
							<code>{{ view.setting.value }}</code>
						</p>
					</div>
				</div>
			</template>

			<template #footerMain>
				<ConnectorStateTag :state="view.state" />
			</template>
			<template #footerExtra>
				<div class="flex flex-wrap justify-end gap-2">
					<n-button
						v-if="view.state === 'not-set-up'"
						type="primary"
						size="small"
						:aria-label="`Set up ${connector.connector_name}`"
						data-testid="connector-set-up"
						@click="openConfigDialog()"
					>
						<template #icon>
							<Icon :name="SetUpIcon" />
						</template>
						Set up
					</n-button>
					<template v-else>
						<n-button
							v-if="view.state === 'not-verified'"
							type="primary"
							size="small"
							:loading="loadingVerify"
							:aria-label="`Verify ${connector.connector_name}`"
							data-testid="connector-verify"
							@click="verify()"
						>
							<template #icon>
								<Icon :name="VerifyIcon" />
							</template>
							Verify
						</n-button>
						<n-button
							size="small"
							:aria-label="`Edit ${connector.connector_name}`"
							data-testid="connector-edit"
							@click="openConfigDialog()"
						>
							<template #icon>
								<Icon :name="EditIcon" />
							</template>
							Edit
						</n-button>
					</template>
				</div>
			</template>
		</CardEntity>

		<!-- No autofocus: the first focusable element is now a setup-notes link, which would open ringed. -->
		<n-modal
			v-model:show="showConfigDialog"
			title="Connector configuration"
			:mask-closable="false"
			:close-on-esc="false"
			:auto-focus="false"
		>
			<n-card class="w-[90vw] max-w-125!">
				<ConfigForm
					v-if="showConfigDialog"
					:connector
					@loading="loadingConfiguration = $event"
					@close="closeConfigDialog"
				/>
			</n-card>
		</n-modal>
	</div>
</template>

<script setup lang="ts">
import type { ApiError } from "@/types/common"
import type { Connector } from "@/types/connectors"
import { NButton, NCard, NModal, useMessage } from "naive-ui"
import { computed, ref } from "vue"
import Api from "@/api"
import CardEntity from "@/components/common/cards/CardEntity.vue"
import Icon from "@/components/common/Icon.vue"
import { useOpenCTIAvailability } from "@/composables/useOpenCTIAvailability"
import { getApiErrorMessage } from "@/utils"
import { connectorView } from "./catalog"
import ConfigForm from "./ConfigForm"
import ConnectorLogo from "./ConnectorLogo.vue"
import ConnectorStateTag from "./ConnectorStateTag.vue"

const props = defineProps<{
	connector: Connector
	/** The card a deep link (`/connectors?connector=…`) points at. */
	highlighted?: boolean
}>()

const emit = defineEmits<{
	(e: "verified"): void
	(e: "updated"): void
}>()

const EditIcon = "carbon:settings-adjust"
const VerifyIcon = "carbon:settings-check"
const SetUpIcon = "carbon:add-alt"

const view = computed(() => connectorView(props.connector))

const showConfigDialog = ref(false)
const loadingConfiguration = ref(false)
const loadingVerify = ref(false)
const message = useMessage()
const { refresh: refreshOpenCTIAvailability } = useOpenCTIAvailability()

const loading = computed(() => loadingVerify.value || loadingConfiguration.value)

function openConfigDialog() {
	showConfigDialog.value = true
}

function closeConfigDialog(update: boolean) {
	showConfigDialog.value = false
	loadingConfiguration.value = false

	if (update) {
		emit("updated")
		// "Open in OpenCTI" links read the public URL and show only for a verified connector; saving re-checks it.
		if (props.connector.connector_name === "OpenCTI") refreshOpenCTIAvailability()
	}
}

function verify() {
	const connector = props.connector
	loadingVerify.value = true

	Api.connectors
		.verify(connector.id)
		.then(res => {
			message.success(res.data?.message || "Connector was successfully verified.")
			emit("verified")
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			loadingVerify.value = false
			// OpenCTI surfaces elsewhere show only for a verified connector; let
			// them appear (or disappear) without a reload.
			if (connector.connector_name === "OpenCTI") refreshOpenCTIAvailability()
		})
}
</script>
