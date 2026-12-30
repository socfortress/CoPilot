<template>
	<div class="flex flex-col gap-1">
		<n-card v-if="!showSource" content-class="p-0!" embedded class="overflow-hidden">
			<div v-shiki="{ lang }" class="scrollbar-styled code-bg-transparent overflow-hidden">
				<!-- Always text, never HTML: it can be somebody else's (a log line, an attacker's script). -->
				<pre>{{ source }}</pre>
			</div>
		</n-card>

		<n-input
			v-if="showSource"
			:value="source"
			type="textarea"
			readonly
			:placeholder="$t('common.codeSource.empty')"
			size="large"
			:autosize="{
				minRows: 3,
				maxRows: 18
			}"
		/>

		<div v-if="$slots.extra || showToggleButton" class="flex items-center justify-between gap-2">
			<div>
				<slot name="extra" />
			</div>

			<div v-if="showToggleButton" class="flex justify-end">
				<n-button quaternary size="tiny" @click="showSource = !showSource">
					{{ $t("common.codeSource.toggle") }}
				</n-button>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import type { SafeAny } from "@/types/utils"
import { NButton, NCard, NInput } from "naive-ui"
import { computed, ref } from "vue"
import vShiki from "@/directives/v-shiki"

const {
	code,
	lang,
	showToggleButton = true
} = defineProps<{
	code: string | object | number | SafeAny[]
	lang?: string
	showToggleButton?: boolean
}>()

const showSource = ref(false)
const source = computed(() =>
	typeof code === "string" || typeof code === "number" ? `${code}` : JSON.stringify(code, null, "\t")
)
</script>
