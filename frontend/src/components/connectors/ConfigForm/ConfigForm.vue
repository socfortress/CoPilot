<template>
	<div>
		<n-spin :show="loading">
			<div class="mb-5 flex items-center gap-4">
				<ConnectorLogo :src="connectorLogo(connector.connector_name)" :size="52" />

				<div class="flex min-w-0 flex-col">
					<h3 class="text-lg font-semibold">{{ connector.connector_name || "" }}</h3>
					<p v-if="summary" class="text-secondary text-sm">{{ summary }}</p>
				</div>
			</div>

			<!-- The stored description is the connector's setup notes. Text and links only, never markup. -->
			<div
				v-if="notes.length"
				class="bg-secondary mb-5 rounded-lg px-3 py-2 text-sm leading-relaxed break-words"
				data-testid="connector-setup-notes"
			>
				<template v-for="(segment, index) of notes" :key="index">
					<a
						v-if="segment.kind === 'link'"
						:href="segment.text"
						target="_blank"
						rel="noopener noreferrer"
						class="text-primary underline"
					>
						{{ segment.text }}
					</a>
					<code v-else-if="segment.kind === 'code'">{{ segment.text }}</code>
					<span v-else>{{ segment.text }}</span>
				</template>
			</div>

			<div class="connector-form-type">
				<CredentialsType
					v-if="connectorFormType === ConnectorFormType.CREDENTIALS"
					ref="connectorTypeFormRef"
					:form="connectorForm"
				/>
				<FileType
					v-if="connectorFormType === ConnectorFormType.FILE"
					ref="connectorTypeFormRef"
					:form="connectorForm"
				/>
				<TokenType
					v-if="connectorFormType === ConnectorFormType.TOKEN"
					ref="connectorTypeFormRef"
					:form="connectorForm"
				/>
				<HostType
					v-if="connectorFormType === ConnectorFormType.HOST"
					ref="connectorTypeFormRef"
					:form="connectorForm"
				/>
			</div>
			<div class="connector-form-options">
				<n-form
					ref="formOptionsRef"
					:model="connectorForm"
					:rules="optionsRules"
					label-width="120px"
					label-placement="top"
				>
					<n-form-item
						v-if="connectorFormOptions.extraData"
						:label="extraDataField.label"
						path="connector_extra_data"
					>
						<div class="flex w-full flex-col gap-1">
							<n-input
								v-model:value="connectorForm.connector_extra_data"
								type="text"
								:placeholder="extraDataField.placeholder"
								clearable
							/>
							<p v-if="extraDataField.help" class="text-secondary text-xs">{{ extraDataField.help }}</p>
						</div>
					</n-form-item>
				</n-form>
			</div>

			<div class="connector-footer mt-4">
				<n-form-item :show-feedback="false">
					<div class="flex w-full flex-wrap items-center justify-end gap-x-4 gap-y-2">
						<p class="text-secondary grow text-xs">Saving checks the connection.</p>
						<div class="flex gap-2">
							<n-button type="primary" data-testid="connector-save" @click="saveConnector()">
								Save
							</n-button>
							<n-button @click="closeForm(false)">Cancel</n-button>
						</div>
					</div>
				</n-form-item>
			</div>
		</n-spin>
	</div>
</template>

<script setup lang="ts">
import type { FormInst, FormItemRule, FormRules, FormValidationError } from "naive-ui"
import type { ApiError } from "@/types/common"
import type {
	Connector,
	ConnectorForm,
	ConnectorFormOptionKeys,
	ConnectorFormOptions,
	ConnectorRequestPayload
} from "@/types/connectors"
import _pick from "lodash/pick"
import { NButton, NForm, NFormItem, NInput, NSpin, useMessage } from "naive-ui"
import { computed, onMounted, ref, toRefs, watch } from "vue"
import Api from "@/api"
import { ConnectorFormType } from "@/types/connectors"
import { getApiErrorMessage } from "@/utils"
import { catalogEntry, connectorLogo, extraFieldFor, noteSegments } from "../catalog"
import ConnectorLogo from "../ConnectorLogo.vue"
import CredentialsType from "./FormTypes/CredentialsType.vue"
import FileType from "./FormTypes/FileType.vue"
import HostType from "./FormTypes/HostType.vue"
import TokenType from "./FormTypes/TokenType.vue"

const props = defineProps<{
	connector: Connector
}>()
const emit = defineEmits<{
	(e: "close", value: boolean): void
	(e: "loading", value: boolean): void
}>()

const { connector } = toRefs(props)

const connectorForm = ref<ConnectorForm>({
	connector_url: "",
	connector_username: "",
	connector_password: "",
	connector_api_key: "",
	connector_extra_data: "",
	connector_file: null
})

function isHttpUrl(value: string): boolean {
	try {
		const url = new URL(value)
		return (url.protocol === "http:" || url.protocol === "https:") && !!url.host
	} catch {
		return false
	}
}

const message = useMessage()
const formOptionsRef = ref<FormInst>()
const connectorFormType = computed<ConnectorFormType>(() => getConnectorFormType(connector.value))
const connectorFormOptions = computed<ConnectorFormOptions>(() => getConnectorFormOptions(connector.value))
const extraDataField = computed(() => extraFieldFor(connector.value.connector_name))
const summary = computed(() => catalogEntry(connector.value.connector_name)?.summary ?? "")
const notes = computed(() => noteSegments(connector.value.connector_description))
const optionsRules = computed<FormRules>(() => {
	const field = extraDataField.value
	const rules: FormItemRule[] = []
	if (field.required) {
		rules.push({ required: true, trigger: "blur", message: `Please input a valid ${field.label}` })
	}
	if (field.url) {
		rules.push({
			trigger: "blur",
			validator: (_rule: FormItemRule, value: string) =>
				!value?.trim() || isHttpUrl(value.trim()) || new Error("Please input an http(s) URL")
		})
	}
	return { connector_extra_data: rules }
})
const connectorTypeFormRef = ref<{ formRef: FormInst } | null>(null)
const loading = ref<boolean>(false)

const formOptionsCheckRequired = computed<boolean>(() => {
	let checkRequired = false
	for (const key in connectorFormOptions.value) {
		const required = connectorFormOptions.value[key as ConnectorFormOptionKeys]
		if (required === true) {
			checkRequired = true
		}
	}
	return checkRequired
})

watch(loading, val => {
	emit("loading", val)
})

function setUpForm() {
	connectorForm.value = _pick(connector.value, [
		"connector_url",
		"connector_username",
		"connector_password",
		"connector_api_key",
		"connector_extra_data",
		"connector_file"
	]) as unknown as ConnectorForm
}

function getConnectorFormType(connector: Connector): ConnectorFormType {
	if (connector.connector_accepts_api_key) {
		return ConnectorFormType.TOKEN
	}
	if (connector.connector_accepts_file) {
		return ConnectorFormType.FILE
	}
	if (connector.connector_accepts_username_password) {
		return ConnectorFormType.CREDENTIALS
	}
	if (connector.connector_accepts_host_only) {
		return ConnectorFormType.HOST
	}
	return ConnectorFormType.UNKNOWN
}

function getConnectorFormOptions(connector: Connector): ConnectorFormOptions {
	const options: ConnectorFormOptions = {}

	if (connector.connector_accepts_extra_data) {
		options.extraData = true
	}

	return options
}

function saveConnector() {
	const typeForm = connectorTypeFormRef.value?.formRef
	if (!typeForm) return

	let messageSent = false

	typeForm.validate((errors?: Array<FormValidationError>) => {
		if (!errors) {
			if (formOptionsRef.value && formOptionsCheckRequired.value) {
				formOptionsRef.value.validate((errors?: Array<FormValidationError>) => {
					if (!errors) {
						configureConnector()
					} else {
						if (!messageSent) {
							message.warning("You must fill in the required fields correctly.")
						}
						return false
					}
				})
			} else {
				configureConnector()
			}
		} else {
			message.warning("You must fill in the required fields correctly.")
			messageSent = true
			return false
		}
	})
}

function closeForm(update: boolean) {
	emit("close", update)
}

interface SaveOutcome {
	verified: boolean
	message: string
}

// Always a PUT, or the file upload: no route serves a POST to `/connectors/{id}`, and `connector_configured` is
// set on every seeded connector anyway, so it can't tell a first save from a change. Both routes check the
// connection after saving and say what the check found.
async function send(payload: ConnectorRequestPayload): Promise<SaveOutcome> {
	if (payload instanceof FormData) {
		const res = await Api.connectors.upload(connector.value.id, payload)
		return { verified: !!res.data.connector_verified, message: res.data.message }
	}
	const res = await Api.connectors.update(connector.value.id, payload)
	return { verified: !!res.data.connector?.connector_verified, message: res.data.message }
}

function configureConnector() {
	loading.value = true

	const {
		connector_url,
		connector_username,
		connector_password,
		connector_api_key,
		connector_file,
		connector_extra_data
	} = connectorForm.value

	let requestPayload: ConnectorRequestPayload = {}

	if (connectorFormType.value === ConnectorFormType.HOST) {
		requestPayload = {
			connector_url
		}
	}
	if (connectorFormType.value === ConnectorFormType.TOKEN) {
		requestPayload = {
			connector_url,
			connector_api_key
		}
	}
	if (connectorFormType.value === ConnectorFormType.CREDENTIALS) {
		requestPayload = {
			connector_url,
			connector_username,
			connector_password
		}
	}
	if (connectorFormType.value === ConnectorFormType.FILE && connector_file) {
		const form = new FormData()
		form.append("file", new Blob([connector_file], { type: connector_file.type }), connector_file.name)
		requestPayload = form
	}
	if (connectorFormOptions.value.extraData) {
		if (requestPayload instanceof FormData) {
			requestPayload.append("connector_extra_data", connector_extra_data)
		} else {
			requestPayload.connector_extra_data = connector_extra_data
		}
	}

	send(requestPayload)
		.then(outcome => {
			if (outcome.verified) {
				message.success(outcome.message || "Connector saved and verified.")
			} else {
				message.warning(outcome.message || "Connector saved, but the check failed.", { duration: 10000 })
			}
			closeForm(true)
		})
		.catch(err => {
			message.error(
				getApiErrorMessage(err as ApiError) || "CoPilot couldn't save the connector. Please try again."
			)
			closeForm(false)
		})
		.finally(() => {
			loading.value = false
		})
}

onMounted(() => {
	setUpForm()
})
</script>
