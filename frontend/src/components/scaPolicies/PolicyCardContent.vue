<template>
	<div class="flex flex-col gap-4 pb-1">
		<!-- Policy Information -->
		<PropsList :list="infoFields" embedded title="Policy Information" />

		<!-- Description -->
		<CardKV>
			<template #key>Description</template>
			<template #value>{{ policy.description }}</template>
		</CardKV>

		<!-- Deployment Instructions -->
		<CardKV>
			<template #key>
				<div class="flex items-center gap-2">
					<Icon :name="DeployIcon" :size="14" />
					<span>Deployment Instructions</span>
				</div>
			</template>
			<template #value>
				<div class="flex flex-col gap-2 text-sm">
					<p>
						Deploy this policy to a Wazuh agent by downloading the
						<code>.yml</code>
						file to
						<code>/var/ossec/ruleset/sca/</code>
						<span>,</span>
						setting the correct ownership, and restarting the agent:
					</p>
					<CodeSource :code="deploymentCommands" lang="bash" />
				</div>
			</template>
		</CardKV>

		<!-- Agent Detection -->
		<CardKV>
			<template #key>
				<div class="flex items-center justify-between gap-2">
					<div class="flex items-center gap-2">
						<Icon :name="AgentsIcon" :size="14" />
						<span>Agents with {{ policy.application }}</span>
					</div>
					<n-button
						v-if="!agentsLoaded"
						size="tiny"
						type="primary"
						secondary
						:loading="loadingAgents"
						@click="detectAgents"
					>
						<template #icon>
							<Icon :name="SearchIcon" />
						</template>
						Detect Agents
					</n-button>
				</div>
			</template>
			<template #value>
				<n-spin :show="loadingAgents">
					<div v-if="agentsLoaded">
						<div v-if="agentsResponse && agentsResponse.matched_agents.length" class="flex flex-col gap-2">
							<div class="flex flex-wrap items-center gap-2">
								<Badge type="splitted" bright size="small" color="primary">
									<template #label>Found</template>
									<template #value>{{ agentsResponse.total }}</template>
								</Badge>
								<Badge type="splitted" size="small">
									<template #label>Software</template>
									<template #value>{{ agentsResponse.display_name }}</template>
								</Badge>
							</div>
							<div class="grid grid-cols-1 gap-2">
								<CardKV
									v-for="agent in agentsResponse.matched_agents"
									:key="`${agent.customer_code}|${agent.agent_id}|${agent.agent_name}|${agent.software}`"
									embedded
									data-testid="sca-detected-agent"
								>
									<template #key>
										<span class="font-semibold">{{ agent.agent_name }}</span>
									</template>
									<template #value>
										<div class="flex flex-col gap-2">
											<div class="flex flex-wrap gap-2">
												<Badge type="splitted" size="small">
													<template #label>ID</template>
													<template #value>{{ agent.agent_id }}</template>
												</Badge>
												<Badge type="splitted" size="small">
													<template #label>Customer</template>
													<template #value>{{ agent.customer_code }}</template>
												</Badge>
											</div>
											<span class="font-sans text-sm">{{ agent.evidence }}</span>
										</div>
									</template>
								</CardKV>
							</div>
						</div>
						<n-empty
							v-else
							:description="`No agent found running ${policy.application}`"
							size="small"
							class="min-h-16 justify-center"
						/>
						<p
							v-if="agentsResponse?.not_fully_checked"
							class="text-secondary mt-2 mb-0 font-sans text-sm"
							data-testid="sca-not-fully-checked"
						>
							{{ agentsText(agentsResponse.not_fully_checked) }} couldn't be fully checked and may run it
							too. The Agents page says why.
						</p>
					</div>
					<div v-else class="text-secondary flex items-center gap-2 text-sm">
						<Icon :name="SearchIcon" :size="14" class="shrink-0 opacity-60" />
						<span>
							Click
							<strong>Detect Agents</strong>
							to list the agents running {{ policy.application }}
						</span>
					</div>
				</n-spin>
			</template>
		</CardKV>

		<!-- Applicable Policies -->
		<CardKV v-if="agentsResponse?.applicable_policies?.length">
			<template #key>Applicable SCA Policies</template>
			<template #value>
				<div class="flex flex-wrap gap-2">
					<Badge v-for="ap of agentsResponse.applicable_policies" :key="ap.id" color="primary">
						<template #value>{{ ap.name }}</template>
					</Badge>
				</div>
			</template>
		</CardKV>

		<!-- Policy YAML Content -->
		<CardKV>
			<template #key>
				<div class="flex items-center justify-between gap-2">
					<div class="flex items-center gap-2">
						<Icon :name="CodeIcon" :size="14" />
						<span>Policy YAML</span>
					</div>
					<n-button
						v-if="!yamlLoaded"
						size="tiny"
						type="primary"
						secondary
						:loading="loadingYaml"
						@click="loadYamlContent"
					>
						<template #icon>
							<Icon :name="DownloadIcon" />
						</template>
						Load YAML
					</n-button>
				</div>
			</template>
			<template #value>
				<n-spin :show="loadingYaml">
					<div v-if="yamlLoaded">
						<CodeSource v-if="yamlContent" :code="yamlContent" lang="yaml" />
						<n-empty v-else description="Failed to load YAML content" class="h-24 justify-center" />
					</div>
					<div v-else class="text-secondary text-sm">Click "Load YAML" to preview the policy content</div>
				</n-spin>
			</template>
		</CardKV>
	</div>
</template>

<script setup lang="ts">
import type { ApiError } from "@/types/common"
import type { ScaPackageAgentsResponse, ScaPolicyItem } from "@/types/sca"
import { NButton, NEmpty, NSpin, useMessage } from "naive-ui"
import { computed, ref } from "vue"
import Api from "@/api"
import { agentsText } from "@/components/agents/bulkEdit/bulkEdit"
import Badge from "@/components/common/Badge.vue"
import CardKV from "@/components/common/cards/CardKV.vue"
import CodeSource from "@/components/common/CodeSource.vue"
import Icon from "@/components/common/Icon.vue"
import PropsList from "@/components/common/PropsList.vue"
import { getApiErrorMessage } from "@/utils"

const props = defineProps<{ policy: ScaPolicyItem }>()

const message = useMessage()

const loadingAgents = ref(false)
const agentsLoaded = ref(false)
const agentsResponse = ref<ScaPackageAgentsResponse | null>(null)

const loadingYaml = ref(false)
const yamlLoaded = ref(false)
const yamlContent = ref<string | null>(null)

const AgentsIcon = "carbon:devices"
const SearchIcon = "carbon:search"
const CodeIcon = "carbon:code"
const DownloadIcon = "carbon:download"
const DeployIcon = "carbon:deploy"

const fileName = computed(() => props.policy.file.split("/").pop())

const infoFields = computed(() => ({
	id: props.policy.id,
	application: props.policy.application,
	app_version: props.policy.app_version,
	platform: props.policy.platform,
	cis_version: props.policy.cis_version
}))

const deploymentCommands = computed(() =>
	[
		`# Download the SCA policy`,
		`wget https://raw.githubusercontent.com/socfortress/CoPilot-SCA/main/${props.policy.file} -O /var/ossec/ruleset/sca/${fileName.value}`,
		``,
		`# Set correct ownership`,
		`chown root:wazuh /var/ossec/ruleset/sca/${fileName.value}`,
		``,
		`# Restart the Wazuh agent`,
		`systemctl restart wazuh-agent`,
		``,
		`# Verify the policy is loaded`,
		`tail -f /var/ossec/logs/ossec.log`
	].join("\n")
)

function getRegistryKey(application: string): string | null {
	const app = application.toLowerCase()
	if (app.includes("apache")) return "apache"
	if (app.includes("nginx")) return "nginx"
	if (app.includes("iis")) return "iis"
	if (app.includes("mysql") || app.includes("mariadb")) return "mysql"
	if (app.includes("postgresql") || app.includes("postgres")) return "postgresql"
	if (app === "sqlserver" || app.includes("sql server") || app.includes("mssql")) return "sqlserver"
	return null
}

async function detectAgents() {
	const registryKey = getRegistryKey(props.policy.application)
	if (!registryKey) {
		message.warning(`CoPilot doesn't look for "${props.policy.application}" on agents`)
		agentsLoaded.value = true
		return
	}

	loadingAgents.value = true
	try {
		const res = await Api.sca.getAgentsForPackage(registryKey)
		if (res.data.success) {
			agentsResponse.value = res.data
		} else {
			message.warning(res.data?.message || "Failed to detect agents")
		}
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Failed to detect agents")
	} finally {
		loadingAgents.value = false
		agentsLoaded.value = true
	}
}

async function loadYamlContent() {
	loadingYaml.value = true
	try {
		const res = await Api.sca.getPolicyContent(props.policy.id)
		if (res.data.success) {
			yamlContent.value = res.data.content
		} else {
			message.warning(res.data?.message || "Failed to load policy content")
		}
	} catch (err) {
		message.error(getApiErrorMessage(err as ApiError) || "Failed to load policy content")
	} finally {
		loadingYaml.value = false
		yamlLoaded.value = true
	}
}
</script>
