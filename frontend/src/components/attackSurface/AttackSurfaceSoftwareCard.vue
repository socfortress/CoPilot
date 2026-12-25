<template>
	<article
		class="border-default flex flex-col overflow-hidden rounded-lg border"
		data-testid="attack-surface-software-card"
	>
		<div class="flex flex-col gap-1.5 px-3 py-2.5">
			<div class="flex flex-wrap items-center gap-x-2 gap-y-1">
				<span class="text-default min-w-0 font-medium break-words" data-testid="attack-surface-software-name">
					<AttackSurfaceSegments
						:segments="software ? softwareSegments(software) : [{ text: 'Not known' }]"
					/>
				</span>
				<span v-if="named" class="text-tertiary min-w-0 text-xs break-all">
					on
					<AttackSurfaceText :text="on.hostname" />
				</span>
				<AttackSurfaceSeverityTags
					v-if="software && totalOf(software.vulnerabilities)"
					class="sm:ml-auto"
					:counts="software.vulnerabilities"
					of="vulnerabilities"
				/>
			</div>
			<p v-if="!software" class="text-secondary m-0 text-sm">
				CoPilot hasn't looked at this agent's software yet. It does every half hour.
			</p>
			<template v-else>
				<p class="text-secondary m-0 text-sm break-words" data-testid="attack-surface-software-how">
					<AttackSurfaceSegments
						:segments="software.name ? tracedSegments(software) : untracedSegments(software)"
					/>
				</p>
				<p v-if="leftover" class="text-secondary m-0 text-sm break-words">
					<AttackSurfaceSegments :segments="leftover" />
				</p>
				<p
					v-if="verdict"
					class="text-secondary m-0 text-sm break-words"
					data-testid="attack-surface-software-verdict"
				>
					<AttackSurfaceSegments :segments="verdict" />
				</p>
				<span v-if="software.checked_at && isLongAgo(software.checked_at)" class="text-tertiary text-xs">
					As of {{ dayjs(software.checked_at).fromNow() }}
				</span>
			</template>
		</div>

		<ul v-if="listed.length" class="divide-border border-default m-0 flex list-none flex-col divide-y border-t p-0">
			<li
				v-for="one of shown"
				:key="one.cve"
				class="flex flex-col gap-1 px-3 py-2"
				data-testid="attack-surface-vulnerability"
			>
				<div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
					<n-tag :type="SEVERITY_TAGS[one.severity]" size="tiny" round :bordered="false">
						{{ SEVERITY_LABELS[one.severity] }}
					</n-tag>
					<a
						:href="routeOf(one).href()"
						class="text-primary font-mono text-sm break-all hover:underline"
						@click.exact.prevent="routeOf(one).navigate()"
					>
						{{ one.cve }}
					</a>
					<span v-if="one.cvss !== null" class="text-secondary tabular-nums">
						CVSS {{ one.cvss.toFixed(1) }}
					</span>
					<span class="text-secondary tabular-nums" :title="EPSS_HINT">EPSS {{ epssText(one.epss) }}</span>
					<span v-if="one.fixed_in" class="text-secondary min-w-0 break-all">
						Fixed in
						<AttackSurfaceText :text="one.fixed_in" />
					</span>
				</div>
				<p v-if="one.description" class="text-tertiary m-0 line-clamp-2 text-xs break-words">
					<AttackSurfaceText :text="one.description" />
				</p>
			</li>
		</ul>
		<div
			v-if="listed.length > FIRST_LISTED"
			class="border-default flex flex-wrap items-center gap-x-3 gap-y-1 border-t px-3 py-2"
		>
			<n-button
				text
				size="small"
				type="primary"
				data-testid="attack-surface-software-more"
				@click="everything = !everything"
			>
				{{ everything ? "Show fewer" : `Show all ${listed.length.toLocaleString()}` }}
			</n-button>
			<span v-if="hidden" class="text-tertiary text-xs">{{ hidden }}</span>
			<span v-if="total > listed.length" class="text-tertiary text-xs">
				These are the first {{ listed.length.toLocaleString() }} of {{ total.toLocaleString() }}.
			</span>
		</div>
	</article>
</template>

<script setup lang="ts">
// One piece of software that answers on a port (#1468), or why it isn't known: how CoPilot found it, and the
// vulnerabilities Wazuh lists in it, the likeliest to be exploited first, each linked to its finding on the agent.
import type { ExposedAgent, PortSoftware, PortVulnerability } from "@/types/attack-surface"
import { NButton, NTag } from "naive-ui"
import { computed, ref } from "vue"
import { useNavigation } from "@/composables/useNavigation"
import dayjs from "@/utils/dayjs"
import { isLongAgo } from "./agents"
import { SEVERITY_LABELS, SEVERITY_TAGS, totalOf } from "./attackSurface"
import AttackSurfaceSegments from "./AttackSurfaceSegments.vue"
import AttackSurfaceSeverityTags from "./AttackSurfaceSeverityTags.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import {
	EPSS_HINT,
	epssText,
	FIRST_LISTED,
	hiddenText,
	leftoverSegments,
	softwareSegments,
	tracedSegments,
	untracedSegments,
	verdictSegments
} from "./software"

const {
	software,
	on,
	customerCode,
	named = false
} = defineProps<{
	/** Null while CoPilot hasn't looked yet. */
	software: PortSoftware | null
	/** The agent it runs on. */
	on: ExposedAgent
	customerCode: string
	/** Say which agent that is: the port has several. */
	named?: boolean
}>()

const { routeVulnerabilityOverviewItem } = useNavigation()

const everything = ref(false)

const listed = computed(() => software?.listed ?? [])
const shown = computed(() => (everything.value ? listed.value : listed.value.slice(0, FIRST_LISTED)))
const hidden = computed(() => (everything.value ? "" : hiddenText(listed.value.slice(FIRST_LISTED))))
const total = computed(() => totalOf(software?.vulnerabilities))
const leftover = computed(() => (software ? leftoverSegments(software) : null))
const verdict = computed(() => (software?.name ? verdictSegments(software) : null))

function routeOf(one: PortVulnerability) {
	return routeVulnerabilityOverviewItem({
		cve_id: one.cve,
		agent_name: on.hostname,
		agent_id: on.agent_id,
		customer_code: customerCode,
		package_name: one.package_name,
		package_version: one.package_version
	})
}
</script>
