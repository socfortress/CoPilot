<template>
	<div class="contents">
		<n-button v-if="isDeployEnabled" :loading type="success" :size secondary @click.stop="provision()">
			<template #icon>
				<Icon :name="DeployIcon" />
			</template>
			Deploy
		</n-button>

		<!-- AWS re-syncs a deployed instance: key rotation, services added to or dropped from SERVICES. -->
		<n-button v-if="isSyncEnabled" :loading :size secondary @click.stop="provision()">
			<template #icon>
				<Icon :name="SyncIcon" />
			</template>
			Sync
		</n-button>

		<!-- Bitdefender: GravityZone checks the connector before it saves the push settings, so they are
		     sent once the connector deployed here is running, never as part of the deploy. -->
		<n-button v-if="isPushEnabled" :loading :size secondary @click.stop="confirmPushSettings()">
			<template #icon>
				<Icon :name="PushIcon" />
			</template>
			Send to GravityZone
		</n-button>

		<n-button v-if="!hideDeleteButton" :size type="error" ghost :loading="loadingDelete" @click.stop="handleDelete">
			<template #icon>
				<Icon :name="DeleteIcon" :size="15" />
			</template>
			Delete
		</n-button>
	</div>
</template>

<script setup lang="ts">
import type { ButtonSize } from "naive-ui"
import type { ApiCommonResponse, ApiError } from "@/types/common"
import type { CustomerIntegration } from "@/types/integrations"
import { NButton, useDialog, useMessage } from "naive-ui"
import { computed, h, ref, watch } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { getApiErrorMessage } from "@/utils"
import AwsDeployResult from "./AwsDeployResult.vue"
import BitdefenderDeployResult from "./BitdefenderDeployResult.vue"
import { bitdefenderReceiverUrl, handleDeleteIntegration } from "./utils"

const { integration, hideDeleteButton, size } = defineProps<{
	integration: CustomerIntegration
	hideDeleteButton?: boolean
	size?: ButtonSize
}>()

const emit = defineEmits<{
	(e: "startLoading"): void
	(e: "stopLoading"): void
	(e: "deployed"): void
	(e: "deleted"): void
}>()

const DeployIcon = "carbon:deploy"
const DeleteIcon = "ph:trash"
const SyncIcon = "carbon:renew"
const PushIcon = "carbon:send-alt"

const dialog = useDialog()
const message = useMessage()

const loadingProvision = ref(false)
const loadingDelete = ref(false)
const loadingPush = ref(false)
const loading = computed(() => loadingProvision.value || loadingDelete.value || loadingPush.value)
const serviceName = computed(() => integration.integration_service_name)
const customerCode = computed(() => integration.customer_code)
const instanceName = computed(() => integration.instance_name || null)
const isOffice365 = computed(() => serviceName.value === "Office365")
const isAws = computed(() => serviceName.value === "AWS")
const isMimecast = computed(() => serviceName.value === "Mimecast")
const isCrowdstrike = computed(() => serviceName.value === "Crowdstrike")
const isDuo = computed(() => serviceName.value === "DUO")
const isDarktrace = computed(() => serviceName.value === "Darktrace")
const isBitdefender = computed(() => serviceName.value === "BitDefender")
const isCato = computed(() => serviceName.value === "CATO")
const isDefenderForEndpoint = computed(() => serviceName.value === "DefenderForEndpoint")
const isSOCFortressMdr = computed(() => serviceName.value === "SOCFortress MDR")
const isAcronis = computed(() => serviceName.value === "Acronis")
const isDeployEnabled = computed(
	() =>
		(isOffice365.value ||
			isAws.value ||
			isMimecast.value ||
			isCrowdstrike.value ||
			isDuo.value ||
			isDarktrace.value ||
			isBitdefender.value ||
			isCato.value ||
			isDefenderForEndpoint.value ||
			isSOCFortressMdr.value ||
			isAcronis.value) &&
		!integration.deployed
)

const isSyncEnabled = computed(() => isAws.value && !!integration.deployed)

const isPushEnabled = computed(() => isBitdefender.value && !!integration.deployed)

watch(loading, val => {
	if (val) {
		emit("startLoading")
	} else {
		emit("stopLoading")
	}
})

function provisionAws() {
	loadingProvision.value = true

	Api.integrations
		.awsProvision(customerCode.value, instanceName.value)
		.then(res => {
			if (!res.data.success) {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
				return
			}
			emit("deployed")
			// Always shown: CoPilot cannot see /root/.aws/config on the Wazuh master, so the operator
			// has to check it by hand, and any warning (validation skipped, wodle disabled) must be read.
			const awsConfig = res.data.aws_config
			const options = {
				title: "AWS deployed",
				style: { width: "min(720px, 92vw)" },
				positiveText: "Close",
				content: () =>
					h(AwsDeployResult, {
						message: res.data.message,
						warnings: res.data.warnings,
						awsConfig
					})
			}
			if (awsConfig?.detected || res.data.warnings?.length) {
				dialog.warning(options)
			} else {
				dialog.info(options)
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			loadingProvision.value = false
		})
}

function provisionBitdefender() {
	loadingProvision.value = true

	Api.integrations
		.bitdefenderProvision(customerCode.value, serviceName.value)
		.then(res => {
			if (!res.data.success) {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
				return
			}
			emit("deployed")
			// Always shown: the connector still has to be started by hand, and only then can GravityZone
			// be sent the push settings.
			const options = {
				title: "Bitdefender deployed",
				style: { width: "min(720px, 92vw)" },
				positiveText: "Close",
				content: () =>
					h(BitdefenderDeployResult, {
						message: res.data.message,
						warnings: res.data.warnings,
						composeFile: res.data.compose_file,
						receiverUrl: res.data.receiver_url
					})
			}
			if (res.data.warnings?.length) {
				dialog.warning(options)
			} else {
				dialog.info(options)
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			loadingProvision.value = false
		})
}

function confirmPushSettings() {
	const receiverUrl = bitdefenderReceiverUrl(integration)
	dialog.warning({
		title: "Send the push settings to GravityZone?",
		style: { width: "min(560px, 92vw)" },
		// Render helpers, not markup: the URL comes from auth keys somebody typed in.
		content: () =>
			h("div", { class: "flex flex-col gap-2" }, [
				h("p", [
					"GravityZone will push this customer's events to ",
					receiverUrl
						? h("bdi", { class: "font-mono" }, receiverUrl)
						: "the connector named by WEBSERVER_HOSTNAME and WEBSERVER_PORT",
					", replacing any Event Push Service settings the GravityZone account already has."
				]),
				h(
					"p",
					"GravityZone checks the connector before it saves anything, so start the connector container and open its port first."
				)
			]),
		positiveText: "Send",
		negativeText: "Cancel",
		onPositiveClick: () => {
			pushSettings()
		}
	})
}

function pushSettings() {
	loadingPush.value = true

	Api.integrations
		.bitdefenderPushSettings(customerCode.value)
		.then(res => {
			if (res.data.success) {
				message.success(res.data.message || "GravityZone saved the push settings.", { duration: 8000 })
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			// A dialog, not a toast: GravityZone's reason says what to check, and it takes a moment to read.
			dialog.error({
				title: "GravityZone did not save the push settings",
				style: { width: "min(560px, 92vw)" },
				content: getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.",
				positiveText: "Close"
			})
		})
		.finally(() => {
			loadingPush.value = false
		})
}

function provision() {
	if (isAws.value) {
		provisionAws()
		return
	}
	if (isBitdefender.value) {
		provisionBitdefender()
		return
	}

	let apiCall: Promise<ApiCommonResponse> | null = null

	if (isOffice365.value) {
		apiCall = Api.integrations.office365Provision(customerCode.value, serviceName.value, instanceName.value)
	}
	if (isMimecast.value) {
		apiCall = Api.integrations.mimecastProvision(customerCode.value, serviceName.value)
	}
	if (isCrowdstrike.value) {
		apiCall = Api.integrations.crowdstrikeProvision(customerCode.value, serviceName.value)
	}
	if (isDuo.value) {
		apiCall = Api.integrations.duoProvision(customerCode.value, serviceName.value)
	}
	if (isDarktrace.value) {
		apiCall = Api.integrations.darktraceProvision(customerCode.value, serviceName.value)
	}
	if (isCato.value) {
		apiCall = Api.integrations.catoProvision(customerCode.value, serviceName.value)
	}
	if (isDefenderForEndpoint.value) {
		apiCall = Api.integrations.defenderForEndpointProvision(customerCode.value, serviceName.value)
	}
	if (isSOCFortressMdr.value) {
		apiCall = Api.integrations.socfortressMdrProvision(customerCode.value, serviceName.value)
	}
	if (isAcronis.value) {
		apiCall = Api.integrations.acronisProvision(customerCode.value)
	}

	if (!apiCall) {
		return
	}

	loadingProvision.value = true

	apiCall
		.then(res => {
			if (res.data.success) {
				emit("deployed")
				message.success(res.data?.message || "Customer integration successfully deployed.")
			} else {
				message.warning(res.data?.message || "An error occurred. Please try again later.")
			}
		})
		.catch(err => {
			message.error(getApiErrorMessage(err as ApiError) || "An error occurred. Please try again later.")
		})
		.finally(() => {
			loadingProvision.value = false
		})
}

function handleDelete() {
	handleDeleteIntegration({
		integration,
		cbBefore: () => {
			loadingDelete.value = true
		},
		cbSuccess: () => {
			emit("deleted")
		},
		cbAfter: () => {
			loadingDelete.value = false
		},
		message,
		dialog
	})
}
</script>
