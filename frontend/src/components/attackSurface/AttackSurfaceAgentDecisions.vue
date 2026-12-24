<template>
	<ul class="border-default divide-border m-0 flex list-none flex-col divide-y overflow-hidden rounded-lg border p-0">
		<li
			v-for="decision of decisions"
			:key="`${agentKey(decision.agent)} ${decision.transport} ${decision.port}`"
			class="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2"
			data-testid="attack-surface-agent-decision"
		>
			<span class="text-default min-w-0 text-sm break-words">
				<AttackSurfaceSegments :segments="decisionSegments(decision)" />
			</span>
			<span class="text-tertiary text-xs" :title="dateText(decision.decided_at, dFormats.datetime)">
				<template v-if="decision.decided_by_username">
					by
					<AttackSurfaceText :text="decision.decided_by_username" />
				</template>
				{{ dayjs(decision.decided_at).fromNow() }}
			</span>
			<n-button
				size="tiny"
				secondary
				class="ml-auto"
				:disabled="saving"
				data-testid="attack-surface-agent-take-back"
				@click="takeBack(decision)"
			>
				Take back
			</n-button>
		</li>
	</ul>
</template>

<script setup lang="ts">
// What people said about which agents answer on an asset's ports (#1468), each with a way to take it back.
import type { SayAgents } from "./agents"
import type { AgentDecision } from "@/types/attack-surface"
import { NButton } from "naive-ui"
import { useSettingsStore } from "@/stores/settings"
import dayjs from "@/utils/dayjs"
import { agentKey, decidedFor, decisionSegments, withoutSaid } from "./agents"
import AttackSurfaceSegments from "./AttackSurfaceSegments.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import { dateText } from "./format"

const { decisions, all, saving, say } = defineProps<{
	/** Those to list. */
	decisions: AgentDecision[]
	/** Everything said of the asset: a save sends all that is said of a port. */
	all: AgentDecision[]
	saving: boolean
	say: SayAgents
}>()

const dFormats = useSettingsStore().dateFormat

function takeBack(decision: AgentDecision) {
	const scope = decidedFor(decision)
	void say(scope, withoutSaid(all, scope, decision.agent))
}
</script>
