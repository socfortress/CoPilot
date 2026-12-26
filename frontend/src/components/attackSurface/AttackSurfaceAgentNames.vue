<template>
	<span class="inline-flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-1" data-testid="attack-surface-agent-names">
		<span v-for="(agent, index) of shown.agents" :key="agentKey(agent)" class="min-w-0 break-all">
			<RouterLink
				v-if="linked"
				:to="{ name: 'Agent', params: { id: agent.agent_id } }"
				class="text-primary hover:underline"
			>
				<AttackSurfaceText :text="agent.hostname" />
			</RouterLink>
			<AttackSurfaceText v-else :text="agent.hostname" />
			<slot v-if="!index" name="first" />
			<template v-if="index < shown.agents.length - 1">,</template>
		</span>
		<span v-if="shown.more" class="text-tertiary text-xs">and {{ shown.more }} more</span>
		<n-tag v-if="shown.suggested" size="tiny" round :bordered="false" title="It counts once someone confirms it">
			suggested
		</n-tag>
	</span>
</template>

<script setup lang="ts">
// The agents behind a port, in a row's room (#1468): those that count, or else those suggested. For a port that has
// some: a row says in its own words that nobody knows one.
import type { AgentMatch } from "@/types/attack-surface"
import { NTag } from "naive-ui"
import { computed } from "vue"
import { RouterLink } from "vue-router"
import { agentKey, shownAgents } from "./agents"
import AttackSurfaceText from "./AttackSurfaceText.vue"

const {
	matches,
	linked = false,
	room = 2,
	total = undefined
} = defineProps<{
	matches: Pick<AgentMatch, "agent" | "state">[]
	/** Link each to its page. Not in a row that is a button itself. */
	linked?: boolean
	/** How many to name. */
	room?: number
	/** How many there are, when not all of them are given. */
	total?: number
}>()

defineSlots<{
	/** What is said of the first one only, beside its name. */
	first?: () => unknown
}>()

const shown = computed(() => shownAgents(matches, room, total))
</script>
