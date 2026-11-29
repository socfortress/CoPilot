<template>
	<div class="flex flex-col gap-4">
		<p>{{ message }}</p>

		<n-alert v-for="warning of warnings" :key="warning" type="warning" show-icon>
			{{ warning }}
		</n-alert>

		<ol class="flex list-decimal flex-col gap-3 pl-5 text-sm">
			<li v-if="startCommand" class="flex flex-col gap-1">
				<span>Start the connector on the CoPilot host</span>
				<CodeSource :code="startCommand" lang="bash" text />
			</li>
			<li v-if="receiverUrl" class="flex flex-col gap-1" data-testid="bitdefender-receiver">
				<span>
					Make sure GravityZone can reach the connector at this address (port forwarded to the CoPilot host,
					GravityZone's IP addresses allowed)
				</span>
				<bdi class="font-mono">{{ receiverUrl }}</bdi>
			</li>
			<li>
				Then use
				<strong>Send to GravityZone</strong>
				on this integration: GravityZone checks the connector before it saves the push settings, so the
				connector must be up first.
			</li>
		</ol>
	</div>
</template>

<script setup lang="ts">
import { NAlert } from "naive-ui"
import { computed } from "vue"
import CodeSource from "@/components/common/CodeSource.vue"

const {
	message,
	warnings = [],
	composeFile = null,
	receiverUrl = null
} = defineProps<{
	message: string
	warnings?: string[]
	composeFile?: string | null
	receiverUrl?: string | null
}>()

const startCommand = computed(() => (composeFile ? `docker compose -f ${composeFile} up -d` : ""))
</script>
