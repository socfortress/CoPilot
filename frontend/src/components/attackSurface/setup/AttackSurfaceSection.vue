<template>
	<div class="flex flex-col gap-4" data-testid="attack-surface-section">
		<div class="flex flex-wrap items-start justify-between gap-3">
			<div class="flex flex-col gap-1">
				<h3 class="text-lg font-bold">Attack Surface</h3>
				<p class="text-secondary max-w-3xl text-sm">
					What of this customer can be reached from the internet: CoPilot finds its names and addresses from the seeds,
					scans their ports with Nmap and flags what is exposed. Set it up here; see what the scans find under
					<b>Exposure → Attack Surface</b>
					<span>.</span>
				</p>
			</div>
			<n-button v-if="pageHref" tag="a" :href="pageHref" secondary data-testid="attack-surface-section-open" @click="openPage">
				<template #icon><Icon :name="OpenIcon" /></template>
				Open its attack surface
			</n-button>
		</div>

		<n-alert v-if="data && !data.runner_configured" type="warning" :bordered="false" data-testid="attack-surface-runner-missing">
			Scans need
			<code>EASM_RUNNER_URL</code>
			and
			<code>EASM_RUNNER_TOKEN</code>
			(at least 32 characters, the same value for copilot-backend and copilot-easm) in CoPilot's
			<code>.env</code>
			<span>.</span>
		</n-alert>
		<n-alert v-if="!isAdmin" type="info" :bordered="false" class="text-xs">
			Only administrators can change this setup. Analysts can read it, and triage and re-check what the scans find.
		</n-alert>
		<n-alert v-if="error" type="error" :bordered="false">{{ error }}</n-alert>

		<n-spin :show="loading && !data" class="min-h-24">
			<div class="flex flex-col gap-4">
				<AttackSurfaceSettingsCard
					v-if="data"
					:customer-code
					:data
					:can-edit="isAdmin"
					@saved="saved"
					@stale="load()"
				/>
				<AttackSurfaceSeedsCard :customer-code :can-edit="isAdmin" />
				<AttackSurfaceExclusionsCard :customer-code :can-edit="isAdmin" />
			</div>
		</n-spin>
	</div>
</template>

<script setup lang="ts">
import type { AttackSurfaceSettingsResponse } from "@/types/attack-surface"
import type { ApiError } from "@/types/common"
import { NAlert, NButton, NSpin } from "naive-ui"
import { computed, inject, ref, watch } from "vue"
import { routerKey } from "vue-router"
import Api from "@/api"
import Icon from "@/components/common/Icon.vue"
import { useAuthStore } from "@/stores/auth"
import { getApiErrorMessage } from "@/utils"
import AttackSurfaceExclusionsCard from "./AttackSurfaceExclusionsCard.vue"
import AttackSurfaceSeedsCard from "./AttackSurfaceSeedsCard.vue"
import AttackSurfaceSettingsCard from "./AttackSurfaceSettingsCard.vue"

const { customerCode } = defineProps<{ customerCode: string }>()
const emit = defineEmits<{ (e: "changed"): void }>()

const OpenIcon = "carbon:launch"

// Injected, not `useRouter()`: the customer's sections also open in a modal, and in tests without a router.
const router = inject(routerKey, null)
const pageLocation = computed(() => ({ name: "AttackSurface", query: { customer: customerCode } }))
const pageHref = computed(() => router?.resolve(pageLocation.value).href ?? null)

const isAdmin = computed(() => useAuthStore().isAdmin)
const loading = ref(false)
const error = ref<string | null>(null)
const data = ref<AttackSurfaceSettingsResponse | null>(null)

async function load() {
	loading.value = true
	try {
		data.value = (await Api.attackSurface.getSettings(customerCode)).data
		error.value = null
	} catch (err) {
		error.value = getApiErrorMessage(err as ApiError) || "The settings couldn't be read."
	} finally {
		loading.value = false
	}
}

/** A plain click opens the page here; a modified one is the browser's (a new tab). */
function openPage(event: MouseEvent) {
	if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
	event.preventDefault()
	void router?.push(pageLocation.value)
}

function saved(answer: AttackSurfaceSettingsResponse) {
	data.value = answer
	// The section's light follows the customer's switch.
	emit("changed")
}

watch(
	() => customerCode,
	() => {
		data.value = null
		void load()
	},
	{ immediate: true }
)
</script>
