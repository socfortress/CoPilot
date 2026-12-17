<template>
	<div class="relative flex shrink-0 flex-col overflow-hidden">
		<!-- Never squeezed by the messages above: the box grows with its lines (up to maxRows), all of them shown. -->
		<div
			v-if="!!editMessageBody"
			class="bg-secondary hover:text-primary mb-2 flex cursor-pointer items-center gap-2 rounded-lg px-2 py-2 text-sm transition-colors duration-200"
			@click="handleCancelEdit()"
		>
			<Icon name="carbon:close" :size="20" />
			<div>Edit message</div>
		</div>
		<n-input
			v-model:value="input"
			class="pt-1 pb-9"
			type="textarea"
			placeholder="Ask Talon..."
			:autosize="{
				minRows: 3,
				maxRows: 18
			}"
			:input-props="{ 'aria-describedby': hintId }"
			data-testid="talon-chat-input"
			@keydown="onKeydown"
		/>
		<div class="absolute right-0 bottom-0 left-0 flex items-center justify-between p-2 pr-3">
			<div class="flex items-center gap-2.5">
				<n-button size="tiny" secondary :loading="resetting" :disabled="resetting" @click="clearChat()">
					<template #icon>
						<Icon name="mdi:broom" />
					</template>
					New session
				</n-button>
				<n-tooltip v-if="contextLabel" trigger="hover">
					<template #trigger>
						<span
							class="text-tertiary cursor-default font-mono text-xs"
							:class="{ 'text-warning': contextHeavy }"
						>
							{{ contextLabel }}
						</span>
					</template>
					Talon is carrying {{ contextTokens?.toLocaleString() }} tokens of conversation.
					{{
						contextHeavy
							? "Replies get slower and more expensive as this grows — start a new session to reset it."
							: "Starting a new session resets it."
					}}
				</n-tooltip>
			</div>
			<div class="flex min-w-0 items-center gap-2.5">
				<span
					:id="hintId"
					class="text-tertiary hidden truncate text-xs sm:block"
					data-testid="talon-chat-send-hint"
				>
					{{ loading ? SEND_HINT_STREAMING : SEND_HINT }}
				</span>
				<n-button
					circle
					size="small"
					secondary
					:type="isFormValid ? 'primary' : undefined"
					:disabled="!isFormValid && !loading"
					data-testid="talon-chat-send"
					@click="loading ? stop() : send()"
				>
					<Icon :name="loading ? 'carbon:stop-filled-alt' : 'carbon:arrow-up'" />
				</n-button>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import _trim from "lodash/trim"
import { NButton, NInput, NTooltip } from "naive-ui"
import { computed, toRefs, useId } from "vue"
import Icon from "@/components/common/Icon.vue"
import { SEND_HINT, SEND_HINT_STREAMING, sendsMessage } from "./composerKeys"

export interface Message {
	input: string
}

const props = defineProps<{
	loading?: boolean
	editMessageBody?: string | null
	resetting?: boolean
	/** Size of the conversation Talon is carrying, in tokens. */
	contextTokens?: number | null
}>()

const emit = defineEmits<{
	(e: "message", value: Message): void
	(e: "stop"): void
	(e: "cancel-edit"): void
	(e: "clear-chat"): void
}>()

const { loading, editMessageBody, resetting, contextTokens } = toRefs(props)

// Past roughly this size, replies noticeably slow down. Advisory, not a limit.
const HEAVY_CONTEXT_TOKENS = 300_000

const contextHeavy = computed(() => (contextTokens.value ?? 0) >= HEAVY_CONTEXT_TOKENS)
const contextLabel = computed(() => {
	const tokens = contextTokens.value
	if (!tokens) return null
	return `context ${tokens >= 1000 ? `${Math.round(tokens / 1000)}k` : tokens}`
})
const input = defineModel<string | null>("input", { default: null })
// The send hint describes the composer, for screen readers too (it is hidden on narrow screens).
const hintId = `talon-chat-send-hint-${useId()}`
const isFormValid = computed(() => !!_trim(input.value || ""))

function reset() {
	input.value = null
}

function send() {
	// While Talon answers, the button stops the reply; nothing sends, and the text stays.
	if (loading.value || !isFormValid.value || !input.value) return
	emit("message", {
		input: input.value
	})

	reset()
}

/** Enter sends, Shift+Enter writes a new line (#1442, `composerKeys`). */
function onKeydown(event: KeyboardEvent) {
	if (!sendsMessage(event)) return
	event.preventDefault()
	send()
}

function stop() {
	emit("stop")
}

function handleCancelEdit() {
	emit("cancel-edit")
	reset()
}

function clearChat() {
	emit("clear-chat")
}
</script>
