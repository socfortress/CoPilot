<template>
	<div class="flex flex-col gap-4" data-testid="deployment-view">
		<div class="flex flex-col gap-2">
			<div class="flex flex-wrap items-center gap-2">
				<n-tag
					:bordered="false"
					:type="DEPLOYMENT_STATES[deployment.state].tone"
					data-testid="deployment-state"
				>
					<template #icon>
						<Icon :name="DEPLOYMENT_STATES[deployment.state].icon" :size="14" />
					</template>
					{{ DEPLOYMENT_STATES[deployment.state].label }}
				</n-tag>
				<span class="text-secondary font-mono text-xs">{{ deployment.id }}</span>
			</div>
			<div class="text-sm" data-testid="deployment-message">{{ deployment.message }}</div>
			<div class="text-secondary text-xs" data-testid="deployment-meta">{{ meta }}</div>
		</div>

		<section>
			<div class="mb-2 font-semibold">Steps</div>
			<ol class="flex flex-col gap-1.5" data-testid="deployment-steps">
				<li v-for="(step, i) of deployment.steps" :key="i" class="flex items-start gap-2 text-sm">
					<Icon
						:name="STEP_STATUSES[step.status].icon"
						:size="16"
						class="mt-0.5 shrink-0"
						:class="[STEP_CLASS[step.status]]"
					/>
					<div class="min-w-0 grow">
						<span class="me-1 font-medium">{{ stepLabel(step.name) }}</span>
						<span class="text-secondary">· {{ STEP_STATUSES[step.status].label }}</span>
						<div v-if="step.detail" class="text-secondary text-xs break-words">{{ step.detail }}</div>
					</div>
					<span class="text-secondary shrink-0 text-xs">{{ formatDate(step.at, dFormats.timesec) }}</span>
				</li>
			</ol>
		</section>

		<n-alert
			v-if="deployment.rollback"
			:type="deployment.rollback.ok ? 'info' : 'error'"
			:bordered="false"
			:title="deployment.rollback.ok ? 'The files were put back' : 'The files couldn\'t all be put back'"
			data-testid="deployment-rollback"
		>
			<div>{{ deployment.rollback.detail }}</div>
			<ul v-if="changedOnDisk.length" class="mt-1 list-disc pl-4 font-mono text-xs">
				<li v-for="file of changedOnDisk" :key="file.path">{{ file.path }}</li>
			</ul>
		</n-alert>

		<section v-if="deployment.load_messages.length" data-testid="deployment-load-messages">
			<div class="mb-1 font-semibold">What logtest reported loading the rules</div>
			<div class="text-secondary mb-2 text-xs">Only messages that weren't there before this change.</div>
			<pre class="bg-secondary max-h-60 overflow-auto rounded p-2 text-xs whitespace-pre-wrap">{{
				deployment.load_messages.join("\n")
			}}</pre>
		</section>
		<section v-if="deployment.log_warnings.length" data-testid="deployment-log-warnings">
			<div class="mb-1 font-semibold">What analysisd logged after the restart</div>
			<pre class="bg-secondary max-h-60 overflow-auto rounded p-2 text-xs whitespace-pre-wrap">{{
				deployment.log_warnings.join("\n")
			}}</pre>
		</section>

		<section v-if="deployment.files.length">
			<div class="mb-2 font-semibold">Files</div>
			<ul class="flex flex-col gap-1 text-sm" data-testid="deployment-files">
				<li v-for="file of deployment.files" :key="file.dir + file.name" class="flex flex-wrap gap-x-2">
					<span class="font-mono break-all">{{ file.dir }}/{{ file.name }}</span>
					<span class="text-secondary text-xs">{{ fileText(file) }}</span>
				</li>
			</ul>
		</section>
	</div>
</template>

<script setup lang="ts">
import type { Deployment, DeploymentFile, DeploymentStep } from "@/types/wazuh-rule-packs"
import { NAlert, NTag } from "naive-ui"
import { computed } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useSettingsStore } from "@/stores/settings"
import { formatDate } from "@/utils/format"
import { DEPLOYMENT_STATES, STEP_STATUSES, stepLabel } from "./deploy"

const props = defineProps<{ deployment: Deployment }>()

const STEP_CLASS: Record<DeploymentStep["status"], string> = {
	running: "text-info animate-pulse",
	done: "text-success",
	failed: "text-error",
	skipped: "text-secondary"
}

const dFormats = useSettingsStore().dateFormat

const changedOnDisk = computed(() => props.deployment.rollback?.on_disk.filter(f => !f.as_it_was) ?? [])

// Whole sentences built here: Prettier puts text that follows an element on a line of its own.
const meta = computed(() => {
	const d = props.deployment
	const what =
		d.kind === "rollback" ? `Rollback of ${d.rollback_of}` : `Deploy of ${d.packs.join(", ") || "single files"}`
	const parts = [what]
	if (d.release_sequence !== null) parts.push(`release ${d.release_sequence}`)
	if (d.requested_by) parts.push(`by ${d.requested_by}`)
	parts.push(`started ${formatDate(d.started_at, dFormats.datetime)}`)
	if (d.finished_at) parts.push(`finished ${formatDate(d.finished_at, dFormats.datetime)}`)
	if (d.nodes.length) parts.push(`${d.clustered ? "nodes" : "node"} ${d.nodes.join(", ")}`)
	if (d.rolled_back_by) parts.push(`rolled back by ${d.rolled_back_by}`)
	return parts.join(" · ")
})

function short(sha: string | null): string {
	return sha ? sha.slice(0, 12) : "absent"
}

function fileText(file: DeploymentFile): string {
	const action = file.action === "write" ? "written" : "deleted"
	return `${action}: ${short(file.before_sha256)} → ${short(file.after_sha256)}`
}
</script>
