<template>
	<div class="page">
		<div class="mb-10 flex flex-wrap items-start justify-between gap-10">
			<div class="flex flex-col gap-2 sm:flex-1">
				<h1>Criticality rules</h1>
				<p class="text-secondary text-sm">
					A rule gives a criticality to every agent with one of its tags. A level someone set by hand always
					stays: rules only decide for agents that are Not set. If several rules match an agent, it gets the
					highest level, and once none does, it's Not set again.
					<br />
					Switching, editing or deleting a rule first shows you which agents and open alerts change.
				</p>
			</div>

			<n-button size="small" type="primary" class="shrink-0" data-testid="rule-add" @click="open('edit')">
				<template #icon>
					<Icon :name="AddIcon" :size="14" />
				</template>
				Add rule
			</n-button>
		</div>

		<n-spin :show="loading">
			<div class="min-h-48">
				<n-alert v-if="failure" type="error" :bordered="false" data-testid="rules-failure">
					<div class="flex flex-wrap items-center justify-between gap-3">
						<span>{{ failure }}</span>
						<n-button size="small" @click="load()">Try again</n-button>
					</div>
				</n-alert>
				<div v-else-if="rules.length" class="flex flex-col gap-2">
					<RuleCard v-for="rule of rules" :key="rule.id" :rule @change="open($event, rule)" />
				</div>
				<n-empty v-else-if="!loading" description="No rules yet" class="h-48 justify-center" />
			</div>
		</n-spin>

		<RuleModal
			v-model:show="showModal"
			:rule="opened.rule"
			:action="opened.action"
			:automatic-tags
			@changed="load()"
		/>
	</div>
</template>

<script setup lang="ts">
// The rules that set the agents' criticality by their tags (#1434). One list for every customer, for admins.
import type { RuleAction } from "@/components/agents/criticalityRules/rules"
import type { AssetTag } from "@/types/agents"
import type { ApiError } from "@/types/common"
import type { CriticalityRule } from "@/types/criticality-rules"
import { NAlert, NButton, NEmpty, NSpin } from "naive-ui"
import { onBeforeMount, shallowRef } from "vue"
import Api from "@/api"
import RuleCard from "@/components/agents/criticalityRules/RuleCard.vue"
import RuleModal from "@/components/agents/criticalityRules/RuleModal.vue"
import Icon from "@/components/common/Icon.vue"
import { getApiErrorMessage } from "@/utils"

const AddIcon = "carbon:add-alt"

const rules = shallowRef<CriticalityRule[]>([])
const automaticTags = shallowRef<AssetTag[]>([])
const loading = shallowRef(false)
const failure = shallowRef<string | null>(null)
const showModal = shallowRef(false)
const opened = shallowRef<{ action: RuleAction; rule: CriticalityRule | null }>({ action: "edit", rule: null })

function open(action: RuleAction, rule: CriticalityRule | null = null) {
	opened.value = { action, rule }
	showModal.value = true
}

async function load() {
	loading.value = true
	try {
		const res = await Api.criticalityRules.list()
		rules.value = res.data.rules
		automaticTags.value = res.data.automatic_tags
		failure.value = null
	} catch (err) {
		failure.value = getApiErrorMessage(err as ApiError) || "Couldn't read the criticality rules"
	} finally {
		loading.value = false
	}
}

onBeforeMount(load)
</script>
