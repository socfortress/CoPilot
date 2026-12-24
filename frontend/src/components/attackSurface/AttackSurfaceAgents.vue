<template>
	<section class="flex flex-col gap-2" data-testid="attack-surface-agents">
		<div class="flex min-h-6 flex-wrap items-center gap-2">
			<span :class="SECTION_LABEL">Agent</span>
			<AttackSurfaceAgentChooser v-if="asset" :asset :port :saving :say />
		</div>

		<p v-if="!matches.length" class="text-secondary m-0 text-sm" data-testid="attack-surface-agents-none">
			CoPilot knows no agent behind this port. It can be a device without one, such as a firewall or a printer.
		</p>
		<p v-else-if="note" class="text-secondary m-0 text-sm">{{ note }}</p>

		<ul
			v-if="matches.length"
			class="border-default divide-border m-0 flex list-none flex-col divide-y overflow-hidden rounded-lg border p-0"
		>
			<li
				v-for="match of matches"
				:key="agentKey(match.agent)"
				class="flex flex-col gap-1.5 px-3 py-2.5"
				data-testid="attack-surface-agent"
			>
				<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
					<RouterLink
						:to="{ name: 'Agent', params: { id: match.agent.agent_id } }"
						class="text-primary min-w-0 font-medium break-all hover:underline"
					>
						<AttackSurfaceText :text="match.agent.hostname" />
					</RouterLink>
					<CriticalityTag :criticality="normalizeCriticality(match.agent.criticality)" />
					<span v-if="match.agent.os" class="text-tertiary text-xs">
						<AttackSurfaceText :text="match.agent.os" />
					</span>
					<n-tag v-if="match.state === 'suggested'" size="tiny" round :bordered="false">suggested</n-tag>
				</div>
				<span class="text-default text-sm break-words" data-testid="attack-surface-agent-reason">
					<AttackSurfaceSegments :segments="reasonSegments(match, when)" />
				</span>
				<span
					v-if="doubtSegments(match)"
					class="text-secondary text-sm break-words"
					data-testid="attack-surface-agent-doubt"
				>
					<AttackSurfaceSegments :segments="doubtSegments(match) ?? []" />
				</span>
				<span v-if="ages(match)" class="text-tertiary text-xs">{{ ages(match) }}</span>
				<span
					v-if="makesWay(match)"
					class="text-secondary text-sm break-words"
					data-testid="attack-surface-agent-replaces"
				>
					<AttackSurfaceSegments :segments="makesWay(match) ?? []" />
				</span>
				<div v-if="asset" class="flex flex-wrap gap-1.5">
					<n-button
						v-for="action of actionsFor(match, asset.agent_decisions, port)"
						:key="action.key"
						size="tiny"
						secondary
						:type="action.key === 'confirm' ? 'primary' : 'default'"
						:disabled="saving"
						:data-testid="`attack-surface-agent-${action.key}`"
						@click="say(action.scope, action.agents)"
					>
						{{ action.label }}
					</n-button>
				</div>
			</li>
		</ul>

		<template v-if="asset && ruledOut.length">
			<span class="text-secondary text-xs">Ruled out by hand</span>
			<AttackSurfaceAgentDecisions :decisions="ruledOut" :all="asset.agent_decisions" :saving :say />
		</template>
	</section>
</template>

<script setup lang="ts">
// The agents behind one open port (#1468): which, why CoPilot takes them for it, what speaks against it, and a
// person's word on each. A suggestion counts once someone confirms it.
import type { SayAgents } from "./agents"
import type { Segment } from "./attackSurface"
import type { AgentMatch, AttackSurfaceAssetDetail, AttackSurfaceService } from "@/types/attack-surface"
import { NButton, NTag } from "naive-ui"
import { computed } from "vue"
import { RouterLink } from "vue-router"
import { normalizeCriticality } from "@/components/agents/assetContext/criticality"
import CriticalityTag from "@/components/agents/assetContext/CriticalityTag.vue"
import { SECTION_LABEL } from "@/components/common/section-label"
import { useSettingsStore } from "@/stores/settings"
import dayjs from "@/utils/dayjs"
import {
	actionsFor,
	agentKey,
	agentsNote,
	decisionsFor,
	doubtSegments,
	isOld,
	isSilent,
	namedFor,
	reasonSegments,
	replacedSegments,
	scopeOf
} from "./agents"
import AttackSurfaceAgentChooser from "./AttackSurfaceAgentChooser.vue"
import AttackSurfaceAgentDecisions from "./AttackSurfaceAgentDecisions.vue"
import AttackSurfaceSegments from "./AttackSurfaceSegments.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import { dateText } from "./format"

const { service, asset, saving, say } = defineProps<{
	service: AttackSurfaceService
	/** The service's asset, with what people said about its agents. Null until it is read. */
	asset: AttackSurfaceAssetDetail | null
	saving: boolean
	say: SayAgents
}>()

const dFormats = useSettingsStore().dateFormat

const port = computed(() => scopeOf(service))
/** As the asset has them, which a saved word changes. */
const matches = computed(() => asset?.services.find(one => one.id === service.id)?.agents ?? service.agents)
const note = computed(() => agentsNote(matches.value))
const ruledOut = computed(() =>
	decisionsFor(asset?.agent_decisions ?? [], port.value).filter(decision => !decision.is_match)
)

function when(value: string): string {
	return dateText(value, dFormats.datetime)
}

function ages(match: AgentMatch): string {
	const parts: string[] = []
	if (isOld(match)) parts.push(`Last seen to hold ${dayjs(match.confirmed_at).fromNow()}.`)
	if (isSilent(match.agent)) parts.push(`Wazuh last heard from this agent ${dayjs(match.agent.last_seen).fromNow()}.`)
	return parts.join(" ")
}

/** Who no longer answers on the port once a suggestion is confirmed: those only set for every port. */
function makesWay(match: AgentMatch): Segment[] | null {
	if (!asset || match.state !== "suggested") return null
	const named = [...namedFor(asset.agent_decisions, port.value), match.agent]
	return replacedSegments("On this port, confirming it", asset.agent_decisions, port.value, named)
}
</script>
