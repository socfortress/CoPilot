<template>
	<n-button size="tiny" secondary :disabled="saving" data-testid="attack-surface-agent-choose" @click="open()">
		<template #icon><Icon :name="AgentIcon" :size="12" /></template>
		{{ port ? "Choose the agent…" : "Choose the agent for every port…" }}
	</n-button>
	<n-modal
		v-model:show="shown"
		preset="card"
		title="Choose the agent"
		:style="{ width: 'min(560px, 96vw)' }"
		:mask-closable="!saving"
		:closable="!saving"
		data-testid="attack-surface-agent-chooser"
	>
		<div class="flex flex-col gap-4">
			<p class="text-secondary m-0 text-sm">
				<AttackSurfaceSegments :segments="question" />
			</p>
			<n-radio-group v-if="port" :value="reach" name="attack-surface-agent-reach" @update:value="setReach">
				<div class="flex flex-col gap-1.5">
					<n-radio value="port">For {{ portText(port) }} only</n-radio>
					<n-radio value="every">
						For every port of this {{ asset.kind === "ip" ? "address" : "name" }}
					</n-radio>
				</div>
			</n-radio-group>
			<n-select
				v-model:value="chosen"
				:options
				:render-label
				:loading="reading"
				multiple
				filterable
				clearable
				placeholder="Search the customer's agents"
				aria-label="Agents"
				data-testid="attack-surface-agent-select"
			/>
			<n-alert v-if="problem" type="error" :bordered="false">{{ problem }}</n-alert>
			<n-alert v-if="meanwhile" type="warning" :bordered="false" data-testid="attack-surface-agent-meanwhile">
				<AttackSurfaceSegments :segments="meanwhile" />
			</n-alert>
			<div
				v-if="hints.length"
				class="text-secondary flex flex-col gap-1 text-xs break-words"
				data-testid="attack-surface-agent-hints"
			>
				<span v-for="(hint, index) of hints" :key="index"><AttackSurfaceSegments :segments="hint" /></span>
			</div>
		</div>
		<template #footer>
			<div class="flex justify-end gap-2">
				<n-button :disabled="saving" @click="shown = false">Cancel</n-button>
				<n-button
					type="primary"
					:disabled="!changed || tooMany"
					:loading="saving"
					data-testid="attack-surface-agent-save"
					@click="save()"
				>
					Save
				</n-button>
			</div>
		</template>
	</n-modal>
</template>

<script setup lang="ts">
// Says by hand which agents answer on a port, or on every port of an asset (#1468). What a person says outweighs what
// CoPilot finds, and nobody chosen leaves it to CoPilot again. A save replaces all that was said there, so the dialog
// says whom it takes the place of, and which ports it doesn't reach.
import type { SelectOption } from "naive-ui"
import type { AgentScope, SayAgents } from "./agents"
import type { Segment } from "./attackSurface"
import type { AttackSurfaceAssetDetail, ExposedAgent, Transport } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { NAlert, NButton, NModal, NRadio, NRadioGroup, NSelect } from "naive-ui"
import { computed, h, ref, shallowRef } from "vue"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { getApiErrorMessage } from "@/utils"
import {
	agentKey,
	MAX_AGENTS,
	namedFor,
	nameSegments,
	replacedSegments,
	untouchedText,
	withChosen
} from "./agents"
import { portText } from "./attackSurface"
import AttackSurfaceSegments from "./AttackSurfaceSegments.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"

const {
	asset,
	port = null,
	saving,
	say
} = defineProps<{
	asset: AttackSurfaceAssetDetail
	/** The port it was opened from; none is every port. */
	port?: { transport: Transport; port: number } | null
	saving: boolean
	say: SayAgents
}>()

type Listed = Pick<ExposedAgent, "agent_id" | "hostname" | "os">

const AgentIcon = "carbon:police"

const shown = ref(false)
const reading = ref(false)
const problem = ref<string | null>(null)
const agents = shallowRef<Listed[]>([])
const reach = ref<"port" | "every">("port")
/** `agentKey`s. */
const chosen = ref<string[]>([])
/** Those named there when the dialog began with them: a difference since is someone else's. */
const atFirst = ref<string[]>([])

const scope = computed<AgentScope>(() => (reach.value === "port" ? port : null))
const set = computed(() => namedFor(asset.agent_decisions, scope.value))
const before = computed(() => set.value.map(agentKey))
/** The customer's agents, and those of what was said, which show even while the list can't be read. */
const byKey = computed(
	() =>
		new Map<string, Listed>(
			[...asset.agent_decisions.map(decision => decision.agent), ...agents.value].map(agent => [
				agentKey(agent),
				agent
			])
		)
)
const picked = computed(() => chosen.value.map(key => byKey.value.get(key)).filter(agent => agent !== undefined))
const options = computed<SelectOption[]>(() =>
	agents.value.map(agent => ({ value: agentKey(agent), label: `${agent.hostname} ${agent.agent_id}` }))
)
const changed = computed(() => !sameKeys(chosen.value, before.value))
/** Those picked, and those ruled out, who stay so. */
const toSay = computed(() => withChosen(asset.agent_decisions, scope.value, picked.value))
const tooMany = computed(() => toSay.value.length > MAX_AGENTS)
const question = computed<Segment[]>(() => [
	{ text: `Which of the customer's agents answers on ${scope.value ? portText(scope.value) : "every port"} of ` },
	{ text: asset.value, untrusted: true },
	{ text: "? What you say counts over what CoPilot finds." }
])
/** What someone else set there while the dialog was open. A save that comes too late reads it. */
const meanwhile = computed<Segment[] | null>(() => {
	if (!changed.value || sameKeys(atFirst.value, before.value)) return null
	return set.value.length
		? [
				{ text: "Meanwhile someone else chose " },
				...nameSegments(set.value),
				{ text: ". Saving puts your choice in place of that." }
			]
		: [{ text: "Meanwhile someone else took back what was set here. Saving sets your choice." }]
})
const hints = computed<Segment[][]>(() => {
	if (tooMany.value) {
		const room = MAX_AGENTS - (toSay.value.length - picked.value.length)
		return [[{ text: `Choose at most ${room} agents.` }]]
	}
	const decisions = asset.agent_decisions
	if (!picked.value.length) {
		if (!before.value.length) return []
		const others = scope.value && namedFor(decisions, null).length
		return [[{ text: `Nobody chosen leaves it to ${others ? "what is set for every port" : "CoPilot"} again.` }]]
	}
	const what = scope.value ? `On ${portText(scope.value)}, your choice` : "Your choice"
	const replaced = meanwhile.value ? null : replacedSegments(what, decisions, scope.value, picked.value)
	const untouched = scope.value ? null : untouchedText(decisions, picked.value)
	const several = "Several agents are right for a port that a load balancer spreads over them."
	return [
		replaced,
		untouched && [{ text: untouched }],
		picked.value.length > 1 && [{ text: several }]
	].filter(hint => !!hint)
})

function sameKeys(a: string[], b: string[]): boolean {
	return a.length === b.length && a.every(key => b.includes(key))
}

/** The host name is what the endpoint reported: text, its hidden characters shown. */
function renderLabel(option: SelectOption) {
	const agent = byKey.value.get(String(option.value))
	if (!agent) return String(option.label ?? option.value)
	return h("span", { class: "inline-flex items-baseline gap-2" }, [
		h(AttackSurfaceText, { text: agent.hostname }),
		h(
			"span",
			{ class: "text-tertiary text-xs" },
			agent.os ? [agent.agent_id, " · ", h(AttackSurfaceText, { text: agent.os })] : agent.agent_id
		)
	])
}

/** What was picked stays when the reach changes. What was only shown makes way for what is set there. */
function setReach(value: "port" | "every") {
	const picks = changed.value ? chosen.value : null
	reach.value = value
	begin(picks)
}

/** Begin with who is named there, or with these. */
function begin(picks: string[] | null = null) {
	atFirst.value = before.value
	chosen.value = picks ?? [...before.value]
}

function open() {
	reach.value = "port"
	begin()
	shown.value = true
	void readAgents()
}

async function readAgents() {
	reading.value = true
	problem.value = null
	try {
		const res = await Api.agents.getAgents({ customerCodes: [asset.customer_code] })
		agents.value = [...res.data.agents].sort((a, b) => a.hostname.localeCompare(b.hostname))
	} catch (err) {
		problem.value = getApiErrorMessage(err as ApiError) || "The customer's agents couldn't be read."
	} finally {
		reading.value = false
	}
}

async function save() {
	if (await say(scope.value, toSay.value)) shown.value = false
}
</script>
