<template>
	<n-card size="small" data-testid="asset-context-card">
		<template #header>
			<div class="flex items-center gap-2">
				<Icon :name="ContextIcon" :size="16" />
				<span>Asset context</span>
			</div>
		</template>
		<template #header-extra>
			<div v-if="canEdit && context && !editing" class="flex items-center gap-2">
				<n-button
					v-if="recorded"
					size="small"
					quaternary
					:loading="clearing"
					data-testid="asset-context-clear"
					@click="confirmClear()"
				>
					Clear
				</n-button>
				<n-button size="small" data-testid="asset-context-edit" @click="editing = true">
					<template #icon>
						<Icon :name="EditIcon" :size="14" />
					</template>
					{{ recorded ? "Edit" : "Add context" }}
				</n-button>
			</div>
		</template>

		<n-spin :show="loading">
			<div class="min-h-16">
				<n-alert v-if="failure" type="error" :bordered="false" data-testid="asset-context-failure">
					<div class="flex flex-wrap items-center justify-between gap-3">
						<span>{{ failure }}</span>
						<n-button size="small" @click="load()">Try again</n-button>
					</div>
				</n-alert>

				<AssetContextForm
					v-else-if="context && editing"
					:agent-id="agent.agent_id"
					:context
					:options
					@saved="onSaved"
					@stale="onStale"
					@close="editing = false"
				/>

				<div v-else-if="context" class="flex flex-col gap-3">
					<p v-if="rule" class="m-0 text-sm" data-testid="asset-context-rule">
						The rule
						<RouterLink v-if="isAdmin" :to="RULES" class="text-primary">“{{ rule }}”</RouterLink>
						<template v-else>“{{ rule }}”</template>
						sets this agent to {{ agent.criticality }} because of its tags. A level you pick yourself stays.
					</p>

					<p v-if="!recorded" class="text-secondary m-0 text-sm" data-testid="asset-context-empty">
						Nothing recorded about this asset yet: what it is, the services it hosts, who owns it. Analysts
						see it beside this agent's alerts.
					</p>

					<div v-else class="grid-auto-fit-250 grid gap-2">
						<CardKV>
							<template #key>role</template>
							<template #value>
								<span data-testid="asset-context-role-value">{{ context.role || "-" }}</span>
							</template>
						</CardKV>
						<CardKV>
							<template #key>hosted services</template>
							<template #value>
								<div v-if="context.services.length" class="flex flex-wrap gap-1.5">
									<n-tag
										v-for="service of context.services"
										:key="service"
										size="small"
										:bordered="false"
									>
										{{ service }}
									</n-tag>
								</div>
								<span v-else>-</span>
							</template>
						</CardKV>
						<CardKV>
							<template #key>owner</template>
							<template #value>{{ context.owner || "-" }}</template>
						</CardKV>
						<CardKV>
							<template #key>business unit</template>
							<template #value>{{ context.business_unit || "-" }}</template>
						</CardKV>
					</div>

					<CardKV v-if="context.notes">
						<template #key>notes</template>
						<template #value>
							<div class="font-sans whitespace-pre-wrap" data-testid="asset-context-notes-value">
								{{ context.notes }}
							</div>
						</template>
					</CardKV>

					<CardKV>
						<template #key>tags</template>
						<template #value>
							<AssetTagsEditor
								:agent-id="agent.agent_id"
								:tags="context.tags"
								:editable="canEdit"
								:suggestions="tagSuggestions"
								@changed="context = $event"
							/>
						</template>
					</CardKV>

					<CardKV v-if="context.inventory" data-testid="asset-context-automatic">
						<template #key>automatic tags</template>
						<template #value>
							<div class="flex flex-col gap-2 font-sans text-sm">
								<div
									v-for="tag of context.automatic_tags"
									:key="tagText(tag)"
									class="flex flex-wrap items-center gap-x-3 gap-y-1"
								>
									<AutomaticTag :tag explained />
									<span class="min-w-0" data-testid="automatic-tag-evidence">{{ tag.evidence }}</span>
								</div>
								<span v-if="inventoryNote" class="text-secondary" data-testid="asset-context-inventory">
									{{ inventoryNote }}
								</span>
							</div>
						</template>
					</CardKV>

					<div
						v-if="context.knowledge_roles.length"
						class="text-secondary flex flex-wrap items-center gap-x-2 gap-y-1 text-xs"
						data-testid="asset-context-knowledge"
					>
						<span>Customer Knowledge records this host as</span>
						<span
							v-for="(role, index) of context.knowledge_roles"
							:key="role.id"
							class="text-default"
							data-testid="asset-context-knowledge-role"
						>
							{{ knowledgeRoleText(role) }}{{ index < context.knowledge_roles.length - 1 ? "," : "" }}
						</span>
						<a
							v-if="knowledgePage"
							:href="knowledgePage.href()"
							class="text-primary"
							@click="follow($event, knowledgePage)"
						>
							Open
							<Icon :name="LinkIcon" :size="12" class="relative top-0.5" />
						</a>
					</div>

					<div v-if="context.updated_at" class="text-secondary text-xs" data-testid="asset-context-updated">
						Updated {{ when(context.updated_at) }}
						<template v-if="context.updated_by">by {{ context.updated_by }}</template>
					</div>
				</div>
			</div>
		</n-spin>
	</n-card>
</template>

<script setup lang="ts">
// What the SOC records about an agent (#1410): its role, hosted services, owner, business unit, notes and
// tags, plus the automatic tags for the software CoPilot found on it (#1434) and the roles Customer Knowledge
// records for its host, both read-only. The criticality is the page header's; here is the rule that gave it,
// if one did. Admins and analysts edit; it is never shown to the customer but for the fields the portal reads.
import type { EntityRoute } from "@/composables/useNavigation"
import type { Agent, AssetContext, AssetContextOptions, CriticalityResult } from "@/types/agents"
import type { ApiError } from "@/types/common"
import axios from "axios"
import { NAlert, NButton, NCard, NSpin, NTag, useDialog, useMessage } from "naive-ui"
import { computed, onBeforeUnmount, ref, shallowRef, watch } from "vue"
import { RouterLink } from "vue-router"
import Api from "@/api"
import CardKV from "@/components/common/cards/CardKV.vue"
import Icon from "@/components/common/Icon.vue"
import { useNavigation } from "@/composables/useNavigation"
import { useAuthStore } from "@/stores/auth"
import { useSettingsStore } from "@/stores/settings"
import { AuthUserRole } from "@/types/auth"
import { getApiErrorMessage } from "@/utils"
import { formatDate } from "@/utils/format"
import { hasContext, INVENTORY_PROBLEMS, knowledgeRoleText, tagFilterOptions, tagText } from "./assetContext"
import AssetContextForm from "./AssetContextForm.vue"
import AssetTagsEditor from "./AssetTagsEditor.vue"
import AutomaticTag from "./AutomaticTag.vue"

const { agent, rule } = defineProps<{
	agent: Pick<Agent, "agent_id" | "customer_code" | "hostname" | "criticality">
	/** The rule that gave the agent its criticality (#1434). */
	rule?: string | null
}>()

const emit = defineEmits<{
	/** The criticality as just read: a change of tags can change it too. */
	(e: "criticality", value: CriticalityResult): void
}>()

const RULES = { name: "CriticalityRules" }
const ContextIcon = "carbon:data-enrichment"
const EditIcon = "uil:edit-alt"
const LinkIcon = "carbon:launch"

const message = useMessage()
const dialog = useDialog()
const dFormats = useSettingsStore().dateFormat
const { routeCustomer } = useNavigation()
const canEdit = computed(() => useAuthStore().isRoleGranted([AuthUserRole.Admin, AuthUserRole.Analyst]))
const isAdmin = computed(() => useAuthStore().isAdmin)

const context = ref<AssetContext | null>(null)
const options = shallowRef<AssetContextOptions | null>(null)
const loading = shallowRef(false)
const clearing = shallowRef(false)
const editing = shallowRef(false)
const failure = shallowRef<string | null>(null)
let controller: AbortController | null = null

const recorded = computed(() => hasContext(context.value))
const tagSuggestions = computed(() => tagFilterOptions(options.value?.tags ?? []).map(option => option.value))
/** No tags only means none of the software runs there when the agent was fully checked. */
const inventoryNote = computed(() => {
	const { inventory, inventory_checked_at: checkedAt, automatic_tags: found } = context.value ?? {}
	if (!inventory) return ""
	const checked = checkedAt ? `Last checked ${when(checkedAt)}.` : ""
	if (inventory !== "full") {
		const { label, hint } = INVENTORY_PROBLEMS[inventory]
		return `${label}. ${hint} ${checked}`
	}
	return found?.length ? checked : `None of the software CoPilot looks for is running here. ${checked}`
})
const knowledgePage = computed(() =>
	agent.customer_code ? routeCustomer({ code: agent.customer_code, tab: "Knowledge" }) : null
)

function when(moment: string): string {
	return String(formatDate(moment, dFormats.datetime))
}

function follow(event: MouseEvent, page: EntityRoute | null) {
	// Leave a modified click (new tab / window) to the browser.
	if (!page || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
	event.preventDefault()
	page.navigate()
}

async function load() {
	controller?.abort()
	controller = new AbortController()
	const signal = controller.signal
	loading.value = true
	failure.value = null
	try {
		const res = await Api.agents.getAssetContext(agent.agent_id, signal)
		context.value = res.data.asset_context ?? null
	} catch (err) {
		if (axios.isCancel(err)) return
		failure.value = getApiErrorMessage(err as ApiError) || "Couldn't read the asset context"
	} finally {
		if (!signal.aborted) loading.value = false
	}
}

async function loadOptions() {
	if (!canEdit.value) return
	try {
		const res = await Api.agents.getAssetContextOptions(agent.customer_code ? [agent.customer_code] : undefined)
		options.value = res.data
	} catch {
		// Only suggestions: without them, everything is typed in.
	}
}

function onSaved(saved: AssetContext) {
	context.value = saved
	editing.value = false
	loadOptions()
}

function onStale() {
	editing.value = false
	load()
}

function confirmClear() {
	dialog.warning({
		title: "Clear the asset context?",
		content: `The role, hosted services, owner, business unit, notes and tags of ${agent.hostname} are removed. ${
			rule
				? "Its automatic tags stay. A rule sets its criticality, which can change without these tags."
				: "Its criticality and automatic tags stay."
		}`,
		positiveText: "Clear",
		negativeText: "Cancel",
		onPositiveClick: () => {
			clear()
		}
	})
}

async function clear() {
	clearing.value = true
	try {
		const res = await Api.agents.clearAssetContext(agent.agent_id)
		context.value = res.data.asset_context
		message.success("Asset context cleared")
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Couldn't clear the asset context")
	} finally {
		clearing.value = false
	}
}

watch(context, read => {
	if (read) emit("criticality", read)
})

watch(
	() => agent.agent_id,
	() => {
		editing.value = false
		load()
		loadOptions()
	},
	{ immediate: true }
)

onBeforeUnmount(() => controller?.abort())
</script>
