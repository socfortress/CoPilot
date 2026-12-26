<template>
	<article :data-testid="`attack-surface-fix-${fixKey(fix)}`">
		<button
			type="button"
			class="hover:bg-secondary/50 flex w-full flex-wrap items-center gap-x-4 gap-y-1.5 px-4 py-3 text-left transition-colors xl:grid"
			:class="columns"
			:aria-expanded="open"
			:aria-controls="detailId"
			@click="open = !open"
		>
			<PriorityTag :priority="fix.priority" :change="fix.change" size="medium" class="shrink-0" />
			<span class="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1 max-xl:basis-3/5">
				<span class="text-default min-w-0 text-sm font-medium break-words">
					<AttackSurfaceSegments :segments="titleSegments(fix)" />
				</span>
				<template v-if="fix.software">
					<n-tag
						v-if="fix.software.kev"
						type="error"
						size="tiny"
						round
						title="On CISA's list of known exploited vulnerabilities"
					>
						{{ KEV_LABEL }}
					</n-tag>
					<AttackSurfaceSeverityTags :counts="fix.software.vulnerabilities" of="vulnerabilities" :room="2" />
					<span
						v-if="fix.epss !== null"
						class="text-secondary text-xs"
						:title="`The highest of them. ${EPSS_HINT}`"
					>
						EPSS {{ epssText(fix.epss) }}
					</span>
				</template>
				<n-tag v-else :type="SEVERITY_TAGS[fix.severity]" size="tiny" round :bordered="false">
					{{ SEVERITY_LABELS[fix.severity] }}
				</n-tag>
			</span>
			<Icon :name="open ? UpIcon : DownIcon" :size="16" class="text-secondary shrink-0 xl:order-last" />
			<span
				v-if="withCustomer"
				class="text-secondary min-w-0 truncate text-sm max-xl:basis-full"
				:title="fix.customer_code"
			>
				<AttackSurfaceText :text="fix.customer_name || fix.customer_code" />
			</span>
			<span class="flex min-w-0 flex-wrap items-baseline gap-x-1.5 text-sm">
				<span class="text-default min-w-0 font-mono break-all">
					<AttackSurfaceText :text="first.asset.value" />
				</span>
				<span class="text-secondary font-mono text-xs">{{ portText(first) }}</span>
				<span v-if="fix.places_total > 1" class="text-tertiary text-xs">
					and {{ (fix.places_total - 1).toLocaleString() }} more
				</span>
				<span v-if="level && fix.criticality_of" class="inline-flex min-w-0 flex-wrap items-center gap-x-1.5">
					<span
						v-if="fix.criticality_of !== first.asset.value"
						class="text-secondary min-w-0 font-mono text-xs break-all"
					>
						<AttackSurfaceText :text="fix.criticality_of" />
					</span>
					<CriticalityTag :criticality="level" />
				</span>
			</span>
			<span class="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-sm">
				<AttackSurfaceAgentNames v-if="fix.agents.length" :matches="fix.agents" :total="fix.agents_total">
					<template v-if="level && !fix.criticality_of" #first>
						<CriticalityTag :criticality="level" class="ml-1.5" />
					</template>
				</AttackSurfaceAgentNames>
				<span v-else class="text-tertiary text-xs">Server not known</span>
			</span>
			<span
				class="min-w-0 flex-wrap items-center gap-1.5 text-xs"
				:class="triage.length || people.length ? 'flex' : 'hidden xl:flex'"
			>
				<span
					v-for="{ status, on } of triage"
					:key="status"
					class="inline-flex flex-wrap items-center gap-x-1.5"
				>
					<n-tag :type="TRIAGE_TAGS[status]" size="tiny" round :bordered="false">
						{{ TRIAGE_LABELS[status] }}
					</n-tag>
					<span v-if="on" class="text-tertiary tabular-nums" :title="`${on} open ports`">{{ on }}</span>
				</span>
				<span v-if="people.length" class="text-secondary min-w-0 break-all">
					<AttackSurfaceSegments :segments="listOf(people)" />
				</span>
			</span>
		</button>
		<AttackSurfaceFixDetail v-if="open" :id="detailId" :fix @open-service="emit('open-service', $event)" />
	</article>
</template>

<script setup lang="ts">
// One thing to fix (#1468), in a row's room: how urgent, what, where and on which server. It opens to why it is that urgent
// and what to do.
import type { AttackSurfaceFix } from "@/types/attack-surface"
import { NTag } from "naive-ui"
import { computed, ref } from "vue"
import { normalizeCriticality } from "@/components/agents/assetContext/criticality"
import CriticalityTag from "@/components/agents/assetContext/CriticalityTag.vue"
import Icon from "@/components/common/Icon.vue"
import PriorityTag from "@/components/incidentManagement/alerts/PriorityTag.vue"
import { listOf, portText, SEVERITY_LABELS, SEVERITY_TAGS, TRIAGE_LABELS, TRIAGE_TAGS } from "./attackSurface"
import AttackSurfaceAgentNames from "./AttackSurfaceAgentNames.vue"
import AttackSurfaceFixDetail from "./AttackSurfaceFixDetail.vue"
import AttackSurfaceSegments from "./AttackSurfaceSegments.vue"
import AttackSurfaceSeverityTags from "./AttackSurfaceSeverityTags.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import { assignees, fixKey, titleSegments, triageTags } from "./fixes"
import { EPSS_HINT, epssText, KEV_LABEL } from "./software"

const { fix, withCustomer = false } = defineProps<{
	fix: AttackSurfaceFix
	/** The grid that the list's head has too. */
	columns: string
	/** Say whose it is: the list is of several customers. */
	withCustomer?: boolean
}>()
const emit = defineEmits<{ (e: "open-service", serviceId: number): void }>()

const UpIcon = "carbon:chevron-up"
const DownIcon = "carbon:chevron-down"

const open = ref(false)

const detailId = computed(() => `attack-surface-fix-detail-${fixKey(fix)}`)
const first = computed(() => fix.places[0])
const level = computed(() => normalizeCriticality(fix.criticality))
const triage = computed(() => triageTags(fix))
const people = computed(() => assignees(fix.places))
</script>
