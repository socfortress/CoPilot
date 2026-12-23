<template>
	<div v-if="selectedNode" class="rb-config">
		<!-- header: the category tile, the name over App › Action, the risk word, the "more" menu (rename, notes, block id) -->
		<div class="rbc-ph rb-cfg-head">
			<span class="rbc-tile rbc-tile--lg rb-cfg-tile" :class="`rbc-cat-${category}`"><Icon :name="rbIcon(selectedNode.data.def.icon)" :size="18" /></span>
			<div class="rb-cfg-id">
				<div class="rbc-ph-name rb-cfg-name">
					<Breakable class="rb-cfg-name-text" :text="selectedNode.data.name || selectedNode.data.def.label" />
				</div>
				<div class="rbc-ph-sub rb-cfg-breadcrumb">{{ visibleText(breadcrumb) }}</div>
			</div>
			<span class="rb-cfg-actions">
				<span v-if="riskTag" class="rbc-tag rb-cfg-risk" :class="riskTag.cls" data-test="cfg-risk">
					{{ riskTag.word }}
				</span>
				<n-popover
					v-model:show="moreOpen"
					trigger="click"
					placement="bottom-end"
					:show-arrow="false"
					raw
					class="rb-scope rb-cfg-more-pop"
				>
					<template #trigger>
						<button
							ref="moreBtnRef"
							type="button"
							class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i"
							:class="{ 'rbc-btn--on': moreOpen }"
							:title="MORE_LABEL"
							:aria-label="MORE_LABEL"
							aria-haspopup="dialog"
							:aria-expanded="moreOpen ? 'true' : 'false'"
							data-test="cfg-more"
						>
							<Icon name="carbon:overflow-menu-horizontal" :size="16" />
						</button>
					</template>
					<!-- Rename, notes, the block id and Close: the header's own commands, once (Duplicate and Delete are the footer's) -->
					<div class="rb-cfg-more" role="dialog" :aria-label="MORE_LABEL" data-test="cfg-more-panel" @keydown.esc.stop.prevent="closeMore">
						<div class="rbc-fld rb-field">
							<label class="rbc-lb" :for="cfgId('name')">Name</label>
							<n-input
								ref="nameInputRef"
								size="small"
								:value="nameDraft"
								:status="nameError ? 'error' : undefined"
								placeholder="block name"
								:input-props="{
									'id': cfgId('name'),
									'aria-describedby': nameError ? cfgId('name-err') : undefined,
									'aria-invalid': nameError ? 'true' : undefined
								}"
								@update:value="onNameInput"
							/>
							<span v-if="nameError" :id="cfgId('name-err')" class="rb-field-err">{{ nameError }}</span>
							<button type="button" class="rbc-link rb-link-btn" @click="onUseAutoName">Use auto name</button>
						</div>
						<div class="rbc-fld rb-field">
							<label class="rbc-lb" :for="cfgId('note')">Note</label>
							<n-input
								size="small"
								type="textarea"
								:autosize="{ minRows: 2, maxRows: 6 }"
								:value="selectedNode.data.notes || ''"
								:maxlength="BLOCK_NOTES_MAX"
								placeholder="Notes for other analysts (optional)"
								:input-props="{ id: cfgId('note') }"
								@update:value="onNotesInput"
							/>
						</div>
						<div class="rbc-fld rb-field">
							<span class="rbc-lb">Block id</span>
							<div class="rb-cfg-copy">
								<code><Breakable :text="selectedNode.id" mono /></code>
								<button type="button" class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i" title="Copy block id" aria-label="Copy block id" @click="copyId">
									<Icon name="carbon:copy" :size="13" />
								</button>
								<span v-if="copied" class="rb-field-help" role="status">copied</span>
							</div>
						</div>
						<div class="rb-cfg-more-foot">
							<button type="button" class="rbc-btn rbc-btn--ter rbc-btn--s" data-test="cfg-close" @click="closeBlock">
								<Icon name="carbon:close" :size="13" />
								Close block settings
							</button>
						</div>
					</div>
				</n-popover>
				<!-- where the pane floats over the canvas (an overlay, a sheet, maximized) the block also closes from its header -->
				<button
					v-if="paneFloats"
					type="button"
					class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i"
					title="Close"
					aria-label="Close"
					data-test="cfg-close-x"
					@click="closeBlock"
				>
					<Icon name="carbon:close" :size="14" />
				</button>
			</span>
		</div>

		<div ref="bodyRef" class="rbc-pb rb-cfg-body">
			<!-- the last run of this block: its status in the shared vocabulary, a re-run attempt, what it did -->
			<div v-if="status || attempt" class="rb-cfg-run" data-test="cfg-last-run">
				<span v-if="status" class="rbc-tag rb-cfg-status" :class="[`tone-${status.tone}`, toneTag(status.tone)]">
					<Icon :name="status.icon" :size="12" />
					{{ status.word }}
				</span>
				<span v-if="attempt" class="rbc-tag rbc-tag--warn rb-cfg-attempt">
					<Icon name="carbon:repeat" :size="12" />
					{{ attempt }}
				</span>
				<span v-if="status && lastRunText" class="rb-cfg-lastrun">{{ visibleText(lastRunText) }}</span>
			</div>

			<!-- SH4: Shuffle is refusing this customer's runs: said on every Shuffle block (configuring stays allowed) -->
			<ShuffleRunsBlocked v-if="runsBlocked" :text="runsBlocked" live />

			<!-- the block's decisions in a run (approval, prompt, recovery) are the Run pane's: BlockDecisions.vue -->

			<!-- what the block does: a logic block read as a sentence (DE-7: its operands whole, untrusted text, each in its own
			     bdi), then the action's or the block type's description -->
			<div v-if="sentence" class="rb-cfg-sentence" data-test="cfg-sentence"><BlockSentence :sentence size="panel" /></div>
			<!-- its first sentence; the rest of a long one opens in place -->
			<p v-if="summaryText" class="rbc-mu rb-cfg-desc" :class="{ 'rb-action-desc': summaryFromAction }" data-test="cfg-desc">
				<span>{{ visibleText(summary.rest && !summaryOpen ? summary.lead : summary.whole) }}</span>
				<button
					v-if="summary.rest"
					type="button"
					class="rbc-link rb-cfg-desc-more"
					:aria-expanded="summaryOpen ? 'true' : 'false'"
					:aria-label="summaryOpen ? 'Less about what this block does' : 'More about what this block does'"
					data-test="cfg-desc-more"
					@click="summaryOpen = !summaryOpen"
				>
					{{ summaryOpen ? "Less" : "More" }}
				</button>
			</p>

			<!-- a change runs only once approved, as the approver (the whole rule: Advanced, "Approval rules") -->
			<div v-if="needsApproval" class="rbc-al rbc-al--warn" role="note" data-test="cfg-needs-approval">
				<Icon name="carbon:locked" :size="16" class="rbc-al-icon" />
				<div>
					<b>{{ NEEDS_APPROVAL_WORD }}.</b>
					{{ NEEDS_APPROVAL_TEXT }}
				</div>
			</div>

			<!-- RB-12D: this block's configuration isn't in place on this deployment (the server's fixed reason, as text) -->
			<div v-if="mayNotRun" class="rbc-al rbc-al--warn rb-cfg-mnr" role="note" data-test="cfg-may-not-run">
				<Icon name="carbon:warning-alt" :size="16" class="rbc-al-icon" />
				<span class="rb-cfg-mnr-text">
					<strong>{{ MAY_NOT_RUN_WORD }}</strong>
					<span v-for="(r, i) in mayNotRun" :key="i">{{ visibleText(r) }}</span>
					<span class="rb-cfg-mnr-note">A warning only: the run still decides whether it can run.</span>
				</span>
			</div>

			<!-- the chosen action / artifact, with Change action -->
			<div v-if="actionEntry" class="rbc-fld rb-action-card">
				<div class="rb-fld-head">
					<span class="rbc-lb">{{ actionWord }}</span>
					<button type="button" class="rbc-link rb-link-btn" @click="openPicker">Change action</button>
				</div>
				<div class="rbc-inp rbc-inp--v rb-action-head">
					<span class="rbc-tile rbc-tile--sm rb-action-tile" :class="`rbc-cat-${actionEntry.category}`"><Icon :name="rbIcon(actionEntry.icon)" :size="13" /></span>
					<div class="rb-action-id">
						<div class="rb-action-name">{{ visibleText(actionEntry.displayName) }}</div>
						<code class="rb-action-ident"><Breakable :text="actionEntry.identifier" mono /></code>
					</div>
				</div>
				<p v-if="nameRefText" class="rb-action-facts" data-test="shuffle-name-ref">{{ visibleText(nameRefText) }}</p>
				<p v-for="(fact, i) in shuffleFacts" :key="`sf${i}`" class="rb-action-facts">{{ visibleText(fact) }}</p>
				<!-- SH10: the label now resolves to an action this block's type can't hold (the customer changed tools) -->
				<p v-if="typeHoldWarning" class="rb-field-err" data-test="any-tool-type-hold">{{ visibleText(typeHoldWarning) }}</p>
				<!-- SH10: the label doesn't resolve for this customer: what to do about it -->
				<p v-if="anyToolNextStep" class="rb-field-help" data-test="any-tool-next-step">{{ visibleText(anyToolNextStep) }}</p>
				<!-- SH4: what the workflow runs, step by step, before it is run -->
				<ShuffleWorkflowSteps v-if="workflowStepsShown.length" :steps="workflowStepsShown" :total="actionEntry?.meta.shuffle?.steps ?? null" />
				<!-- SB-15: why the workflow needs approval (a User Input trigger, …), each line the server's text -->
				<ShuffleRiskReasons :reasons="actionEntry?.meta.shuffle?.riskReasons ?? []" />
				<!-- SBD-4: which of CoPilot's argument keys its steps send to an address, recipient, URL or header -->
				<ShuffleDestKeys
					v-if="!runsBlock"
					:keys="actionEntry?.meta.shuffle?.destKeys ?? []"
					:whole="actionEntry?.meta.shuffle?.wholeArgumentToDestination === true"
				/>
				<!-- what running it does (a change's rule is the notice above, whole in Advanced) -->
				<p v-if="actionRisk && !needsApproval" class="rb-action-risk">{{ visibleText(actionRisk) }}</p>
			</div>
			<div v-else-if="isActionBlock" class="rbc-fld rb-field">
				<span class="rbc-lb">{{ actionWord }}</span>
				<button type="button" class="rbc-btn rbc-btn--ter rb-link-btn rb-cfg-choose" @click="openPicker">
					<Icon name="carbon:settings-adjust" :size="14" />
					{{ chooseText }}
				</button>
				<span v-if="nameRefText" class="rb-field-help" data-test="shuffle-name-ref">{{ visibleText(nameRefText) }}</span>
				<span v-if="actionUnavailable" class="rb-field-help" data-test="shuffle-unavailable">{{ visibleText(actionUnavailable) }}</span>
				<span v-if="anyToolNextStep" class="rb-field-help" data-test="any-tool-next-step">{{ visibleText(anyToolNextStep) }}</span>
				<span v-if="shuffleStored" class="rb-field-help" data-test="shuffle-stored">
					runs: <code><Breakable :text="shuffleStored" mono /></code>
				</span>
			</div>

			<!-- SH6: a workflow block with no workflow yet (a template's): this customer's workflows, with their steps and risk.
			     SB-6: a "Recent runs" block always picks here, from every workflow whatever its risk (nothing runs) -->
			<div v-if="workflowPrompt" class="rbc-fld rb-field rb-wf-pick" data-test="shuffle-workflow-pick">
				<!-- RB-33: the visible question names the list of choices it heads -->
				<span :id="cfgId('wf-label')" class="rbc-lb rb-wf-label">{{ runsBlock ? RUNS_PICK_LABEL : "Pick one of this customer's workflows" }}</span>
				<!-- SB-6: the workflow the block lists, named whether or not the customer's list is read (never a border alone) -->
				<span v-if="runsChosen" class="rb-field-help rb-wf-chosen-line" data-test="shuffle-runs-chosen">
					{{ RUNS_CHOSEN_LABEL }} <code><Breakable :text="runsChosen" mono /></code>
				</span>
				<ul v-if="workflowChoices.length" class="rb-wf-list" :aria-labelledby="cfgId('wf-label')">
					<li v-for="c in workflowChoices" :key="c.entry.key">
						<button
							type="button"
							class="rb-wf-row"
							:class="{ on: c.current }"
							:disabled="!!c.refusal"
							:data-wf="c.entry.identifier"
							:aria-pressed="runsBlock ? c.current : undefined"
							@click="pickWorkflow(c)"
						>
							<span class="rb-wf-name">{{ visibleText(c.entry.displayName) }}</span>
							<span v-if="c.current" class="rb-wf-chosen" data-test="shuffle-runs-selected">
								<Icon name="carbon:checkmark" :size="12" />
								{{ RUNS_CHOSEN_WORD }}
							</span>
							<span class="rb-wf-risk" :class="`tone-${SHUFFLE_RISK_BADGE[c.risk].tone}`">
								<Icon :name="SHUFFLE_RISK_BADGE[c.risk].icon" :size="12" />
								{{ SHUFFLE_RISK_BADGE[c.risk].word }}
							</span>
							<span v-if="c.riskUnchecked" class="rb-wf-risk tone-warning" data-test="shuffle-risk-unchecked" :title="runsBlock ? RISK_UNCHECKED_HINT : RISK_UNCHECKED_RUN_HINT">
								<Icon name="carbon:warning-alt" :size="12" />
								{{ RISK_UNCHECKED_TAG }}
							</span>
							<span v-if="c.summary" class="rb-wf-summary">{{ visibleText(c.summary) }}</span>
							<!-- SB-15: why it needs approval, each line the server's text (spans: a button holds no list) -->
							<span v-if="c.reasons.length" class="rb-wf-reasons" data-test="shuffle-risk-reasons">
								<span class="rb-wf-reasons-head">
									<Icon name="carbon:locked" :size="11" />
									{{ RISK_REASONS_HEAD }}
								</span>
								<span v-for="(r, ri) in c.reasons" :key="ri" class="rb-wf-reason">{{ visibleText(r) }}</span>
							</span>
							<!-- SBD-4: where its steps send CoPilot's argument (spans: valid inside the button); not on a "Recent runs"
							     block: listing runs passes no argument -->
							<ShuffleDestKeys v-if="!runsBlock" class="rb-wf-dest" :keys="c.destKeys" :whole="c.wholeArgument" dense />
							<span v-if="c.refusal" class="rb-wf-refusal">{{ visibleText(c.refusal) }}</span>
						</button>
					</li>
				</ul>
				<span v-else-if="workflowsLoading" class="rb-field-help">Loading workflows</span>
				<span v-else-if="workflowsListed" class="rb-field-help">This customer's Shuffle lists no workflows.</span>
				<template v-else-if="workflowsUnread">
					<span class="rb-field-help" data-test="shuffle-workflows-unread">{{ visibleText(workflowsUnread) }}</span>
					<button v-if="workflowsRetry" type="button" class="rbc-link rb-link-btn" data-test="shuffle-workflows-retry" @click="retryWorkflows">
						<Icon name="carbon:renew" :size="12" />
						Try again
					</button>
				</template>
				<span v-if="runsStoredMissing" class="rb-field-help" data-test="shuffle-runs-missing">{{ visibleText(runsStoredMissing) }}</span>
				<p v-if="runsBlock" class="rb-field-help" data-test="shuffle-runs-note">{{ RUNS_NOTE }}</p>
			</div>

			<!-- the block's inputs -->
			<template v-for="(inp, ii) in configurableInputs" :key="inp.name">
				<!-- sub-playbook picker -->
				<div v-if="isSubplaybookInput(selectedNode, inp)" class="rbc-fld rb-field">
					<label :id="cfgId(`sub-${ii}-label`)" class="rbc-lb" :for="cfgId(`sub-${ii}`)">{{ inp.label }}</label>
					<n-select
						v-select-label="{ labelledby: cfgId(`sub-${ii}-label`), describedby: inp.help ? cfgId(`sub-${ii}-help`) : undefined, expanded: !!menuOpen.sub }"
						size="small"
						filterable
						v-bind="WIDE_SELECT"
						:loading="playbookOptionsLoading"
						:value="currentSubplaybook(selectedNode) || null"
						:options="subplaybookOptions"
						:render-label="bdiLabel"
						placeholder="Pick a playbook to run here"
						:input-props="{ 'id': cfgId(`sub-${ii}`), 'aria-labelledby': cfgId(`sub-${ii}-label`), 'aria-describedby': inp.help ? cfgId(`sub-${ii}-help`) : undefined }"
						@update:value="onPickSubplaybook"
						@update:show="menuOpen.sub = $event"
					/>
					<span v-if="currentSubplaybook(selectedNode)" class="rb-field-help">
						runs: <code><Breakable :text="subplaybookLabel(selectedNode)" mono /></code>
					</span>
					<span v-else-if="!subplaybookOptions.length && !playbookOptionsLoading && libraryShown.answered" class="rb-field-help">
						No saved playbooks or templates found.
					</span>
					<!-- RB-31: a failed library read says so with Retry (never "none found"); a stale list says it couldn't refresh -->
					<LibraryLoadNote :view="libraryShown" @retry="retryLibrary" />
					<span v-if="inp.help" :id="cfgId(`sub-${ii}-help`)" class="rb-field-help">{{ inp.help }}</span>
				</div>
				<!-- SH2: an action the catalogue doesn't know: its credentials can't be listed, so its id is typed -->
				<div v-else-if="shuffleAction && inp.name === 'credential_id'" class="rbc-fld rb-field" data-test="shuffle-credential-raw">
					<label class="rbc-lb" :for="cfgId(`cred-${ii}`)">{{ inp.label }}</label>
					<n-input
						size="small"
						:value="literalOf('credential_id')"
						placeholder="saved credential id (optional)"
						:input-props="{ 'id': cfgId(`cred-${ii}`), 'aria-describedby': cfgId(`cred-${ii}-help`) }"
						@update:value="onPickCredential"
					/>
					<span :id="cfgId(`cred-${ii}-help`)" class="rb-field-help">{{ visibleText(rawCredentialHelp) }}</span>
				</div>
				<!-- every other input: one compact control, its source and its explanations behind it -->
				<div v-else class="rb-cfg-input">
					<BindingField
						:input="inp"
						:node="selectedNode"
						:pickers
						:described-by="fileBlock && inp.name === 'file_id' && fileIdIssue ? fileIdIssueId : null"
					/>
					<!-- SB-5: a Shuffle datastore block's key, category and value: what the server would refuse in a typed value
					     (its help, shown above, states the rule), the value's live byte count; a read listing its category
					     keeps a bound key on screen, since the engine still refuses fetched data there, with a way to clear it -->
					<DatastoreFieldNotes
						v-if="datastoreBlock"
						:node-type="selectedNode.data.def.type"
						:input-name="inp.name"
						:bindings="selectedNode.data.bindings"
						:foreach="selectedNode.data.foreach"
					/>
					<!-- SB-17D: this customer's datastore, read only: a category or key picked is typed into the block (hidden
					     while the category is bound to anything but a typed value); one browser per block, so another block's
					     keys are never offered for this one -->
					<ShuffleDatastoreBrowser
						v-if="datastoreBlock && inp.name === 'category' && cat && dsCategoryLiteral !== null"
						:key="`ds-browser-${selectedNode.id}`"
						:catalog="cat"
						:purpose="datastorePurpose"
						:category="dsCategoryLiteral"
						:key-pickable="dsKeyPickable"
						:list-mode="datastoreListMode"
						@pick-category="onDatastorePickCategory"
						@use="onDatastoreUseKey"
					/>
					<!-- SB-26: "Read a Shuffle file": a typed id the server would refuse, and this customer's files to pick one
					     from (read only; one browser per block). Hidden while the id is bound to anything but a typed value -->
					<!-- a live region present while the block is shown, so the note is announced as it appears -->
					<div v-if="fileBlock && inp.name === 'file_id'" role="status" aria-live="polite" data-test="file-id-status">
						<p v-if="fileIdIssue" :id="fileIdIssueId" class="rb-file-id-err" data-test="file-id-invalid">{{ fileIdIssue }}</p>
					</div>
					<ShuffleFilesBrowser
						v-if="fileBlock && inp.name === 'file_id' && cat && fileIdLiteral !== null"
						:key="`sf-browser-${selectedNode.id}`"
						:catalog="cat"
						:selected="fileIdLiteral"
						@use="onUseFile"
					/>
					<button
						v-if="datastoreListKeyBound && inp.name === 'key'"
						type="button"
						class="rbc-btn rbc-btn--ter rbc-btn--s rb-ds-clear"
						data-test="ds-clear-key"
						@click="clearDatastoreKey"
					>
						<Icon name="carbon:close" :size="12" />
						Clear the key
					</button>
					<p v-if="datastoreListMode && inp.name === 'mode' && !selectedNode.data.foreach" class="rb-ds-list-note" data-test="ds-list-mode">{{ LIST_MODE_NOTE }}</p>
					<!-- CF-7: a Decision reading a block's block_status compares it to one of its fixed values in one click -->
					<p v-if="inp.name === 'compare' && statusNote" class="rb-status-note">{{ visibleText(statusNote) }}</p>
					<div v-if="inp.name === 'compare' && statusChips.length" class="rb-status-chips" role="group" aria-label="Compare to how the block ended">
						<button
							v-for="c in statusChips"
							:key="c.value"
							type="button"
							class="rbc-btn rbc-btn--s rb-status-chip"
							:class="{ 'on': chipActive(c.value), 'rbc-btn--on': chipActive(c.value) }"
							:aria-pressed="chipActive(c.value) ? 'true' : 'false'"
							@click="pickStatus(c.value)"
						>
							<Icon v-if="chipActive(c.value)" name="carbon:checkmark" :size="12" />
							{{ c.label }}
						</button>
					</div>
					<div v-if="shuffleWorkflow && inp.name === 'execution_argument'" class="rb-shuffle-note">
						<span>Sent to the workflow as its execution argument: a JSON object, or empty to send none.</span>
						<span v-if="executionArgumentNotJson" class="rb-shuffle-warn">Not a JSON object: the run refuses it.</span>
					</div>
					<div v-if="shuffleAction && inp.name === 'arguments'" class="rb-shuffle-note">
						<span>{{ argumentsFallbackText }}</span>
					</div>
				</div>
			</template>

			<!-- SH10: an "any tool" block's value: given to the one input of the customer's chosen tool that takes it -->
			<div v-if="valueInputDef" class="rb-field" data-test="any-tool-value">
				<BindingField :input="valueInputDef" :node="selectedNode" :pickers />
			</div>

			<!-- SH2: the Shuffle app's saved credential, from the customer's Shuffle org -->
			<div v-if="shuffleCredentials" class="rbc-fld rb-field" data-test="shuffle-credential">
				<label :id="cfgId('cred-label')" class="rbc-lb">Saved credential ({{ visibleText(shuffleCredentials.appName) }})</label>
				<n-select
					v-if="shuffleCredentials.select"
					v-select-label="{ labelledby: cfgId('cred-label'), describedby: credentialDescribedBy, expanded: !!menuOpen.cred }"
					size="small"
					v-bind="WIDE_SELECT"
					:clearable="!shuffleCredentials.required"
					:value="shuffleCredentialValue || null"
					:options="shuffleCredentials.options"
					:placeholder="shuffleCredentials.placeholder"
					@update:value="onPickCredential"
					@update:show="menuOpen.cred = $event"
				/>
				<span v-if="shuffleCredentials.tiesNote" :id="cfgId('cred-ties')" class="rb-field-help" data-test="any-tool-credential-ties">{{ visibleText(shuffleCredentials.tiesNote) }}</span>
				<span v-if="shuffleCredentialIssue" :id="cfgId('cred-issue')" class="rb-field-err">{{ visibleText(shuffleCredentialIssue) }}</span>
				<span v-if="credentialAutopickText" :id="cfgId('cred-autopick')" class="rb-field-help" data-test="shuffle-credential-autopick">{{ visibleText(credentialAutopickText) }}</span>
				<span v-if="sharedCredentialText" :id="cfgId('cred-shared')" class="rb-field-help" data-test="shuffle-credential-shared">{{ sharedCredentialText }}</span>
				<!-- SH8: none saved where one is needed: the credential is added in Shuffle, never in CoPilot -->
				<ShuffleCredentialSetup v-if="shuffleCredentials.setup.needed" :app-name="shuffleCredentials.appName" :url="shuffleCredentials.setupUrl" />
				<!-- SB-8D: re-read the customer's Shuffle credentials (none saved, one to pick, or one not valid) -->
				<ShuffleCredentialRecheck :needed="credentialRecheckNeeded" :app-id="actionEntry?.meta.shuffle?.appId ?? null" />
			</div>

			<!-- SH4: the Shuffle runner (environment) the action runs on; empty = automatic -->
			<div v-if="runnerPicker" class="rbc-fld rb-field" data-test="shuffle-runner">
				<label :id="cfgId('runner-label')" class="rbc-lb">Runner</label>
				<n-select
					v-select-label="{ labelledby: cfgId('runner-label'), describedby: runnerDescribedBy, expanded: !!menuOpen.runner }"
					size="small"
					v-bind="WIDE_SELECT"
					:value="literalOf('environment')"
					:options="runnerSelectOptions"
					:loading="runnersLoading"
					@update:value="onPickRunner"
					@update:show="menuOpen.runner = $event"
				/>
				<ul v-if="runners.views.length" class="rb-runner-list" aria-label="This customer's Shuffle runners">
					<li v-for="r in runners.views" :key="r.name" class="rb-runner" :class="`st-${r.online === true ? 'on' : r.online === false ? 'off' : 'unknown'}`">
						<Icon :name="r.stateIcon" :size="12" />
						<span>{{ visibleText(runnerOptionLabel(r)) }}</span>
					</li>
				</ul>
				<span v-if="runnerIssue" :id="cfgId('runner-issue')" class="rb-field-err" data-test="shuffle-runner-warning">{{ visibleText(runnerIssue) }}</span>
				<span v-if="runners.error" :id="cfgId('runner-error')" class="rb-field-help" data-test="shuffle-runner-error">
					Runners couldn't be listed: {{ visibleText(runners.error) }}. Automatic still works.
				</span>
				<span v-else-if="runnersLoading" class="rb-field-help">Loading runners</span>
				<span v-else-if="runners.loaded && !runners.views.length" class="rb-field-help">
					This customer's Shuffle lists no runners: Automatic lets Shuffle pick one.
				</span>
				<span v-if="sharedView?.usable && sharedView.text" class="rb-field-help" data-test="shuffle-runner-shared">{{ visibleText(sharedView.text) }}</span>
			</div>

			<!-- PB-12: typed parameters that are not a JSON object: the run refuses them (Validate names it too) -->
			<div v-if="parametersNotObject" class="rb-shuffle-note" data-test="parameters-not-object">
				<span class="rb-shuffle-warn">Parameters are not a JSON object: the run refuses them.</span>
			</div>
			<!-- the chosen action / artifact's parameters (one JSON literal, shown per parameter) -->
			<div v-if="paramRows.length || extraArgs.length" class="rb-params">
				<div class="rb-params-label">{{ shuffleAction ? "Arguments" : "Parameters" }}</div>
				<!-- RB-33: the row word read before each parameter's name, never shown -->
				<span :id="cfgId('param-word')" hidden>{{ shuffleAction ? ARGUMENT_WORD : PARAMETER_WORD }}</span>
				<template v-for="(p, i) in shownParams" :key="p.name">
					<div class="rbc-fld rb-param">
						<div class="rb-param-label">
							<span :id="cfgId(`p-${i}-name`)" class="rbc-lb rb-param-name">{{ visibleText(p.label || p.name) }}</span>
							<span :id="cfgId(`p-${i}-req`)" class="rb-bf-req" :class="{ required: p.required }">{{ p.required ? "Required" : "Optional" }}</span>
							<span v-if="p.type" class="rb-bf-chip">{{ visibleText(p.type) }}</span>
						</div>
						<!-- SH2: one argument bound on its own (`arg.<name>`): a run input, a block output or a typed value -->
						<template v-if="shuffleAction && argBound(p.name)">
							<BindingField
								:input="argInputDef(p)"
								:node="selectedNode"
								:pickers
								:destination-inputs="actionEntry?.meta.shuffle?.destinationInputs ?? []"
								:name-prefix="ARGUMENT_WORD"
							/>
							<button
								:id="cfgId(`p-${i}-unbind`)"
								type="button"
								class="rbc-link rb-link-btn"
								:aria-labelledby="`${cfgId(`p-${i}-unbind`)} ${paramLabelledBy(i)}`"
								@click="unbindArgument(p.name)"
							>
								<Icon name="carbon:close" :size="12" />
								Type the value instead
							</button>
						</template>
						<n-select
							v-else-if="p.enum && p.enum.length"
							v-select-label="{ labelledby: paramLabelledBy(i), describedby: paramDescribedBy(p, i), expanded: !!menuOpen[`param:${p.name}`] }"
							size="small"
							v-bind="WIDE_SELECT"
							:value="paramText(p.name) || null"
							:options="p.enum.map(o => ({ label: visibleText(o), value: o }))"
							:placeholder="p.default != null ? `default: ${visibleText(String(p.default))}` : 'select'"
							@update:value="v => writeParam(p.name, v)"
							@update:show="menuOpen[`param:${p.name}`] = $event"
						/>
						<BoolParamField
							v-else-if="isBoolParam(p)"
							:value="paramText(p.name)"
							:default-value="p.default"
							:label="p.label || p.name"
							:labelledby="paramLabelledBy(i)"
							:describedby="paramDescribedBy(p, i)"
							@update:value="v => writeParam(p.name, v)"
						/>
						<n-input-number
							v-else-if="isNumberParam(p.name)"
							size="small"
							:value="numberValue(p.name)"
							:placeholder="p.default != null ? `default: ${visibleText(String(p.default))}` : 'number'"
							:input-props="{ 'aria-labelledby': paramLabelledBy(i), 'aria-describedby': paramDescribedBy(p, i) }"
							@update:value="v => writeParam(p.name, v === null || v === undefined ? '' : String(v))"
						/>
						<n-input
							v-else
							size="small"
							type="textarea"
							:autosize="{ minRows: 1, maxRows: 8 }"
							:value="paramText(p.name)"
							:placeholder="paramPlaceholder(p)"
							:input-props="{ 'aria-labelledby': paramLabelledBy(i), 'aria-describedby': paramDescribedBy(p, i) }"
							@update:value="v => writeParam(p.name, v)"
						/>
						<span v-if="argIssue(p.name)" :id="cfgId(`p-${i}-err`)" class="rb-param-err">{{ argIssue(p.name) }}</span>
						<!-- what the parameter is and what it reads when left empty, under its control -->
						<div v-if="p.description" :id="cfgId(`p-${i}-desc`)" class="rb-param-desc">{{ visibleText(p.description) }}</div>
						<div v-if="p.default != null && p.default !== ''" :id="cfgId(`p-${i}-default`)" class="rb-param-default">Default: {{ visibleText(String(p.default)) }}</div>
						<button
							v-if="shuffleAction && !argBound(p.name) && argInputName(p.name)"
							:id="cfgId(`p-${i}-bind`)"
							type="button"
							class="rbc-link rb-link-btn"
							:aria-labelledby="`${cfgId(`p-${i}-bind`)} ${paramLabelledBy(i)}`"
							@click="bindArgument(p.name)"
						>
							<Icon name="carbon:link" :size="12" />
							Bind to a run input or block output
						</button>
					</div>
				</template>
				<!-- SH2: values held for properties the action no longer lists (the run refuses them): shown, removable -->
				<div v-for="(x, xi) in extraArgs" :key="`x-${x.name}`" class="rbc-fld rb-param" data-test="shuffle-extra-arg">
					<div class="rb-param-label">
						<span :id="cfgId(`x-${xi}-name`)" class="rbc-lb rb-param-name">{{ visibleText(x.name) }}</span>
						<span class="rb-bf-chip">{{ x.bound ? "bound" : "typed" }}</span>
					</div>
					<div v-if="x.value" class="rb-param-default">{{ visibleText(x.value) }}</div>
					<span v-if="categoryRef" class="rb-field-help" data-test="any-tool-extra-arg">{{ ANY_TOOL_ARG_HELP }}</span>
					<span v-else class="rb-param-err">{{ NOT_AN_INPUT }}</span>
					<button
						:id="cfgId(`x-${xi}-remove`)"
						type="button"
						class="rbc-link rb-link-btn"
						:aria-labelledby="`${cfgId(`x-${xi}-remove`)} ${cfgId('param-word')} ${cfgId(`x-${xi}-name`)}`"
						@click="removeExtraArgument(x)"
					>
						<Icon name="carbon:trash-can" :size="12" />
						Remove
					</button>
				</div>
				<button v-if="hiddenOptionalCount" type="button" class="rbc-link rb-link-btn" @click="showOptional = !showOptional">
					{{ showOptional ? `Hide optional ${paramWord}` : `Show optional ${paramWord} (${hiddenOptionalCount})` }}
				</button>
			</div>

			<!-- SB-5: a Shuffle datastore block's key or category bound to fetched data: refused whatever its risk -->
			<div v-if="datastoreRefusedRows.length" class="rbc-al rbc-al--warn rb-taint-warn" data-test="ds-taint-warn">
				<Icon name="carbon:warning-alt-filled" :size="16" class="rbc-al-icon" />
				<div>
					<strong>Fetched data can't choose the datastore entry.</strong>
					{{ DATASTORE_UNTRUSTED_TEXT }}. The engine refuses these inputs until they read a typed value or an alert entity:
					<ul>
						<li v-for="r in datastoreRefusedRows" :key="r.input">
							<code>{{ visibleText(r.input) }}</code> ← from <code>{{ visibleText(r.origin.name) }}</code>
						</li>
					</ul>
				</div>
			</div>

			<!-- SB-26: "Read a Shuffle file"'s file id bound to fetched data: refused whatever its risk (SB-26B: but for a Shuffle block's own output) -->
			<div v-if="fileRefusedRows.length" class="rbc-al rbc-al--warn rb-taint-warn" data-test="file-taint-warn">
				<Icon name="carbon:warning-alt-filled" :size="16" class="rbc-al-icon" />
				<div>
					<strong>Fetched data can't choose the Shuffle file.</strong>
					{{ FILE_UNTRUSTED_ID }}. The engine refuses this input until it reads a typed file id or a Shuffle block's own output:
					<ul>
						<li v-for="r in fileRefusedRows" :key="r.input">
							<code>{{ visibleText(r.input) }}</code> ← from <code>{{ visibleText(r.origin.name) }}</code>
						</li>
					</ul>
				</div>
			</div>

			<!-- SB-26B: the file id bound straight to a Shuffle block that still can't give it: why (its own inputs fed, or it loops) -->
			<div v-if="fileShuffleRefusedRows.length" class="rbc-al rbc-al--warn rb-taint-warn" data-test="file-shuffle-refused">
				<Icon name="carbon:warning-alt-filled" :size="16" class="rbc-al-icon" />
				<div>
					<strong>This Shuffle block can't give the file id here.</strong>
					<ul>
						<li v-for="r in fileShuffleRefusedRows" :key="r.input" data-test="file-shuffle-refused-row">
							<code>{{ visibleText(r.input) }}</code> ← from <code>{{ visibleText(r.shuffle.name) }}</code>:
							{{ fileShuffleRefusalText(r.kind) }}<template v-if="r.origin">
								(fetched data from <code>{{ visibleText(r.origin.name) }}</code>)
							</template>.
						</li>
					</ul>
				</div>
			</div>

			<!-- change block: inputs carrying untrusted data the engine refuses -->
			<div v-if="refusedRows.length" class="rbc-al rbc-al--warn rb-taint-warn">
				<Icon name="carbon:warning-alt-filled" :size="16" class="rbc-al-icon" />
				<div>
					<strong>Fetched data in a command the endpoint runs.</strong>
					The engine refuses these inputs until they read only typed values:
					<ul>
						<li v-for="r in refusedRows" :key="r.input">
							<code>{{ visibleText(r.input) }}</code> ← from <code>{{ visibleText(r.origin.name) }}</code>
						</li>
					</ul>
				</div>
			</div>

			<!-- where the run goes from here: read only (a connection is drawn on the canvas; its branch is changed in Advanced) -->
			<div class="rbc-fld rb-cfg-conns" data-test="cfg-connections">
				<span class="rbc-lb">Connections</span>
				<!-- DE-7: where a Decision's branches lead (a dot beside each word, never colour alone) -->
				<div v-if="branches" class="rb-cfg-branches" data-test="cfg-branches">
					<span class="rb-cfg-branches-label">Branches: </span>
					<template v-for="(g, gi) in branches" :key="g.branch">
						<span v-if="gi" class="rb-br-between"> · </span>
						<span class="rbc-kv rb-br-group" :data-branch="g.branch">
							<span class="rb-br-k">
								<span class="rb-br-dot" :class="`rb-br-dot--${g.branch}`" aria-hidden="true" />
								<span class="rb-br-word">{{ g.word }}</span>
							</span>
							<span class="rb-br-v">
								<span class="rb-br-arrow"> → </span>
								<template v-if="g.targets.length">
									<template v-for="(t, i) in g.targets" :key="`${g.branch}:${i}`">
										<span v-if="i" class="rb-br-sep">, </span>
										<bdi class="rb-br-target"><Breakable :text="t" mono /></bdi>
									</template>
								</template>
								<span v-else class="rb-br-empty">{{ BRANCH_EMPTY }}</span>
							</span>
						</span>
					</template>
					<p v-if="branchEmpty" class="rb-field-help rb-br-hint" data-test="cfg-branches-hint">{{ BRANCH_HINT }}</p>
				</div>
				<div v-else class="rbc-kv" data-test="cfg-conn-next">
					<span class="rbc-mu">Next</span>
					<span v-if="nextTargets.length" class="rb-conn-v">
						<Icon name="carbon:arrow-right" :size="14" class="rbc-mu3" />
						<span>
							<template v-for="(t, i) in nextTargets" :key="i">
								<span v-if="i">, </span>
								<bdi><Breakable :text="t" /></bdi>
							</template>
						</span>
					</span>
					<span v-else class="rb-conn-v rbc-mu3">{{ BRANCH_EMPTY }}</span>
				</div>
				<!-- CF-7: the failure path of a block that can fail: its target, or how to connect one -->
				<div v-if="failureRow" class="rbc-kv" data-test="cfg-conn-failure">
					<span class="rbc-mu">On failure</span>
					<span v-if="failureRow.targets.length" class="rb-conn-v">
						<Icon name="carbon:arrow-right" :size="14" class="rbc-mu3" />
						<span>
							<template v-for="(t, i) in failureRow.targets" :key="i">
								<span v-if="i">, </span>
								<bdi><Breakable :text="t" /></bdi>
							</template>
						</span>
					</span>
					<span v-else class="rb-conn-v rbc-mu3">
						<i class="rbc-dot rbc-dot--err" aria-hidden="true" />
						{{ FAILURE_NOT_CONNECTED }}
					</span>
				</div>
			</div>

			<!-- what later blocks can read from this one -->
			<div v-if="outputRows" class="rbc-fld rb-cfg-outputs" data-test="cfg-outputs">
				<span class="rbc-lb">Output, for later blocks</span>
				<div v-for="o in outputRows.rows" :key="o.key" class="rbc-kv rb-cfg-output" :class="{ child: o.child }">
					<span class="rbc-mono rbc-t12 rb-cfg-output-path"><Breakable :text="o.copyText" mono /></span>
					<span class="rbc-mu3 rbc-t12 rb-cfg-output-type">{{ o.typeWord }}</span>
				</div>
				<p v-if="outputRows.empty" class="rb-field-help">{{ outputRows.empty }}</p>
			</div>

			<!-- the block type's (or the Shuffle action's) full documentation -->
			<section v-if="aboutEntry" class="rb-cfg-disc" :class="{ open: disc.about }">
				<button
					type="button"
					class="rb-cfg-disc-head"
					:aria-expanded="disc.about ? 'true' : 'false'"
					:aria-controls="cfgId('disc-about')"
					data-test="cfg-disc-about"
					@click="disc.about = !disc.about"
				>
					<Icon :name="disc.about ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="14" />
					<span>{{ isActionBlock ? "About this action" : "About this block" }}</span>
				</button>
				<div v-if="disc.about" :id="cfgId('disc-about')" class="rb-cfg-disc-body rb-cfg-about">
					<ActionDoc :entry="aboutEntry" :app="aboutApp" />
				</div>
			</section>

			<!-- the loop, the approval rule, the data-safety chains, each connection's branch -->
			<section class="rb-cfg-disc" :class="{ open: disc.advanced }">
				<button
					type="button"
					class="rb-cfg-disc-head"
					:aria-expanded="disc.advanced ? 'true' : 'false'"
					:aria-controls="cfgId('disc-advanced')"
					data-test="cfg-disc-advanced"
					@click="disc.advanced = !disc.advanced"
				>
					<Icon :name="disc.advanced ? 'carbon:chevron-down' : 'carbon:chevron-right'" :size="14" />
					<span>Advanced</span>
					<span v-if="advancedNote" class="rbc-tag rb-cfg-disc-note" :class="advancedNote.cls">{{ advancedNote.text }}</span>
				</button>
				<div v-if="disc.advanced" :id="cfgId('disc-advanced')" class="rb-cfg-disc-body">
					<div class="rb-adv-block">
						<div class="rbc-lb rb-config-label">For each (run per list item)</div>
						<!-- SB-7: a change block, a Shuffle write or change block and "Recent runs" never loop (the server refuses them) -->
						<template v-if="foreachRefused">
							<span class="rb-field-help">{{ foreachRefused }}</span>
							<!-- RB-2D: a saved loop the server refuses still says what it loops over (the list to filter first) -->
							<span v-if="selectedNode.data.foreach" class="rb-field-help" data-test="foreach-refused-source">
								loops over: <code><Breakable :text="foreachText(selectedNode)" mono /></code>
							</span>
							<button v-if="selectedNode.data.foreach" type="button" class="rbc-link rb-link-btn" @click="clearForeach">
								<Icon name="carbon:close" :size="12" />
								Stop looping
							</button>
							<span v-if="selectedNode.data.foreach && readsCurrentItem" class="rb-field-help" data-test="foreach-refused-clears">
								{{ STOP_LOOPING_CLEARS_TEXT }}
							</span>
						</template>
						<template v-else>
							<button type="button" class="rbc-link rb-link-btn" @click="foreachPickerOpen = true">
								<Icon name="carbon:repeat" :size="12" />
								{{ selectedNode.data.foreach ? "Change the list" : "Choose a list to loop over" }}
							</button>
							<button v-if="selectedNode.data.foreach" type="button" class="rbc-link rb-link-btn" @click="clearForeach">
								<Icon name="carbon:close" :size="12" />
								Stop looping
							</button>
							<span v-if="selectedNode.data.foreach" class="rb-field-help">
								loops over: <code><Breakable :text="foreachText(selectedNode)" mono /></code>
							</span>
							<DatapathPicker v-if="foreachPickerOpen" :node="selectedNode" mode="foreach" @close="foreachPickerOpen = false" />
							<span v-if="foreachHint" class="rb-field-help rb-foreach-note">{{ foreachHint }}</span>
							<!-- SB-9: a looping datastore block that reads no item is refused; said here, where the loop was chosen -->
							<template v-if="foreachItemUnused">
								<p class="rb-ds-adv-warn" data-test="foreach-item-unused">
									<Icon name="carbon:warning-alt" :size="12" />
									<span>{{ DATASTORE_FOREACH_ITEM_UNUSED_TEXT }}</span>
								</p>
								<span v-if="foreachItemRemedy" class="rb-field-help" data-test="foreach-item-remedy">{{ foreachItemRemedy }}</span>
							</template>
						</template>
					</div>

					<div v-if="approvalRule" class="rb-adv-block">
						<div class="rbc-lb rb-config-label">Approval rules</div>
						<p class="rb-field-help">{{ visibleText(approvalRule) }}</p>
					</div>

					<div v-if="safetyChains.length" class="rb-adv-block">
						<div class="rbc-lb rb-config-label">Data safety chains</div>
						<ul class="rb-chain-list">
							<li v-for="r in safetyChains" :key="r.input">
								<code>{{ visibleText(r.input) }}</code>
								<template v-for="hop in r.chain" :key="hop.id">
									← <code>{{ visibleText(hop.name) }}</code>
								</template>
							</li>
						</ul>
					</div>

					<div v-if="outgoingEdges(selectedNode.id).length" class="rb-adv-block">
						<div class="rbc-lb rb-config-label">Connection branches</div>
						<!-- RB-33: read before each connection's "→ <target>", never shown -->
						<span :id="cfgId('conn-word')" hidden>{{ CONNECTION_WORD }}</span>
						<div v-for="(e, ei) in outgoingEdges(selectedNode.id)" :key="e.id" class="rb-field rb-field-sm">
							<label :id="cfgId(`conn-${ei}`)">→ {{ visibleText(edgeLabel(e.target)) }}</label>
							<div class="rb-conn-row">
								<n-select
									v-select-label="{ labelledby: `${cfgId('conn-word')} ${cfgId(`conn-${ei}`)}`, expanded: !!menuOpen[`conn:${e.id}`] }"
									size="small"
									v-bind="WIDE_SELECT"
									:value="e.branch || '__none__'"
									:options="branchOptionsFor(EDGE_BRANCH_OPTIONS, selectedNode.data.def, e.branch)"
									@update:value="v => setEdgeBranch(e.id, v)"
									@update:show="menuOpen[`conn:${e.id}`] = $event"
								/>
								<button
									type="button"
									class="rbc-btn rbc-btn--q rbc-btn--i rb-danger"
									title="Delete connection"
									:aria-label="`Delete connection to ${visibleText(edgeLabel(e.target))}`"
									@click="removeEdgeById(e.id)"
								>
									<Icon name="carbon:trash-can" :size="14" />
								</button>
							</div>
						</div>
					</div>

					<div v-if="incomingEdges.length" class="rb-adv-block">
						<div class="rbc-lb rb-config-label">Runs after</div>
						<ul class="rb-chain-list">
							<li v-for="e in incomingEdges" :key="e.id"><code>{{ visibleText(edgeLabel(e.source)) }}</code></li>
						</ul>
					</div>
				</div>
			</section>
		</div>

		<!-- the block as a whole: copy it, or take it off the canvas -->
		<div class="rbc-pf rb-cfg-foot">
			<button
				type="button"
				class="rbc-btn rbc-btn--ter"
				title="Duplicate block (same settings)"
				aria-label="Duplicate block"
				data-test="cfg-duplicate"
				@click="duplicateNode(selectedNode.id)"
			>
				<Icon name="carbon:copy" :size="14" />
				Duplicate
			</button>
			<span class="rbc-x" />
			<button type="button" class="rbc-btn rbc-btn--err" title="Delete block" aria-label="Delete block" data-test="cfg-delete" @click="removeNode(selectedNode.id)">
				<Icon name="carbon:trash-can" :size="14" />
				Delete
			</button>
		</div>

		<!-- Change action: the catalogue scoped to this app, in pick mode -->
		<div v-if="pickerOpen" class="rb-picker-overlay">
			<div class="rbc-hd rb-picker-bar">
				<span class="rbc-x">Change action</span>
				<button type="button" class="rbc-btn rbc-btn--q rbc-btn--s rbc-btn--i" title="Close" aria-label="Close" @click="closePicker">
					<Icon name="carbon:close" :size="14" />
				</button>
			</div>
			<div v-if="pickRefusal" class="rb-picker-refusal" role="alert">{{ visibleText(pickRefusal) }}</div>
			<div v-if="pendingPick" class="rb-picker-confirm">
				<span>Switching to <strong>{{ visibleText(pendingPick.displayName) }}</strong> clears the parameters you set.</span>
				<div class="rb-picker-confirm-actions">
					<button type="button" class="rbc-btn rbc-btn--pri" @click="applyPick(pendingPick)">Continue</button>
					<button type="button" class="rbc-btn rbc-btn--ter" @click="pendingPick = null">Cancel</button>
				</div>
			</div>
			<AppsBrowser
				v-else
				:catalog="cat"
				density="pane"
				pick
				:scope-app-id="pickerApp"
				@pick="onPick"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
// The selected block's settings (D15; the Console look's board A2): one panel wrapping the builder context's
// existing writers. The header names the block over its App › Action, with its risk word and a "more" menu
// (rename, notes, block id, Close). The body says what the block does, that a change needs approval, then one
// field per input (BindingField: one compact control, its source and explanations behind it), the chosen
// action's parameters, the taint warnings, where its connections lead and what it outputs. The block type's
// documentation ("About") and For each, the approval rule, the data-safety chains and each connection's branch
// ("Advanced") are disclosures at the end, closed until opened. The footer holds Duplicate and Delete.
import type { CatalogApp, CatalogEntry } from "./catalog"
import type { FileShuffleRefusalRow, TaintRow } from "./datapaths"
import type { Pickers } from "./pickerNotes"
import type { PlaybookNodeInputDef, PlaybookParamRow, ShuffleRisk } from "@/types/playbooks.d"
import { NInput, NInputNumber, NPopover, NSelect } from "naive-ui"
import { computed, nextTick, reactive, ref, useId, watch } from "vue"
import Icon from "@/components/common/Icon.vue"
import { useBuilderContext } from "@/views/responseBuilder/useBuilder"
import { buildActionDoc, DATASTORE_UNTRUSTED_TEXT } from "./actionDoc"
import ActionDoc from "./ActionDoc.vue"
import AppsBrowser from "./AppsBrowser.vue"
import BindingField from "./BindingField.vue"
import { BRANCH_EMPTY, BRANCH_HINT, decisionBranches, sentenceForNode } from "./blockSentence"
import BlockSentence from "./BlockSentence.vue"
import { attemptText, categoryOf, clockText, durationText, egressText, IDENTIFIER_INPUT, isoMs, nodeDurationPrecision, own, PARAM_INPUT, resultStatusView } from "./blockView"
import BoolParamField from "./BoolParamField.vue"
import Breakable from "./Breakable.vue"
import {
	APP_OF_TYPE,
	applyPreset,
	categoryEntryFor,
	RISK_WORD,
	shuffleAppsNamed,
	shuffleCategoryViews,
	shuffleNewestNamed,
	shuffleRunners,
	shuffleShared,
	shuffleUnreadApps,
	shuffleWorkflowEntries,
	shuffleWorkflowsListing,
	shuffleWorkflowsShared
} from "./catalog"
import { writeClipboard } from "./clipboard"
import DatapathPicker from "./DatapathPicker.vue"
import { refusedDatastore, refusedFileId, refusedFileShuffleSources, refusedUntrusted, taintChain } from "./datapaths"
import DatastoreFieldNotes from "./DatastoreFieldNotes.vue"
import { FAILURE_BRANCH } from "./edgeRouting"
import { branchOptionsFor, nodeRefSourceOf, readsBlockStatus, statusChipPlan, statusSideNote } from "./failurePaths"
import { ARGUMENT_WORD, CONNECTION_WORD, PARAMETER_WORD } from "./fieldNames"
import { dependencyIds, END_ID, spineEnds } from "./graphView"
import { rbIcon } from "./icons"
import { libraryLoadView } from "./libraryLoad"
import LibraryLoadNote from "./LibraryLoadNote.vue"
import { blockMayNotRun, MAY_NOT_RUN_WORD } from "./mayNotRun"
import { emptyPickers, pickersFailure, pickersFromResponse } from "./pickerNotes"
import { idList, vSelectLabel } from "./selectLabel"
import { bdiLabel, WIDE_SELECT } from "./selectMenu"
import {
	ARG_PREFIX,
	argInputName,
	argumentIssues,
	argumentsBound,
	credentialIssue,
	decodeArguments,
	encodeArguments,
	isJsonObjectText,
	isShuffleAction,
	isShuffleDatastoreType,
	isShuffleWorkflow,
	NOT_AN_INPUT,
	runnerOptionLabel,
	runnerOptions,
	runnerWarning,
	SHARED_ORG_CREDENTIAL,
	SHUFFLE_ACTIONS_UNREAD_ISSUE,
	SHUFFLE_APP_ID,
	SHUFFLE_DATASTORE_TYPE,
	SHUFFLE_RISK_BADGE,
	shuffleEntryKey,
	shuffleTypeHolds,
	shuffleWorkflowKey,
	stepsSummary,
	unknownArguments
} from "./shuffle"
import {
	anyToolCategory,
	categoryActionText,
	categoryAppId,
	labelResolution,
	parseCategoryRef,
	parseLabelRef,
	unresolvedWording,
	VALUE_ARG_INPUT
} from "./shuffleCategories"
import ShuffleCredentialRecheck from "./ShuffleCredentialRecheck.vue"
import ShuffleCredentialSetup from "./ShuffleCredentialSetup.vue"
import {
	DATASTORE_FOREACH_ITEM_UNUSED_TEXT,
	DATASTORE_MODE_LIST,
	datastoreItemRemedy,
	datastoreReadsItem,
	LIST_MODE_NOTE,
	listModeKeyBound
} from "./shuffleDatastore"
import { browseCategoriesCache, browseCategoryOf } from "./shuffleDatastoreBrowse"
import ShuffleDatastoreBrowser from "./ShuffleDatastoreBrowser.vue"
import ShuffleDestKeys from "./ShuffleDestKeys.vue"
import { FILE_UNTRUSTED_ID, fileIdProblem, fileShuffleRefusalText, isShuffleFileType } from "./shuffleFiles"
import ShuffleFilesBrowser from "./ShuffleFilesBrowser.vue"
import { foreachNote, foreachRefusal } from "./shuffleForeach"
import { matchedAtLaunchText, shuffleAppMissingText, shuffleNameRef } from "./shuffleLabels"
import { credentialSetup } from "./shuffleLibrary"
import ShuffleRiskReasons from "./ShuffleRiskReasons.vue"
import {
	isShuffleRunsType,
	RISK_UNCHECKED_HINT,
	RISK_UNCHECKED_RUN_HINT,
	RISK_UNCHECKED_TAG,
	RUNS_CHOSEN_LABEL,
	RUNS_CHOSEN_WORD,
	RUNS_NOTE,
	RUNS_PICK_LABEL
} from "./shuffleRuns"
import ShuffleRunsBlocked from "./ShuffleRunsBlocked.vue"
import { RISK_REASONS_HEAD } from "./shuffleWaiting"
import ShuffleWorkflowSteps from "./ShuffleWorkflowSteps.vue"
import { visibleText } from "./untrustedText"

const ctx = useBuilderContext()
// RB-12D: the selected block's "may not run" reasons (its type unavailable, or a `block_unavailable` warning on it)
const mayNotRun = computed(() => {
	const n = ctx.selectedNode?.value
	if (!n) return null
	return blockMayNotRun(n.data.def, ctx.issueMarks?.value?.get(n.id) ?? null)
})
const {
	selectedNode,
	selectedId,
	duplicateNode,
	removeNode,
	nodes,
	edges,
	customerCode,
	runStatus,
	cat,
	blockRef,
	// block name + notes (D09)
	blockNameError,
	setBlockName,
	useAutoName,
	setBlockNotes,
	BLOCK_NOTES_MAX,
	// action / artifact pickers
	currentArtifact,
	currentAction,
	selectedActionDesc,
	selectedActionParams,
	selectedArtifactParams,
	onSelectArtifact,
	onSelectAction,
	paramValue,
	setParam,
	setActionParam,
	setLiteral,
	actionsUnavailableText,
	actionCatalog,
	actionCatalogLoading,
	// sub-playbook
	isSubplaybookInput,
	playbookOptionsLoading,
	currentSubplaybook,
	subplaybookOptions,
	onSelectSubplaybook,
	subplaybookLabel,
	// for-each + branches
	setForeachNode,
	foreachText,
	outgoingEdges,
	// DE-7: the run inputs' values, for the header sentence (absent in some panels' test contexts)
	entities,
	setEdgeBranch,
	EDGE_BRANCH_OPTIONS,
	removeEdgeById
} = ctx

const nameInputRef = ref<InstanceType<typeof NInput> | null>(null)
// The header's "more" menu (a popover): the block's name, note and id, and Close. Opened from its button only.
const MORE_LABEL = "Rename, notes, block id"
const moreOpen = ref(false)
const moreBtnRef = ref<HTMLButtonElement | null>(null)
/** The body's scroller: back to its top when another block opens or the block is opened again from its card. */
const bodyRef = ref<HTMLElement | null>(null)
// The disclosures at the end of the body: closed until opened; Advanced starts open on a loop the run refuses.
const disc = reactive({ about: false, advanced: false })
// D16: Advanced's "For each" list is chosen through the datapath picker (foreach mode), reusing the
// same component as the input-side picker. v-if-gated and closed by default.
const foreachPickerOpen = ref(false)
// RB-2D: what Stop looping does to the block's "Current item" inputs (setForeachNode empties them)
const STOP_LOOPING_CLEARS_TEXT = "Stop looping also empties every input that reads the current item."
const readsCurrentItem = computed(() =>
	Object.values(selectedNode.value?.data.bindings ?? {}).some(b => !!b && typeof b === "object" && "item" in b)
)
function clearForeach() {
	if (selectedNode.value) setForeachNode(selectedNode.value, null)
}
// SB-7: why this block can't loop over a list (the server's own wording), or null; and the note a Shuffle read block shows.
// SB-9: the bindings too, so a datastore read listing its category is refused here (shuffle_datastore_list_in_foreach)
const foreachRefused = computed(() =>
	selectedNode.value ? foreachRefusal(selectedNode.value.data.def.type, selectedNode.value.data.def.risk, selectedNode.value.data.bindings) : null
)
const foreachHint = computed(() => (selectedNode.value ? foreachNote(selectedNode.value.data.def.type) : null))
// SB-9: a looping datastore read or write whose key (or a write's value) reads no item is refused
// (shuffle_datastore_foreach_item_unused); the Advanced tab says so beside the loop, with the builder's way to fix it
const foreachItemUnused = computed(() => {
	const n = selectedNode.value
	if (!n || !n.data.foreach || foreachRefused.value) return false
	return !datastoreReadsItem(n.data.def.type, n.data.bindings)
})
const foreachItemRemedy = computed(() => (selectedNode.value ? datastoreItemRemedy(selectedNode.value.data.def.type) : null))

/** A loop the run refuses as it is: said on Advanced's header, which then starts open. */
const advancedIssue = computed(() => foreachItemUnused.value || (!!foreachRefused.value && !!selectedNode.value?.data.foreach))
const advancedNote = computed(() => {
	if (advancedIssue.value) return { text: "Check the loop", cls: "rbc-tag--warn" }
	return selectedNode.value?.data.foreach ? { text: "Loops", cls: "" } : null
})
disc.advanced = advancedIssue.value

const category = computed(() => (selectedNode.value ? categoryOf(selectedNode.value.data.def) : "investigate"))
// The header's word for what kind of block this is: the block's action type (the backend's `action_type`, which
// mirrors categoryOf: a change is "contain", a fetch "investigate"), in a word. Always a word: the tint (the
// category tile's hue) only repeats it.
const CATEGORY_TAG: Readonly<Record<string, { word: string; cls: string }>> = {
	investigate: { word: "Read", cls: "rbc-tag--info" },
	write: { word: "Write", cls: "rbc-tag--pri" },
	change: { word: "Contain", cls: "rbc-tag--err" },
	prompt: { word: "Prompt", cls: "rbc-tag--warn" },
	logic: { word: "Logic", cls: "" },
	playbook: { word: "Playbook", cls: "" }
}
const riskTag = computed(() => (selectedNode.value ? (own(CATEGORY_TAG, category.value) ?? null) : null))
// A change runs only once approved, as the approver: the short notice (the whole rule is Advanced's "Approval rules")
const NEEDS_APPROVAL_WORD = RISK_WORD.change
const NEEDS_APPROVAL_TEXT = "It runs as the approver, after their own checks."
const needsApproval = computed(() => selectedNode.value?.data.def.risk === "change")
/** A status tone as a tag tint (the word and the icon say the status; the tint repeats it). */
const TONE_TAG: Readonly<Record<string, string>> = { success: "rbc-tag--ok", error: "rbc-tag--err", warning: "rbc-tag--warn", info: "rbc-tag--info", primary: "rbc-tag--pri" }
function toneTag(tone: string): string {
	return own(TONE_TAG, tone) ?? ""
}
// Where the pane floats over the canvas (under 1280px, a sheet, maximized) the header also holds a Close button
const paneFloats = computed(() => ["overlay", "sheet", "maximized"].includes(ctx.ws?.rightState?.value ?? ""))
function closeBlock() {
	moreOpen.value = false
	selectedId.value = null
}
/** Esc in the "more" menu closes it and gives focus back to its button (the block stays open). */
function closeMore() {
	moreOpen.value = false
	moreBtnRef.value?.focus()
}
// the menu opens on its Name box, as the pencil did
watch(moreOpen, async open => {
	if (!open) return
	await nextTick()
	await nextTick()
	nameInputRef.value?.focus?.()
})
const result = computed(() => selectedNode.value?.data.result ?? null)
const status = computed(() => (result.value?.status ? resultStatusView(result.value) : null))
// D34: "Re-run attempt N" once an interrupted block was run again (R18 `attempt`); '' otherwise.
const attempt = computed(() => attemptText(result.value?.attempt))
const lastRunText = computed(() => {
	const r = result.value
	if (!r) return ""
	const parts: string[] = []
	if (r.summary) parts.push(r.summary)
	const started = clockText(r.started_at)?.utc
	if (started) {
		const ms = isoMs(r.finished_at) - isoMs(r.started_at)
		// RB-19: a whole-second 0 the server says it measured ran "under 1 s"; a genuine 0 ms keeps "started".
		const prec = nodeDurationPrecision(r)
		const ran = Number.isFinite(ms) && (ms > 0 || (ms === 0 && r.duration_precision === "s"))
		parts.push(ran ? `ran in ${durationText(ms, prec)}` : `started ${started}`)
	}
	return parts.join(" · ")
})

// --- labels + the App › Action breadcrumb ------------------------------------
function labelOf(id: string): string | undefined {
	return blockRef ? blockRef(id) : undefined
}
const nodeList = computed(() => nodes?.value ?? [])

// --- DE-7: the block read as a sentence, and a Decision's branches -----------
const blockLabels = computed<Record<string, string>>(() => Object.fromEntries(nodeList.value.map(n => [n.id, n.data.name || n.data.def.label])))
const sentence = computed(() => {
	const n = selectedNode.value
	if (!n) return null
	return sentenceForNode(n.data.def, n.data.bindings ?? {}, n.data.result ?? null, blockLabels.value, { ...(entities ?? {}) })
})
const branches = computed(() => {
	const n = selectedNode.value
	if (!n || n.data.def.type !== "decision") return null
	return decisionBranches(n.id, outgoingEdges ? outgoingEdges(n.id) : [], id => labelOf(id) ?? id)
})
// an empty True or False branch says how to connect it
const branchEmpty = computed(() => !!branches.value?.some(g => (g.branch === "true" || g.branch === "false") && !g.targets.length))
const catalogModel = computed(() => cat?.model?.value ?? null)
/** RB-31: what the library read left, under the sub-playbook picker (an older catalogue without it reads as answered). */
const libraryShown = computed(() => libraryLoadView(cat?.libraryLoad?.value))
function retryLibrary() {
	void cat?.reload?.("library")
}
const apps = computed(() => catalogModel.value?.apps ?? [])
function appById(id: string | null | undefined): CatalogApp | null {
	return (id && apps.value.find(a => a.id === id)) || null
}

// --- the chosen action / artifact card ---------------------------------------
// SH2: a Shuffle action block (its app's action, configured from the action's schema) or workflow block
const nodeType = computed(() => selectedNode.value?.data.def.type ?? "")
const shuffleAction = computed(() => isShuffleAction(nodeType.value))
const shuffleWorkflow = computed(() => isShuffleWorkflow(nodeType.value))
const shuffleBlock = computed(() => shuffleAction.value || shuffleWorkflow.value)
// SB-5: a Shuffle datastore block (read, write or delete one key): no Shuffle action card, its own field notes
const datastoreBlock = computed(() => isShuffleDatastoreType(nodeType.value))
// SB-6: "Recent runs of a Shuffle workflow": its workflow is picked from the customer's list below, whatever its risk
const runsBlock = computed(() => isShuffleRunsType(nodeType.value))
// SB-5: a read set to list its category's keys (its key is then not used)
const datastoreListMode = computed(
	() => nodeType.value === "shuffle_datastore_read" && typeof selectedNode.value?.data.bindings.mode === "string"
		&& selectedNode.value.data.bindings.mode.trim() === DATASTORE_MODE_LIST
)
// SB-5: such a read whose key is still bound to a value: the server checks that binding whatever the mode (taint.py
// DATASTORE_ID_INPUTS), so the Key field stays on screen with a way to clear it
const datastoreListKeyBound = computed(
	() => datastoreListMode.value && listModeKeyBound(selectedNode.value?.data.bindings)
)
function clearDatastoreKey() {
	const node = selectedNode.value
	if (node) setLiteral(node, "key", "")
}
// SB-17D: the datastore browser under the category: what it may offer (a write only writable categories, a delete only
// deletable ones), the block's typed category (null while it is bound to an entity or another value: then no browser),
// and whether a key can be picked (not while the key is bound, nor while a read lists its whole category)
const datastorePurpose = computed<"read" | "write" | "delete">(() =>
	nodeType.value === SHUFFLE_DATASTORE_TYPE.write ? "write" : nodeType.value === SHUFFLE_DATASTORE_TYPE.delete ? "delete" : "read"
)
const dsCategoryLiteral = computed<string | null>(() => {
	const b = selectedNode.value?.data.bindings.category
	return b === undefined ? "" : typeof b === "string" ? b : null
})
const dsKeyPickable = computed(() => {
	const b = selectedNode.value?.data.bindings.key
	return (b === undefined || typeof b === "string") && !datastoreListMode.value
})
function onDatastorePickCategory(name: string) {
	const node = selectedNode.value
	if (node) setLiteral(node, "category", name)
}
function onDatastoreUseKey(key: string, category: string) {
	const node = selectedNode.value
	if (!node) return
	setLiteral(node, "key", key)
	const typed = node.data.bindings.category
	// RB-25: a blank typed category reads the server's default (from the categories answer the browser read), else "copilot"
	const code = cat?.shuffleCustomer?.value ?? null
	const serverDefault = cat && code ? browseCategoriesCache(cat).get(code)?.defaultCategory : null
	if (category && browseCategoryOf(typeof typed === "string" ? typed : "", serverDefault).toLowerCase() !== category.toLowerCase())
		setLiteral(node, "category", category)
}
// SB-26: "Read a Shuffle file": its typed id (null while it is bound to anything but a typed value: then no browser),
// what the server would say of it, and the id a picked row types in
const fileBlock = computed(() => isShuffleFileType(nodeType.value))
const fileIdLiteral = computed<string | null>(() => {
	const b = selectedNode.value?.data.bindings.file_id
	return b === undefined ? "" : typeof b === "string" ? b : null
})
const fileIdIssue = computed(() => (fileBlock.value && fileIdLiteral.value !== null ? fileIdProblem(fileIdLiteral.value) : null))
/** The typed-id note's id, read with the id's box (aria-describedby). */
const fileIdIssueId = `rb-file-id-err-${useId()}`
// RB-33: every Configure, Info and Advanced control is named by its visible label (label for + an input id, or
// aria-labelledby where naive's focusable element isn't the input), with ids unique per panel instance; a repeated row's
// name starts with its row word ("Argument url"). Ids are index-based, never built from a (catalogue) name.
const cfgUid = useId()
function cfgId(part: string): string {
	return `rb-cfg-${part}-${cfgUid}`
}
/** Whether each select's menu is open (aria-expanded), keyed sub | cred | runner | param:<name> | conn:<edge id>. */
const menuOpen = reactive<Record<string, boolean>>({})
/** A parameter row's name: its row word, then its label. */
function paramLabelledBy(i: number): string {
	return `${cfgId("param-word")} ${cfgId(`p-${i}-name`)}`
}
/** What describes a parameter row's control: whether it is required, its description, default and error, each only while shown. */
function paramDescribedBy(p: PlaybookParamRow, i: number): string | undefined {
	return idList(
		cfgId(`p-${i}-req`),
		!!p.description && cfgId(`p-${i}-desc`),
		p.default != null && p.default !== "" && cfgId(`p-${i}-default`),
		!!argIssue(p.name) && cfgId(`p-${i}-err`)
	)
}
function onUseFile(id: string) {
	const node = selectedNode.value
	if (node) setLiteral(node, "file_id", id)
}
const shuffleCustomer = computed(() => cat?.shuffleCustomer?.value ?? null)
function literalOf(name: string): string {
	const b = selectedNode.value?.data.bindings[name]
	return typeof b === "string" ? b : ""
}
// a reopened playbook's Shuffle block needs its customer's catalogue for its schema: read it when one is selected
watch(
	[() => selectedNode.value?.id, shuffleBlock, runsBlock, shuffleCustomer],
	() => {
		if (shuffleBlock.value || runsBlock.value) cat?.load?.("shuffle")
	},
	{ immediate: true }
)

const isActionBlock = computed(() => {
	const t = nodeType.value
	return t === "copilot_action" || t === "velociraptor_collect" || shuffleBlock.value
})
const chooseText = computed(() => {
	if (shuffleAction.value) return "Choose a Shuffle action"
	if (shuffleWorkflow.value) return "Choose a workflow"
	return nodeType.value === "copilot_action" ? "Choose an action" : "Choose an artifact"
})
// SH6: a template's Shuffle block names its app (or workflow) by name, `name:<App>`, resolved per customer by the
// backend at validate and launch. The binding is never rewritten (templates stay portable): the name is matched in
// the loaded catalogue only to show the app's version, credentials and argument fields.
const appRef = computed(() => (shuffleAction.value ? shuffleNameRef(literalOf("app_id")) : null))
// SH10: an "any tool" block names the category (`category:EDR`) and the action by its label (`label:Isolate host`),
// resolved per customer by the backend at Validate and launch; the bindings are never rewritten here.
const categoryRef = computed(() => (shuffleAction.value ? parseCategoryRef(literalOf("app_id")) : null))
const labelRef = computed(() => (categoryRef.value ? parseLabelRef(literalOf("action")) : null))
/** The category's display name ("EDR"); null for a category this UI doesn't know. */
const categoryDisplay = computed(() => {
	const key = categoryRef.value?.key
	return key ? (anyToolCategory(key)?.display ?? key) : null
})
const wfRef = computed(() => (shuffleWorkflow.value ? shuffleNameRef(literalOf("workflow_id")) : null))
/** The customer's Shuffle apps with that exact name, and whether the catalogue was read (never "missing" before). */
const namedApps = computed(() => (appRef.value ? shuffleAppsNamed(cat?.sources?.value?.shuffle, appRef.value) : null))
/** SB-25D: the customer's Shuffle apps whose actions CoPilot didn't read (listed, but none of their actions checked). */
const unreadIds = computed(() => new Set(shuffleUnreadApps(cat?.sources?.value?.shuffle).map(u => u.appId)))
/**
 * SB-25D: a Shuffle action block on an app whose actions weren't read: its literal app (or every app its `name:` ref
 * matches) is unread. Never for an "any tool" block (its category says so itself).
 */
/**
 * The app a `name:<App>` block resolves to, as the backend resolves it: the newest version of that name (null when
 * none, or two share the newest version). Validate and launch judge the block by this app alone.
 */
const namedNewest = computed(() => (appRef.value ? shuffleNewestNamed(cat?.sources?.value?.shuffle, appRef.value) : null))
const appActionsUnread = computed(() => {
	if (!shuffleAction.value || categoryRef.value) return false
	// a `name:` ref is judged by its newest version only (an older version read doesn't make the block runnable)
	if (appRef.value && namedNewest.value) return unreadIds.value.has(namedNewest.value)
	const ids = appRef.value ? (namedApps.value?.appIds ?? []) : [literalOf("app_id")].filter(Boolean)
	return ids.length > 0 && ids.every(id => unreadIds.value.has(id))
})
/**
 * The catalogue entry a `name:<App>` action block matches: the newest version's action when that version is known
 * (never an older version's documentation and risk), else the first app of that name offering the action.
 */
function namedActionEntry(cust: string, name: string, action: string): CatalogEntry | null {
	const model = catalogModel.value
	if (!model) return null
	if (namedNewest.value) return model.byKey.get(shuffleEntryKey(cust, namedNewest.value, action)) ?? null
	for (const id of namedApps.value?.appIds ?? []) {
		const e = model.byKey.get(shuffleEntryKey(cust, id, action))
		if (e) return e
	}
	return (
		model.entries.find(
			e => e.meta.kind === "shuffle" && e.meta.shuffle?.customer === cust && e.meta.shuffle.appName === name && e.identifier === action
		) ?? null
	)
}
const actionEntry = computed<CatalogEntry | null>(() => {
	const node = selectedNode.value
	if (!node || !catalogModel.value) return null
	const byKey = catalogModel.value.byKey
	if (shuffleAction.value) {
		const appId = literalOf("app_id")
		const action = literalOf("action")
		const cust = shuffleCustomer.value
		if (!cust || !appId || !action) return null
		if (categoryRef.value) return categoryEntryFor(catalogModel.value, cust, appId, action)
		if (appRef.value) return namedActionEntry(cust, appRef.value, action)
		return byKey.get(shuffleEntryKey(cust, appId, action)) ?? null
	}
	if (shuffleWorkflow.value) {
		const id = literalOf("workflow_id")
		const cust = shuffleCustomer.value
		if (!cust || !id) return null
		const ref = wfRef.value
		if (ref) return shuffleWorkflowEntries(catalogModel.value, cust).find(e => e.displayName === ref) ?? null
		return byKey.get(shuffleWorkflowKey(cust, id)) ?? null
	}
	if (node.data.def.type === "copilot_action") {
		const name = currentAction(node)
		return name ? byKey.get(`copilot-actions:${name}`) ?? null : null
	}
	if (node.data.def.type === "velociraptor_collect") {
		const name = currentArtifact(node)
		return name ? byKey.get(`velociraptor:collect:${name}`) ?? null : null
	}
	return null
})
const breadcrumb = computed(() => {
	const node = selectedNode.value
	if (!node) return ""
	// "App · action" under the name (the chosen action's whole path is in its documentation, under About)
	const entry = actionEntry.value
	if (entry) return [appById(entry.appId)?.label || entry.appId, entry.displayName].filter(Boolean).join(" · ")
	const app = appById(node.data.def.app || own(APP_OF_TYPE, node.data.def.type))
	return [app?.label, node.data.def.label].filter(Boolean).join(" · ")
})
const actionDesc = computed(() => actionEntry.value?.description || (selectedNode.value ? selectedActionDesc(selectedNode.value) : ""))
// What the block does, in the body's first lines: the chosen action's or artifact's description, else the block type's
const summaryFromAction = computed(() => !!actionDesc.value)
const summaryText = computed(() => actionDesc.value || selectedNode.value?.data.def.description || "")
/** A description past this many characters shows its first sentence, and the rest under "More". */
const SUMMARY_LONG = 160
const FIRST_SENTENCE = /^(.{40,}?[.!?])\s+(?=[A-Z])(.+)$/s
const summary = computed(() => {
	// a change's own "Needs approval." is the notice right under it
	const whole = needsApproval.value ? summaryText.value.replace(/\s+Needs approval\.$/, "") : summaryText.value
	const m = whole.length > SUMMARY_LONG ? FIRST_SENTENCE.exec(whole) : null
	return { whole, lead: m ? m[1] : whole, rest: m ? m[2] : "" }
})
const summaryOpen = ref(false)
/** The label of the chosen action's field: what kind of thing the block runs. */
const actionWord = computed(() => {
	if (shuffleWorkflow.value) return "Workflow"
	return nodeType.value === "velociraptor_collect" ? "Artifact" : "Action"
})
const actionRisk = computed(() => (actionEntry.value ? buildActionDoc(actionEntry.value, appById(actionEntry.value.appId)).risk.sentence : ""))
/** Why a Shuffle block's action or workflow isn't shown: the Shuffle app's state, else not in the catalogue. */
const shuffleMissing = computed(() => {
	if (!shuffleBlock.value || actionEntry.value) return ""
	const app = appById(SHUFFLE_APP_ID)
	if (!app) return "This backend doesn't offer Shuffle blocks"
	// SB-1: a shared org says the server's fixed text, never a generic "Not available"
	if (app.status !== "ready" && app.status !== "degraded") return app.sharedReason || app.statusText
	// SB-1 (PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG): a shared org's workflows are never listed, so none is "missing"
	if (shuffleWorkflow.value) {
		const sharedText = shuffleWorkflowsShared(cat?.sources?.value?.shuffle)
		if (sharedText) return sharedText
	}
	// SH10: an "any tool" block the customer's catalogue doesn't list: said per what is missing, never as a vendor's
	if (categoryRef.value) {
		const views = shuffleCategoryViews(cat?.sources?.value?.shuffle)
		if (!views) return "This customer's tool choices couldn't be read from Shuffle; Validate checks it"
		const key = categoryRef.value.key
		if (!key) return "CoPilot doesn't know this tool category; Validate refuses it"
		// the category's own state first: no tool chosen (or not activated, or unreadable) is the problem, not the label
		const view = views.find(v => v.key === key)
		const catState = view ? labelResolution(view, null) : null
		const stop = ["unset", "not_installed", "actions_unavailable", "actions_unread"]
		if (catState && stop.includes(catState.state)) {
			return catState.text
		}
		if (!labelRef.value) return "Choose a label"
		const cust = shuffleCustomer.value ?? "this customer"
		return `${labelRef.value.label} isn't a label listed for ${cust}'s ${categoryDisplay.value} tool; Validate checks it`
	}
	// SH6: a `name:<App>` app this customer's Shuffle lacks says what SH5's `shuffle_app_missing` issue says; before
	// the catalogue is read, nothing (the name-ref line says it is matched at launch)
	if (appRef.value) {
		if (!namedApps.value?.loaded) return ""
		if (!namedApps.value.appIds.length) return shuffleAppMissingText(appRef.value)
	}
	// SB-25D: the app is listed but its actions weren't read: the server's shuffle_actions_unread issue, never "isn't in"
	if (appActionsUnread.value) return SHUFFLE_ACTIONS_UNREAD_ISSUE
	const named = shuffleAction.value ? literalOf("action") : (wfRef.value ?? literalOf("workflow_id"))
	if (!named) return ""
	const cust = shuffleCustomer.value ?? "this customer"
	return shuffleAction.value ? `${named} isn't in ${cust}'s Shuffle catalogue` : `Workflow ${named} isn't among ${cust}'s Shuffle workflows`
})
/** SH10: an "any tool" block that doesn't resolve for this customer: what the analyst can do about it. */
const anyToolNextStep = computed(() => {
	const key = categoryRef.value?.key
	if (!key) return ""
	const sc = actionEntry.value?.meta.shuffleCategory
	if (sc) return unresolvedWording(sc.state, sc.appName, sc.display)?.nextStep ?? ""
	const view = shuffleCategoryViews(cat?.sources?.value?.shuffle)?.find(v => v.key === key)
	if (!view) return ""
	const res = labelResolution(view, null)
	if (!["unset", "not_installed", "actions_unavailable", "actions_unread"].includes(res.state)) return ""
	return unresolvedWording(res.state, res.appName, view.display)?.nextStep ?? ""
})
/** What a Shuffle block that the catalogue can't show runs, as stored: `app › action`, or the workflow's id. */
const shuffleStored = computed(() => {
	if (!shuffleBlock.value || actionEntry.value) return ""
	if (shuffleAction.value) {
		if (categoryDisplay.value && labelRef.value) return categoryActionText(categoryDisplay.value, labelRef.value.label)
		const parts = [appRef.value ?? literalOf("app_id"), literalOf("action")].filter(Boolean)
		return parts.join(" › ")
	}
	return wfRef.value ?? literalOf("workflow_id")
})
/** SH6: "<App> (matched in the customer's Shuffle at launch)" for a block naming its app or workflow by name. */
const nameRefText = computed(() => {
	if (categoryRef.value) return "Matched to this customer's chosen tool and its action with this label when validated and launched"
	const ref = appRef.value ?? wfRef.value
	return ref ? matchedAtLaunchText(ref) : ""
})
/** The Shuffle facts the action card shows (app, version and categories, or a workflow's steps, apps and triggers). */
const shuffleFacts = computed<string[]>(() => {
	const entry = actionEntry.value
	const sh = entry?.meta.shuffle
	if (!entry || !sh) return []
	const out: string[] = []
	if (entry.meta.kind === "shuffle_category") {
		out.push(entry.meta.shuffleCategory?.resolution ?? "")
	} else if (entry.meta.kind === "shuffle") {
		const head = sh.version ? `${sh.appName} ${sh.version}` : sh.appName
		out.push(sh.categories.length ? `${head} · ${sh.categories.join(", ")}` : head)
	} else {
		const parts: string[] = []
		if (typeof sh.steps === "number") parts.push(`${sh.steps.toLocaleString()} ${sh.steps === 1 ? "step" : "steps"}`)
		if (sh.apps?.length) parts.push(`apps: ${sh.apps.join(", ")}`)
		if (sh.triggers?.length) parts.push(`triggers: ${sh.triggers.join(", ")}`)
		if (parts.length) out.push(parts.join(" · "))
	}
	const risk = SHUFFLE_RISK_BADGE[sh.risk].word
	out.push(entry.egress ? `${risk} · ${egressText(entry.egress)}` : risk)
	return out
})
// SH4: the workflow's steps (from the catalogue's `steps_detail`), and Shuffle refusing runs
const workflowStepsShown = computed(() => {
	const entry = actionEntry.value
	return entry?.meta.kind === "shuffle_workflow" ? (entry.meta.shuffle?.stepsDetail ?? []) : []
})
const runsBlocked = computed(() => (shuffleBlock.value ? (appById(SHUFFLE_APP_ID)?.warning ?? "") : ""))

// --- SH6: a workflow block with no workflow yet (a template's): pick one of this customer's workflows -------
const NEEDS_BLOCK: Readonly<Record<ShuffleRisk, string>> = {
	read: "a read-only Shuffle block",
	write: "a Shuffle block that writes",
	change: "a Shuffle block that needs approval"
}
/** SH10: the label resolves now to an action this block's type can't hold (a weaker type is refused). */
const typeHoldWarning = computed(() => {
	const entry = actionEntry.value
	const sc = entry?.meta.shuffleCategory
	const sh = entry?.meta.shuffle
	if (!entry || !sc || !sh || sc.state !== "resolved" || shuffleTypeHolds(nodeType.value, sh.risk)) return ""
	return `${sc.appName ?? "The chosen tool"}'s action for this label needs ${NEEDS_BLOCK[sh.risk]}: delete this block and add ${entry.displayName} again from Apps & Actions.`
})
const workflowPrompt = computed(() => {
	// SB-6: a "Recent runs" block always shows the list (with the one it lists marked): it has no action card
	if (runsBlock.value) return true
	const b = selectedNode.value?.data.bindings.workflow_id
	return shuffleWorkflow.value && (b === undefined || b === null || (typeof b === "string" && !b.trim()))
})
interface WorkflowChoice {
	entry: CatalogEntry
	risk: ShuffleRisk
	summary: string
	/** Why this block can't hold it (it needs a stronger block type); '' when it can (always, on a "Recent runs" block). */
	refusal: string
	/** SB-6: its risk is a guess (an app of one of its steps couldn't be read). */
	riskUnchecked: boolean
	/** SB-15: why its risk needs approval, each line the server's text. */
	reasons: string[]
	/** SBD-4: CoPilot's argument keys its steps send to a destination (`dest_keys`; untrusted). */
	destKeys: string[]
	/** SBD-4: a step sends the whole argument to a destination. */
	wholeArgument: boolean
	/** SB-6: the workflow the block lists now. */
	current: boolean
}
const workflowChoices = computed<WorkflowChoice[]>(() => {
	if (!workflowPrompt.value || !catalogModel.value) return []
	const chosen = runsBlock.value ? literalOf("workflow_id").trim() : ""
	const chosenName = chosen ? shuffleNameRef(chosen) : null
	return shuffleWorkflowEntries(catalogModel.value, shuffleCustomer.value).flatMap(entry => {
		const sh = entry.meta.shuffle
		if (!sh) return []
		const steps = sh.stepsDetail ?? []
		const total = typeof sh.steps === "number" ? sh.steps : null
		// SB-6: listing a workflow's runs runs nothing, so a "Recent runs" block takes any of them
		const holds = runsBlock.value || shuffleTypeHolds(nodeType.value, sh.risk)
		return [
			{
				entry,
				risk: sh.risk,
				summary: steps.length ? stepsSummary(steps, total) : total !== null ? `${total.toLocaleString()} ${total === 1 ? "step" : "steps"}` : "",
				refusal: holds ? "" : `That one needs ${NEEDS_BLOCK[sh.risk]}: add it from Apps & Actions instead.`,
				riskUnchecked: sh.riskUnchecked === true,
				reasons: sh.riskReasons ?? [],
				destKeys: sh.destKeys ?? [],
				wholeArgument: sh.wholeArgumentToDestination === true,
				current: !!chosen && (chosenName !== null ? entry.displayName === chosenName : entry.identifier === chosen)
			}
		]
	})
})
const workflowsListing = computed(() => shuffleWorkflowsListing(cat?.sources?.value?.shuffle))
/** SB-1 (PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG): a shared org's workflows aren't listed: the server's text says why. */
const workflowsShared = computed(() => shuffleWorkflowsShared(cat?.sources?.value?.shuffle))
const workflowsLoading = computed(() => !workflowsListing.value.loaded && !!cat?.sources?.value?.shuffle?.loading)
/** "No workflows" only when the list was read for this customer: a failed or unread list never reads as empty. */
const workflowsListed = computed(() => workflowsListing.value.loaded && !workflowsShared.value)
/** Why the list isn't shown: the workflows request failed, else the Shuffle app's own state (no customer, unavailable). */
const workflowsUnread = computed(() => {
	if (workflowsShared.value) return workflowsShared.value
	if (workflowsListing.value.loaded || workflowsLoading.value) return ""
	if (workflowsListing.value.error) return `The workflows couldn't be read: ${workflowsListing.value.error}`
	const app = appById(SHUFFLE_APP_ID)
	if (!app) return "This backend doesn't offer Shuffle blocks"
	// SB-1: a shared org says the server's fixed text
	return app.status === "ready" || app.status === "degraded" ? "" : app.sharedReason || app.statusText
})
/** Ask the customer's Shuffle again, as Apps & Actions' retry does (only offered when a read failed). */
const workflowsRetry = computed(() => !!workflowsListing.value.error || appById(SHUFFLE_APP_ID)?.retry === "shuffle")
function retryWorkflows() {
	cat?.load?.("shuffle", true)
}
/** SB-6: a "Recent runs" block's workflow that the customer's listed workflows don't hold (said once they are read). */
const runsStoredMissing = computed(() => {
	if (!runsBlock.value || !workflowsListed.value) return ""
	const id = literalOf("workflow_id").trim()
	if (!id || workflowChoices.value.some(c => c.current)) return ""
	return `Workflow ${shuffleNameRef(id) ?? id} isn't among ${shuffleCustomer.value ?? "this customer"}'s Shuffle workflows`
})
/**
 * SB-6: the workflow a "Recent runs" block lists, named: the listed workflow's name, else its `name:` reference or
 * stored id, so the choice stays visible (and clearable by picking another) while the customer's list isn't read.
 */
const runsChosen = computed(() => {
	if (!runsBlock.value) return ""
	const id = literalOf("workflow_id").trim()
	if (!id) return ""
	const listed = workflowChoices.value.find(c => c.current)
	return listed ? listed.entry.displayName : (shuffleNameRef(id) ?? id)
})
/** Writes the picked workflow's real id (the auto name follows it; the execution argument is kept). */
function pickWorkflow(choice: WorkflowChoice) {
	const node = selectedNode.value
	if (!node || choice.refusal) return
	setLiteral(node, "workflow_id", choice.entry.identifier)
}

// --- SH4: the runner (environment) a Shuffle action runs on --------------------------------------------------
// Offered only when the block type declares `environment` (the server refuses an unknown input), and only while it
// holds a literal (a value bound to a block output keeps its raw editor).
const runnerPicker = computed(() => {
	const node = selectedNode.value
	if (!node || !shuffleAction.value || !node.data.def.inputs.some(i => i.name === "environment")) return false
	const b = node.data.bindings.environment
	return b === undefined || b === null || typeof b === "string"
})
const runners = computed(() => shuffleRunners(cat?.sources?.value?.shuffle))
/** SB-1 (PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG): why a shared org lists only its Shuffle Cloud runners. */
const sharedView = computed(() => shuffleShared(cat?.sources?.value?.shuffle))
const runnersLoading = computed(() => !runners.value.loaded && !runners.value.error && !!cat?.sources?.value?.shuffle?.loading)
const runnerSelectOptions = computed(() =>
	runnerOptions(runners.value.views, literalOf("environment")).map(o => ({ label: visibleText(o.label), value: o.value }))
)
const runnerIssue = computed(() => runnerWarning(runners.value.views, literalOf("environment"), runners.value.loaded))
function onPickRunner(v: string | null) {
	const node = selectedNode.value
	if (node) node.data.bindings.environment = v ?? ""
}

const actionUnavailable = computed(() => {
	const node = selectedNode.value
	if (shuffleBlock.value) return shuffleMissing.value
	if (!node || node.data.def.type !== "copilot_action") return ""
	return !actionCatalog.value.length && !actionCatalogLoading.value ? actionsUnavailableText.value : ""
})

// the inputs shown in Configure: never the parameters JSON, never the action/artifact identifier (the card owns it)
const configurableInputs = computed(() => {
	const node = selectedNode.value
	if (!node) return []
	const type = node.data.def.type
	const identifier = own(IDENTIFIER_INPUT, type)?.input
	const hideIdentifier = type === "copilot_action" || type === "velociraptor_collect" || shuffleBlock.value
	const known = !!actionEntry.value
	return node.data.def.inputs.filter(inp => {
		// SH4: a literal runner is the Runner picker's; one bound to a block output keeps the raw editor
		if (inp.name === "environment" && runnerPicker.value) return false
		if (shuffleAction.value) {
			// the action card owns the app and the action; the credential picker and the fields own the rest once the
			// action is known. Unknown, or `arguments` bound to a block output: the raw editor stays.
			if (inp.name === "app_id") return false
			if (inp.name === "credential_id") return !known
			if (inp.name === "arguments") return !known || argumentsBound(node.data.bindings.arguments)
		} else if (own(PARAM_INPUT, type) === inp.name) {
			return false
		}
		if (hideIdentifier && inp.name === identifier) return false
		// SB-6: a "Recent runs" block's workflow is the picker's (a choice, never a binding: one bound anyway keeps the
		// raw editor so it can be cleared)
		if (runsBlock.value && inp.name === "workflow_id") {
			const b = node.data.bindings.workflow_id
			return !(b === undefined || b === null || typeof b === "string")
		}
		// SB-5: a read listing its category doesn't use a typed key: hidden (kept as typed). A key bound to a value stays
		// shown: the server still refuses fetched data there whatever the mode (taint.py DATASTORE_ID_INPUTS)
		if (type === "shuffle_datastore_read" && inp.name === "key" && datastoreListMode.value) return datastoreListKeyBound.value
		return true
	})
})

// --- parameters (one JSON literal, shown per parameter) ----------------------
const paramRows = computed<PlaybookParamRow[]>(() => {
	const node = selectedNode.value
	if (!node) return []
	if (shuffleAction.value) return argumentsBound(node.data.bindings.arguments) ? [] : (actionEntry.value?.meta.shuffle?.fields ?? [])
	if (node.data.def.type === "copilot_action") return selectedActionParams(node)
	if (node.data.def.type === "velociraptor_collect") return selectedArtifactParams(node)
	return []
})
// --- SH2: a Shuffle action's arguments (one typed JSON literal, the binding is the source of truth) -------
const shuffleFields = computed(() => (shuffleAction.value ? (actionEntry.value?.meta.shuffle?.fields ?? []) : []))
const shuffleValues = computed(() => (shuffleAction.value ? decodeArguments(selectedNode.value?.data.bindings.arguments) : {}))
const argIssues = computed(() => {
	const map = new Map<string, string>()
	// an argument bound on its own is set by its binding (BindingField says what is wrong with it)
	const fields = shuffleFields.value.filter(f => !argBound(f.name))
	for (const i of argumentIssues(shuffleValues.value, fields)) map.set(i.name, i.text)
	return map
})
/** Values held for properties the known action doesn't list (none while the action is unknown or bound whole). */
const extraArgs = computed<{ name: string; bound: boolean; value: string }[]>(() => {
	const node = selectedNode.value
	if (!node || !shuffleAction.value || !actionEntry.value || argumentsBound(node.data.bindings.arguments)) return []
	const list = unknownArguments(shuffleValues.value, node.data.bindings, shuffleFields.value)
	// SH10: an "any tool" block's value has its own field
	const shown = categoryRef.value ? list.filter(x => !(x.bound && `${ARG_PREFIX}${x.name}` === VALUE_ARG_INPUT)) : list
	return shown.map(x => {
		const raw = x.bound ? node.data.bindings[`${ARG_PREFIX}${x.name}`] : shuffleValues.value[x.name]
		return { ...x, value: typeof raw === "string" ? raw : "" }
	})
})
function removeExtraArgument(x: { name: string; bound: boolean }) {
	const node = selectedNode.value
	if (!node) return
	if (x.bound) {
		Reflect.deleteProperty(node.data.bindings, `${ARG_PREFIX}${x.name}`)
		return
	}
	const { [x.name]: _dropped, ...rest } = decodeArguments(node.data.bindings.arguments)
	node.data.params = rest
	node.data.bindings.arguments = encodeArguments(rest, shuffleFields.value)
}
const paramWord = computed(() => (shuffleAction.value ? "arguments" : "parameters"))
/** SH10: an argument an "any tool" block sets by its name: the backend sends it to the chosen tool's action. */
const ANY_TOOL_ARG_HELP = "Sent to the chosen tool's action by this input name"
/**
 * CF-8: whether a Shuffle argument (`arg.<name>`, `arg._value`) may be an optional block-output binding: as the server
 * judges it (validate.py `optional_binding_allowed`), on any block but a change action. The server sends this flag
 * with its own input defs; these two are built here, so they carry it too.
 */
function argOptionalAllowed(): boolean {
	return selectedNode.value?.data.def.risk !== "change"
}
/** SH10: the input BindingField edits for an "any tool" block's value (`arg._value`), always offered. */
const valueInputDef = computed<PlaybookNodeInputDef | null>(() => {
	if (!categoryRef.value) return null
	return {
		name: VALUE_ARG_INPUT,
		label: "Value",
		kind: "literal",
		required: false,
		optional_allowed: argOptionalAllowed(),
		help:
			"The host, IP, user or text the action works on. CoPilot gives it to the one input of this customer's tool that takes it; " +
			"Validate names which, or asks you to set that input by its name."
	}
})
/** Whether an argument is bound on its own (`arg.<name>`): its binding overrides the JSON literal's value. */
function argBound(name: string): boolean {
	const input = argInputName(name)
	const bindings = selectedNode.value?.data.bindings
	// `in` (not Object.hasOwn): Vue's proxy tracks it, so dropping the binding re-renders the field. An `arg.` key is
	// never a prototype property.
	return !!input && !!bindings && input in bindings
}
/** The input BindingField edits for one argument bound on its own: a bindable value, named as the backend accepts. */
function argInputDef(p: PlaybookParamRow): PlaybookNodeInputDef {
	return {
		name: argInputName(p.name) ?? p.name,
		label: p.label || p.name,
		kind: "literal",
		required: !!p.required,
		optional_allowed: argOptionalAllowed(),
		help: p.description || null,
		placeholder: p.default !== null && p.default !== undefined ? `default: ${String(p.default)}` : null
	}
}
/** Binds one argument on its own, starting from the value typed so far (taken out of the JSON literal). */
function bindArgument(name: string) {
	const node = selectedNode.value
	const input = argInputName(name)
	if (!node || !input) return
	const values = decodeArguments(node.data.bindings.arguments)
	const current = values[name] ?? ""
	const { [name]: _taken, ...rest } = values
	node.data.params = rest
	node.data.bindings.arguments = encodeArguments(rest, shuffleFields.value)
	node.data.bindings[input] = current
}
/** Back to the field: the binding is dropped; a typed value it held goes back into the JSON literal. */
function unbindArgument(name: string) {
	const node = selectedNode.value
	const input = argInputName(name)
	if (!node || !input) return
	const was = node.data.bindings[input]
	Reflect.deleteProperty(node.data.bindings, input)
	if (typeof was === "string" && was.trim()) setShuffleArgument(name, was)
}
function argIssue(name: string): string {
	return argIssues.value.get(name) ?? ""
}
function paramText(name: string): string {
	const node = selectedNode.value
	if (!node) return ""
	if (shuffleAction.value) return shuffleValues.value[name] ?? ""
	return paramValue(node, name)
}
function isNumberParam(name: string): boolean {
	return shuffleFields.value.some(f => f.name === name && f.kind === "number")
}
function numberValue(name: string): number | null {
	const v = paramText(name).trim()
	const n = Number(v)
	return v && Number.isFinite(n) ? n : null
}
function paramPlaceholder(p: PlaybookParamRow): string {
	if (p.default !== null && p.default !== undefined) return `default: ${visibleText(String(p.default))}`
	if (shuffleFields.value.some(f => f.name === p.name && f.kind === "json")) return "JSON"
	return p.type || ""
}
function setShuffleArgument(name: string, value: string) {
	const node = selectedNode.value
	if (!node) return
	const next = { ...decodeArguments(node.data.bindings.arguments), [name]: value }
	node.data.params = next
	node.data.bindings.arguments = encodeArguments(next, shuffleFields.value)
}
const argumentsFallbackText = computed(() => {
	if (actionEntry.value) {
		return "Bound as a whole: the block sends this value as its arguments (a JSON object). Type a value here to edit the fields again."
	}
	if (categoryRef.value) {
		return "This customer's chosen tool isn't known here, so its fields can't be listed: this is sent as written (a JSON object)."
	}
	if (appActionsUnread.value) return "CoPilot didn't load this app's actions, so its fields can't be listed: this is sent as written (a JSON object)."
	return "The action isn't in the customer's Shuffle catalogue, so its fields can't be listed: this is sent as written (a JSON object)."
})

// --- SH2: the saved credential ----------------------------------------------------------------------------
const shuffleCredentials = computed(() => {
	const node = selectedNode.value
	const sh = actionEntry.value?.meta.shuffle
	if (!node || !shuffleAction.value || !sh || !node.data.def.inputs.some(i => i.name === "credential_id")) return null
	// SH10: an "any tool" block leaves its credential empty (the launch uses the resolved app's only saved one): the
	// picker is offered only when there are several to choose from, or one is already picked
	const anyTool = !!categoryRef.value
	// SB-1: a shared org (opt-in mode) never has its only credential picked for it: the picker is always offered
	const select = !anyTool || sh.credentials.length >= 2 || !!literalOf("credential_id").trim() || !!sharedView.value?.usable
	return {
		appName: sh.appName,
		select,
		tiesNote: anyTool && select ? `Picking one ties this block to ${sh.appName}` : "",
		required: sh.credentialRequired,
		options: sh.credentials.map(c => ({ label: visibleText(c.label || c.id), value: c.id })),
		placeholder: sh.credentials.length ? "Pick a saved credential" : "None saved in this customer's Shuffle org",
		setup: credentialSetup(sh),
		setupUrl: sh.credentialSetupUrl ?? null
	}
})
const shuffleCredentialValue = computed(() => literalOf("credential_id"))
/** SH6: a `name:<App>` block may leave its credential empty: the backend picks the app's only saved one at launch. */
// Said only when it holds: with none or several saved, the credential issue speaks instead (they would disagree).
const credentialAutopickText = computed(() => {
	const sh = actionEntry.value?.meta.shuffle
	const creds = sh?.credentials ?? []
	const app = categoryRef.value ? (sh?.appName ?? null) : appRef.value
	if (!app || !shuffleCredentials.value || literalOf("credential_id").trim() || creds.length !== 1) return ""
	// SB-1: a shared org (opt-in mode): the server refuses an empty credential (sharedCredentialText says so)
	if (sharedView.value?.usable) return ""
	const only = creds[0]
	return `Left empty, the launch uses ${only.label || only.id}, ${app}'s only saved credential.`
})
/** SB-1 (PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG): an app that needs a credential must have one picked in a shared org. */
const sharedCredentialText = computed(() => {
	const sh = actionEntry.value?.meta.shuffle
	if (!sharedView.value?.usable || !sh?.credentialRequired || !shuffleCredentials.value) return ""
	if (!sh.credentials.length || literalOf("credential_id").trim()) return ""
	return SHARED_ORG_CREDENTIAL
})
const NOT_IN_CATALOGUE_CREDENTIALS = "The action isn't in the customer's Shuffle catalogue, so its saved credentials can't be listed."
/** The raw credential editor's help (the action isn't matched in the catalogue, so its credentials can't be listed). */
const rawCredentialHelp = computed(() => {
	// SB-1: a shared org (opt-in mode): no credential is chosen for the block, so none is promised
	if (sharedView.value?.usable) return SHARED_ORG_CREDENTIAL
	if (categoryRef.value) {
		return "Saved credentials are listed once this customer's chosen tool is known here; left empty, the launch uses its only saved credential."
	}
	if (appActionsUnread.value) return "CoPilot didn't load this app's actions, so its saved credentials can't be listed."
	const ref = appRef.value
	if (!ref) return NOT_IN_CATALOGUE_CREDENTIALS
	const named = namedApps.value
	if (!named?.loaded) {
		return `Saved credentials are listed once ${ref} is matched in this customer's Shuffle; left empty, the launch uses its only saved credential.`
	}
	if (!named.appIds.length) return `Saved credentials can't be picked until this customer's Shuffle has the ${ref} app.`
	return NOT_IN_CATALOGUE_CREDENTIALS
})
const shuffleCredentialIssue = computed(() => {
	const sh = actionEntry.value?.meta.shuffle
	if (!shuffleCredentials.value || !sh) return ""
	return credentialIssue(sh.credentialRequired, sh.credentials, selectedNode.value?.data.bindings.credential_id, sh.appName)
})
/** RB-33: what describes the saved-credential select: the ties note, the issue, the auto-pick and the shared lines shown. */
const credentialDescribedBy = computed(() =>
	idList(
		!!shuffleCredentials.value?.tiesNote && cfgId("cred-ties"),
		!!shuffleCredentialIssue.value && cfgId("cred-issue"),
		!!credentialAutopickText.value && cfgId("cred-autopick"),
		!!sharedCredentialText.value && cfgId("cred-shared")
	)
)
/** RB-33: what describes the runner select: its warning and why runners couldn't be listed. */
const runnerDescribedBy = computed(() => idList(!!runnerIssue.value && cfgId("runner-issue"), !!runners.value.error && cfgId("runner-error")))
/** SB-8D: the re-check is offered while the picker says a credential is missing or wrong. */
const credentialRecheckNeeded = computed(() => !!shuffleCredentials.value && (shuffleCredentials.value.setup.needed || !!shuffleCredentialIssue.value))
function onPickCredential(v: string | null) {
	const node = selectedNode.value
	if (node) node.data.bindings.credential_id = v ?? ""
}
const executionArgumentNotJson = computed(() => {
	const v = literalOf("execution_argument")
	return !!v.trim() && !isJsonObjectText(v)
})
// PB-12: a Collect or CoPilot Action block's typed parameters that are not a JSON object (validate.py's
// collect_/action_parameters_not_object): the run refuses them, after an approval for a CoPilot Action
const parametersNotObject = computed(() => {
	const type = selectedNode.value?.data.def.type
	if (type !== "velociraptor_collect" && type !== "copilot_action") return false
	const v = literalOf("parameters")
	return !!v.trim() && !isJsonObjectText(v)
})
const showOptional = ref(false)
// Collapsing "optional" rows needs a `required` flag to anchor on. CoPilot Action params carry one;
// Velociraptor artifact params (CatalogParam) do not, so every row would read as optional and all of them
// would be hidden behind the button. Only collapse when at least one row is actually marked required.
const canCollapseParams = computed(() => {
	const rows = paramRows.value
	return rows.length > 8 && rows.some(p => p.required)
})
const hiddenOptionalCount = computed(() => {
	if (!canCollapseParams.value) return 0
	return paramRows.value.filter(p => !p.required && !argBound(p.name)).length
})
// An argument bound on its own stays shown when the optional rows are folded away: its binding (and BindingField's
// warning, such as fetched data reaching a destination input) must be seen while building, not behind a button.
const shownParams = computed<PlaybookParamRow[]>(() => {
	const rows = paramRows.value
	if (!canCollapseParams.value || showOptional.value) return rows
	return rows.filter(p => p.required || argBound(p.name))
})
function isBoolParam(p: Pick<PlaybookParamRow, "type">): boolean {
	return p.type === "bool" || p.type === "boolean"
}
// The template's v-if narrowing of selectedNode does not reach an event callback, so these two read the
// selected block when they fire (as writeParam and onNameInput do).
function onPickSubplaybook(id: string | null) {
	const node = selectedNode.value
	if (node) onSelectSubplaybook(node, id)
}
function onNotesInput(value: string) {
	const node = selectedNode.value
	if (node) setBlockNotes(node, value)
}
function writeParam(name: string, value: string) {
	const node = selectedNode.value
	if (!node) return
	if (shuffleAction.value) setShuffleArgument(name, value)
	else if (node.data.def.type === "copilot_action") setActionParam(node, name, value)
	else setParam(node, name, value)
}

// --- the change-block taint warning + the Advanced data-safety chains ---------
// CF-7: the block-result paths that stay trusted (block_status), [] until the node types are read (fail closed).
const blockTrusted = computed(() => cat?.blockTrustedPaths?.value ?? [])
// SB-5: a datastore block's key or category bound to fetched data (whatever its risk)
const datastoreRefusedRows = computed<TaintRow[]>(() => {
	const node = selectedNode.value
	if (!node || !datastoreBlock.value) return []
	return refusedDatastore(node, nodeList.value, labelOf, blockTrusted.value)
})
// SB-26: "Read a Shuffle file"'s file id bound to fetched data
const fileRefusedRows = computed<TaintRow[]>(() => {
	const node = selectedNode.value
	if (!node || !fileBlock.value) return []
	return refusedFileId(node, nodeList.value, labelOf, blockTrusted.value)
})
// SB-26B: the file id bound straight to a Shuffle block that still can't give it, with why
const fileShuffleRefusedRows = computed<FileShuffleRefusalRow[]>(() => {
	const node = selectedNode.value
	if (!node || !fileBlock.value) return []
	return refusedFileShuffleSources(node, nodeList.value, labelOf, blockTrusted.value)
})
const refusedRows = computed<TaintRow[]>(() => {
	const node = selectedNode.value
	if (!node || node.data.def.risk !== "change") return []
	return refusedUntrusted(node, nodeList.value, labelOf, blockTrusted.value)
})
const safetyChains = computed<TaintRow[]>(() => {
	const node = selectedNode.value
	return node ? taintChain(node, nodeList.value, labelOf, blockTrusted.value) : []
})

// --- CF-7: a Decision on how a block ended --------------------------------------
// A Decision whose value reads a block's block_status offers its fixed values as one-click comparisons: only the ones
// that can come true where it sits (a Decision on the block's normal path never sees it fail), with a line saying why.
const statusPlan = computed(() => {
	const node = selectedNode.value
	if (!node || node.data.def.type !== "decision" || !readsBlockStatus(node.data.bindings.value)) return null
	const source = nodeRefSourceOf(node.data.bindings.value)
	if (!source) return null
	const isChange = (id: string) => nodeList.value.find(n => n.id === id)?.data.def.risk === "change"
	const plan = statusChipPlan(node.id, source, nodeList.value, edges?.value ?? [], isChange, cat?.blockStatusValues?.value ?? [])
	const note = plan.side && (cat?.blockStatusValues?.value ?? []).length ? statusSideNote(plan.side, labelOf(source) ?? source) : ""
	return { chips: plan.chips, note }
})
const statusChips = computed(() => statusPlan.value?.chips ?? [])
const statusNote = computed(() => statusPlan.value?.note ?? "")
function chipActive(value: string): boolean {
	const b = selectedNode.value?.data.bindings
	return !!b && b.operator === "equals" && b.compare === value
}
function pickStatus(value: string) {
	const node = selectedNode.value
	if (!node) return
	setLiteral(node, "operator", "equals")
	setLiteral(node, "compare", value)
}

// --- Advanced: the approval rule + connections --------------------------------
const approvalRule = computed(() => {
	const entry = actionEntry.value
	if (entry) return buildActionDoc(entry, appById(entry.appId)).risk.sentence
	return selectedNode.value?.data.def.risk === "change" ? "This block changes an endpoint and runs only after approval." : ""
})
const incomingEdges = computed(() => {
	const node = selectedNode.value
	if (!node || !edges?.value) return []
	return edges.value.filter(e => e.target === node.id)
})
function edgeLabel(id: string): string {
	return labelOf(id) ?? id
}
// --- Connections, read only: where the run goes next, and the failure path (CF-7) --------------------------
const FAILURE_NOT_CONNECTED = "not connected: drag from the red port"
function targetName(id: string): string {
	return id === END_ID ? "End" : edgeLabel(id)
}
const outgoing = computed(() => {
	const node = selectedNode.value
	return node && outgoingEdges ? outgoingEdges(node.id) : []
})
/**
 * The blocks the run goes to when this one is done: every connection but a failure edge. With none drawn, the blocks
 * that read its output run after it (the canvas's dashed lines), and a block nothing follows leads to End (its spine).
 */
const nextTargets = computed(() => {
	const node = selectedNode.value
	if (!node) return []
	const drawn = outgoing.value.filter(e => e.branch !== FAILURE_BRANCH).map(e => targetName(e.target))
	if (drawn.length) return drawn
	const readers = nodeList.value.filter(n => n.id !== node.id && dependencyIds(n).includes(node.id)).map(n => targetName(n.id))
	if (readers.length) return readers
	return spineEnds(nodeList.value, edges?.value ?? []).leaves.includes(node.id) ? ["End"] : []
})
/**
 * The failure path: its targets, or none yet on a block that can fail (then how to connect one). A Decision's failure
 * edges are a group of its Branches line, so only the unconnected state is said here for one. Null when it has none
 * and can't fail.
 */
const failureRow = computed(() => {
	const node = selectedNode.value
	if (!node) return null
	const targets = outgoing.value.filter(e => e.branch === FAILURE_BRANCH).map(e => targetName(e.target))
	const canFail = node.data.def.can_fail === true
	if (branches.value) return canFail && !targets.length ? { targets } : null
	return targets.length || canFail ? { targets } : null
})

// --- Info: the block type's documentation + the block id ----------------------
const infoEntry = computed<CatalogEntry | null>(() => {
	const node = selectedNode.value
	if (!node || !catalogModel.value) return null
	// SH2: Shuffle types are listed per action and workflow, never as plain blocks: document the chosen one
	if (shuffleBlock.value) return actionEntry.value
	return catalogModel.value.byKey.get(`node:${node.data.def.type}`) ?? null
})
/** What "About" documents: the block type, else (a block the catalogue lists by its actions or artifacts) the chosen one. */
const aboutEntry = computed<CatalogEntry | null>(() => infoEntry.value ?? actionEntry.value)
const aboutApp = computed(() => (aboutEntry.value ? appById(aboutEntry.value.appId) : null))
/**
 * What later blocks can read from this one: the documentation's output datapaths (each path and its type). A block
 * type the catalogue lists only by its options (Quarantine, Run a command) is read from one of those entries: the
 * outputs are the block type's, whatever the option.
 */
const outputRows = computed(() => {
	const type = selectedNode.value?.data.def.type
	const entry = aboutEntry.value ?? catalogModel.value?.entries.find(e => e.nodeType === type) ?? null
	return entry ? buildActionDoc(entry, appById(entry.appId)).outputs : null
})
const copied = ref(false)
async function copyId() {
	if (!selectedNode.value) return
	copied.value = await writeClipboard(selectedNode.value.id)
	if (copied.value) setTimeout(() => (copied.value = false), 1500)
}

// --- pickers (D14) for this block's run customer -----------------------------
const runCustomer = computed(() => runStatus?.value?.customer_code || customerCode?.value || "")
// RB-11: the lists keep which the server cut or couldn't read; a picker says so (pickerNotes), with a Retry
const pickerState = ref<Pickers>(emptyPickers(""))
const pickers = computed<Pickers>(() => ({ ...pickerState.value, reload: () => void loadPickers(runCustomer.value) }))
let pickerReqId = 0
async function loadPickers(code: string) {
	// every call supersedes the one in flight: an answer for the previous customer never lands after a reset
	const req = ++pickerReqId
	if (!code) {
		pickerState.value = emptyPickers("")
		return
	}
	// another customer's lists never stay listed under this one's name
	if (pickerState.value.customerCode !== code) pickerState.value = emptyPickers(code)
	// only load for a block that actually offers a pick list
	const node = selectedNode.value
	const wants = node?.data.def.inputs.some(i => i.picker)
	if (!wants) return
	pickerState.value = { ...pickerState.value, loading: true, error: "" }
	try {
		const Api = (await import("@/api")).default
		const res = await Api.playbooks.pickers(code)
		if (req !== pickerReqId) return
		pickerState.value = pickersFromResponse(res.data, code)
	} catch (err: unknown) {
		if (req !== pickerReqId) return
		// message first; Retry only where asking again could answer differently (never a 400/403/404 refusal)
		pickerState.value = pickersFailure(err, code)
	}
}
watch([() => selectedNode.value?.id, runCustomer], () => loadPickers(runCustomer.value), { immediate: true })

// --- Change action overlay --------------------------------------------------
const pickerOpen = ref(false)
const pendingPick = ref<CatalogEntry | null>(null)
const pickerApp = computed(() => {
	const node = selectedNode.value
	if (!node) return null
	// SH10: an "any tool" block picks among its category's labels
	const key = categoryRef.value?.key
	if (key) return categoryAppId(key)
	return node.data.def.app || own(APP_OF_TYPE, node.data.def.type) || null
})
// The catalogue entry kind this block may be set to. The Velociraptor app also holds command and quarantine
// (`respond`) entries, so without this guard picking "Run a command" would write a shell identifier into a
// collect block's artifact_name. copilot_action's app holds only actions.
const pickerKind = computed<CatalogEntry["meta"]["kind"] | null>(() => {
	const t = selectedNode.value?.data.def.type
	if (shuffleAction.value) return categoryRef.value ? "shuffle_category" : "shuffle"
	if (shuffleWorkflow.value) return "shuffle_workflow"
	if (t === "copilot_action") return "action"
	if (t === "velociraptor_collect") return "artifact"
	return null
})
/** SH2: why a picked Shuffle entry can't be applied here (it needs another block type), shown in the picker. */
const pickRefusal = ref("")
function openPicker() {
	pendingPick.value = null
	pickRefusal.value = ""
	pickerOpen.value = true
}
function closePicker() {
	pickerOpen.value = false
	pendingPick.value = null
	pickRefusal.value = ""
}
/**
 * A Shuffle entry places its own block type (its risk): it can't be applied to a block of another type. An "any tool"
 * label may go on a stronger block than its own (a change block can run a read action, as the backend allows): only
 * a weaker one is refused, and the block keeps its type.
 */
function typeRefusal(entry: CatalogEntry): string {
	const node = selectedNode.value
	if (!node || !shuffleBlock.value || entry.nodeType === node.data.def.type) return ""
	const risk = entry.meta.shuffle?.risk
	if (entry.meta.kind === "shuffle_category" && risk && shuffleTypeHolds(node.data.def.type, risk)) return ""
	const block = entry.meta.shuffle ? NEEDS_BLOCK[entry.meta.shuffle.risk] : `a ${entry.nodeType} block`
	return `That one needs ${block}: add it from Apps & Actions instead.`
}
/** Why an entry of another kind can't be applied here (a workflow on an action block, and the reverse). */
function kindRefusal(entry: CatalogEntry): string {
	if (entry.meta.kind === "shuffle_workflow") return "That's a Shuffle workflow: add it with the Shuffle workflow tile instead."
	if (entry.meta.kind === "shuffle") return "That's a Shuffle app action: add it from Apps & Actions instead."
	if (entry.meta.kind === "shuffle_category") return "That's an Any-tool action: add it from Apps & Actions instead."
	return "That one can't be set on this block: add it from Apps & Actions instead."
}
function hasParams(): boolean {
	const node = selectedNode.value
	if (!node) return false
	// a Shuffle action's arguments (its literal, which a reopened block holds with no params, and those bound on their
	// own) are cleared by a switch too
	if (shuffleAction.value && Object.keys(decodeArguments(node.data.bindings.arguments)).length > 0) return true
	// SH10: an "any tool" block keeps its value across a label switch, so it alone clears nothing
	const kept = categoryRef.value ? VALUE_ARG_INPUT : null
	return Object.keys(node.data.params || {}).length > 0 || Object.keys(node.data.bindings).some(k => k.startsWith(ARG_PREFIX) && k !== kept)
}
function onPick(entry: CatalogEntry) {
	// Only an entry of the block's own kind can be applied (the app list mixes artifacts with command /
	// quarantine). A mismatched row is ignored rather than silently corrupting the block.
	if (pickerKind.value && entry.meta.kind !== pickerKind.value) {
		// said, never silently ignored: the Shuffle app lists workflows and actions together
		pickRefusal.value = kindRefusal(entry)
		return
	}
	pickRefusal.value = typeRefusal(entry)
	if (pickRefusal.value) return
	if (hasParams()) pendingPick.value = entry
	else applyPick(entry)
}
function applyPick(entry: CatalogEntry) {
	const node = selectedNode.value
	if (!node) return
	if ((pickerKind.value && entry.meta.kind !== pickerKind.value) || typeRefusal(entry)) {
		closePicker()
		return
	}
	if (shuffleBlock.value) {
		// the preset's app, credential and arguments (only the inputs this block declares), then the identifier,
		// set last so the auto name follows it
		const preset = applyPreset(entry)
		// the previous action's arguments bound on their own (`arg.<name>`) aren't this one's; an "any tool" block's value
		// is (it goes to whichever input of the chosen tool takes it), and the launch-only `category_ref` is never kept
		const kept = categoryRef.value && entry.meta.kind === "shuffle_category" ? VALUE_ARG_INPUT : null
		for (const key of Object.keys(node.data.bindings)) {
			if ((key.startsWith(ARG_PREFIX) && key !== kept) || key === "category_ref") Reflect.deleteProperty(node.data.bindings, key)
		}
		// (a workflow keeps the execution argument already written: switching workflows never clears it)
		for (const name of ["app_id", "credential_id", "arguments"]) {
			if (Object.hasOwn(preset.bindings, name) && node.data.def.inputs.some(i => i.name === name)) {
				node.data.bindings[name] = preset.bindings[name]
			}
		}
		node.data.params = preset.params
		const input = own(IDENTIFIER_INPUT, node.data.def.type)?.input
		if (input) setLiteral(node, input, entry.identifier)
	} else if (node.data.def.type === "copilot_action") {
		onSelectAction(node, entry.identifier)
	} else if (node.data.def.type === "velociraptor_collect") {
		onSelectArtifact(node, entry.identifier)
	}
	closePicker()
}

// --- Info name field (D09): a local draft, committed only when valid + free ---
const nameDraft = ref(selectedNode.value?.data.name || "")
const nameError = ref("")
function seedName() {
	nameDraft.value = selectedNode.value?.data.name || ""
	nameError.value = ""
}
function onNameInput(value: string) {
	const node = selectedNode.value
	if (!node) return
	nameDraft.value = value
	nameError.value = blockNameError(node, value)
	if (!nameError.value) setBlockName(node, value)
}
function onUseAutoName() {
	if (selectedNode.value) useAutoName(selectedNode.value)
	seedName()
}
/** Back to the block's settings from their top: the "more" menu closed, the body scrolled up. */
function toTop() {
	moreOpen.value = false
	if (bodyRef.value) bodyRef.value.scrollTop = 0
}
watch(() => selectedNode.value?.id, () => {
	seedName()
	toTop()
	disc.about = false
	summaryOpen.value = false
	disc.advanced = advancedIssue.value
	showOptional.value = false
	foreachPickerOpen.value = false
	closePicker()
})
// DE-5: a double-click on the block (or its card's Configure) shows its settings from their top, even when this block
// was already open with the "more" menu up or scrolled down. (A stub context without it, in a unit test, reads as no
// request.)
watch(
	() => ctx.configureRequest?.value ?? 0,
	() => toTop()
)
watch(
	() => selectedNode.value?.data.name,
	name => {
		if (!nameError.value && (name || "") !== nameDraft.value) seedName()
	}
)
</script>

<style scoped lang="scss">
/* The block's settings fill the pane: the header and the footer stay, the body between them scrolls. */
.rb-config {
	position: relative;
	display: flex;
	flex-direction: column;
	flex: 1 1 auto;
	height: 100%;
	min-height: 0;
	min-width: 0;
	color: var(--rb-fg);
	font-size: 13px;
	line-height: 1.35;
	/* the Console's filled field (28px, 13px, no border until hovered or focused) on naive's inputs and selects */
	:deep(.n-input),
	:deep(.n-base-selection) {
		--n-font-size: 13px !important;
		--n-border-radius: var(--rb-r) !important;
		--n-color: var(--rb-fill) !important;
		--n-color-focus: var(--rb-fill) !important;
		--n-color-active: var(--rb-fill) !important;
		--n-border: 1px solid transparent !important;
		--n-border-hover: 1px solid var(--rb-line) !important;
		--n-border-focus: 1px solid var(--primary-color) !important;
		--n-border-active: 1px solid var(--primary-color) !important;
		--n-box-shadow-focus: none !important;
		--n-box-shadow-active: none !important;
		--n-placeholder-color: var(--rb-fg-3) !important;
	}
}
/* DE-1: the header is outside the scroller, so it is always in reach. It wraps rather than crushing the name: the
   risk word and the menu drop to a second line, kept at its end (justify-content), before the name gets narrow. */
.rb-cfg-head {
	flex-wrap: wrap;
	justify-content: flex-end;
}
.rb-cfg-id {
	flex: 1 1 10em;
	min-width: 0;
}
.rb-cfg-name {
	min-width: 0;
	.rb-cfg-name-text { min-width: 0; overflow-wrap: anywhere; }
}
.rb-cfg-breadcrumb {
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-cfg-actions {
	display: flex;
	flex-wrap: wrap;
	justify-content: flex-end;
	align-items: center;
	gap: 6px;
	flex: 0 1 auto;
	min-width: 0;
}
.rb-cfg-risk { overflow-wrap: anywhere; }
.rb-cfg-body {
	flex: 1 1 0;
	min-width: 0;
	overflow-y: auto;
	overflow-wrap: anywhere;
	scrollbar-width: thin;
	scrollbar-color: var(--rb-line) transparent;
	p { margin: 0; }
}
/* the "more" menu: the block's name, note and id, on a raised surface under its button */
.rb-cfg-more {
	display: flex;
	flex-direction: column;
	gap: 12px;
	width: min(296px, calc(100vw - 32px));
	padding: 12px;
	border: 1px solid var(--rb-line);
	border-radius: var(--rb-r);
	background: var(--rb-raise);
	box-shadow: var(--rb-ov-shadow);
	color: var(--rb-fg);
	font-size: 13px;
	line-height: 1.35;
	/* the Console's filled field (28px, 13px, no border until hovered or focused) on naive's inputs and selects */
	:deep(.n-input),
	:deep(.n-base-selection) {
		--n-font-size: 13px !important;
		--n-border-radius: var(--rb-r) !important;
		--n-color: var(--rb-fill) !important;
		--n-color-focus: var(--rb-fill) !important;
		--n-color-active: var(--rb-fill) !important;
		--n-border: 1px solid transparent !important;
		--n-border-hover: 1px solid var(--rb-line) !important;
		--n-border-focus: 1px solid var(--primary-color) !important;
		--n-border-active: 1px solid var(--primary-color) !important;
		--n-box-shadow-focus: none !important;
		--n-box-shadow-active: none !important;
		--n-placeholder-color: var(--rb-fg-3) !important;
	}
}
.rb-cfg-more-foot {
	display: flex;
	justify-content: flex-end;
	padding-top: 10px;
	border-top: 1px solid var(--rb-hair);
}
.rb-cfg-copy {
	display: flex;
	align-items: center;
	gap: 6px;
	min-width: 0;
	code { min-width: 0; font-family: var(--rb-mono); font-size: 12px; color: var(--rb-fg); }
}
/* the block's last run: its status, a re-run attempt, what it did */
.rb-cfg-run {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 6px;
	min-width: 0;
}
.rb-config .rb-cfg-status {
	font-weight: 600;
	&.tone-success { color: var(--rb-ink-success); }
	&.tone-error { color: var(--rb-ink-error); }
	&.tone-warning { color: var(--rb-ink-warning); }
	&.tone-info { color: var(--rb-ink-info); }
}
.rb-cfg-attempt { overflow-wrap: anywhere; }
.rb-cfg-lastrun {
	flex: 1 1 12em;
	min-width: 0;
	font-size: 12px;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
/* DE-7: the block read as a sentence */
.rb-cfg-sentence {
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-cfg-desc {
	line-height: 1.45;
	overflow-wrap: anywhere;
	white-space: normal;
	> span { white-space: pre-line; }
}
.rb-cfg-desc-more { margin-left: 4px; }
/* a field's label row: the label, then a command at its end */
.rb-fld-head {
	display: flex;
	flex-wrap: wrap;
	align-items: baseline;
	justify-content: space-between;
	gap: 4px 10px;
	min-width: 0;
}
/* one input: its field, then the notes and pickers that belong to it */
.rb-cfg-input {
	display: flex;
	flex-direction: column;
	gap: 6px;
	min-width: 0;
}
/* the chosen action: its tile, name and identifier on the filled surface */
/* (the root class in front where a rule adjusts a console.scss primitive: it outranks `.rb-scope .rbc-*`) */
.rb-config .rb-action-head {
	align-items: flex-start;
	gap: 8px;
	padding: 6px 10px;
}
.rb-action-tile { margin-top: 1px; }
.rb-action-id { flex: 1; min-width: 0; }
.rb-action-name { min-width: 0; overflow-wrap: anywhere; font-weight: 600; }
.rb-action-ident { min-width: 0; padding: 0; background: none; font-family: var(--rb-mono); font-size: 11px; color: var(--rb-fg-2); }
.rb-action-risk,
.rb-action-facts {
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-action-facts { color: var(--rb-fg); }
.rb-cfg-choose { align-self: flex-start; }
.rb-shuffle-note {
	display: flex;
	flex-direction: column;
	gap: 2px;
	min-width: 0;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	.rb-shuffle-warn { color: var(--rb-ink-warning); }
}
.rb-param-err { font-size: 11px; color: var(--rb-ink-error); overflow-wrap: anywhere; }
/* SH6: the workflow prompt's rows: each workflow whole, its risk in an icon and a word, its steps on their own line */
.rb-wf-list {
	display: flex;
	flex-direction: column;
	gap: 6px;
	margin: 0;
	padding: 0;
	list-style: none;
	max-height: 360px; /* rb-cap: scrolls inside, every workflow reachable */
	overflow-y: auto;
}
.rb-wf-row {
	display: flex;
	flex-wrap: wrap;
	align-items: center;
	gap: 4px 8px;
	width: 100%;
	min-width: 0;
	padding: 7px 10px;
	border: 1px solid var(--rb-hair);
	border-radius: var(--rb-r);
	background: var(--rb-raise);
	color: var(--rb-fg);
	font: inherit;
	text-align: left;
	cursor: pointer;
	overflow-wrap: anywhere;
	&:hover:not(:disabled) { border-color: var(--primary-color); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
	&:disabled { cursor: not-allowed; background: var(--rb-fill); color: var(--rb-fg-2); }
}
.rb-wf-name { min-width: 0; overflow-wrap: anywhere; font-size: 13px; font-weight: 600; }
.rb-wf-risk {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-fg-2);
	&.tone-success { color: var(--rb-ink-success); }
	&.tone-primary { color: var(--rb-ink-primary); }
	&.tone-error { color: var(--rb-ink-error); }
}
.rb-wf-summary,
.rb-wf-refusal {
	flex-basis: 100%;
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-fg-2);
}
.rb-wf-refusal { color: var(--rb-ink-warning); }
/* SB-15: why the workflow needs approval, under its steps: each line whole, on its own line */
.rb-wf-reasons {
	display: flex;
	flex-direction: column;
	gap: 2px;
	flex-basis: 100%;
	min-width: 0;
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
.rb-wf-reasons-head {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	font-weight: 600;
	color: var(--rb-ink-warning);
}
.rb-wf-reason { min-width: 0; overflow-wrap: anywhere; }
/* SBD-4: where the workflow sends CoPilot's argument, on its own line under the reasons */
.rb-wf-dest { flex-basis: 100%; }
/* SB-6: the workflow a "Recent runs" block lists now, and a workflow whose risk is a guess */
.rb-wf-row.on { border-color: var(--primary-color); }
.rb-wf-chosen {
	display: inline-flex;
	align-items: center;
	gap: 3px;
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-ink-primary);
}
.rb-wf-chosen-line { overflow-wrap: anywhere; }
.rb-wf-risk.tone-warning { color: var(--rb-ink-warning); }
.rb-runner-list {
	display: flex;
	flex-direction: column;
	gap: 2px;
	margin: 0;
	padding: 0;
	list-style: none;
	.rb-runner {
		display: flex;
		align-items: flex-start;
		gap: 4px;
		min-width: 0;
		overflow-wrap: anywhere;
		font-size: 11px;
		color: var(--rb-fg-2);
		&.st-on { color: var(--rb-ink-success); }
		&.st-off { color: var(--rb-ink-warning); }
	}
}
.rb-picker-refusal {
	padding: 8px 12px;
	border-bottom: 1px solid var(--rb-hair);
	font-size: 12px;
	line-height: 1.45;
	color: var(--rb-ink-warning);
	overflow-wrap: anywhere;
}
.rb-config-label {
	margin-bottom: 2px;
}
/* a text command with its icon ("Change action", "Stop looping") */
.rb-link-btn {
	display: inline-flex;
	align-items: center;
	gap: 4px;
	align-self: flex-start;
}
.rb-danger { color: var(--rb-ink-error); }
.rb-field {
	min-width: 0;
	label,
	.rb-wf-label {
		min-width: 0; overflow-wrap: anywhere;
	}
	.rb-field-help {
		display: flex; align-items: flex-start; flex-wrap: wrap; gap: 3px; min-width: 0; overflow-wrap: anywhere;
		font-size: 11px; line-height: 1.45; color: var(--rb-fg-2);
		code { min-width: 0; font-family: var(--rb-mono); color: var(--rb-fg); }
	}
	.rb-field-err { font-size: 11px; line-height: 1.45; color: var(--rb-ink-error); overflow-wrap: anywhere; }
	&.rb-field-sm {
		display: flex; flex-direction: column; gap: 4px;
		label { font-size: 12px; color: var(--rb-fg-2); }
	}
}
/* the same help and error lines where they sit outside a field (the action's card) */
.rb-field-help {
	min-width: 0; overflow-wrap: anywhere; font-size: 11px; line-height: 1.45; color: var(--rb-fg-2);
	code { min-width: 0; font-family: var(--rb-mono); color: var(--rb-fg); }
}
.rb-field-err { font-size: 11px; line-height: 1.45; color: var(--rb-ink-error); overflow-wrap: anywhere; }
.rb-cfg-mnr { font-size: 12px; }
.rb-cfg-mnr-text {
	display: flex;
	flex-direction: column;
	gap: 2px;
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-cfg-mnr-note {
	color: var(--rb-fg-2);
}
/* "required" / "optional" and the type: small muted words beside the label (a word each, never colour alone) */
.rb-bf-req,
.rb-bf-chip {
	font-size: 11px;
	color: var(--rb-fg-3);
	overflow-wrap: anywhere;
}
.rb-bf-req { text-transform: lowercase; }
.rb-bf-chip::before { content: "· "; }
.rb-params {
	display: flex;
	flex-direction: column;
	gap: 12px;
	min-width: 0;
	padding-top: 12px;
	border-top: 1px solid var(--rb-hair);
	.rb-params-label { font: 600 13px/1.3 var(--rb-disp); color: var(--rb-fg); }
}
.rb-param { min-width: 0; }
.rb-param-label {
	display: flex; flex-wrap: wrap; align-items: baseline; gap: 2px 6px; min-width: 0;
	.rb-param-name { min-width: 0; overflow-wrap: anywhere; }
}
.rb-param-desc { font-size: 11px; line-height: 1.45; color: var(--rb-fg-2); overflow-wrap: anywhere; }
.rb-param-default { font-size: 11px; line-height: 1.45; font-family: var(--rb-mono); color: var(--rb-fg-3); overflow-wrap: anywhere; }
.rb-ds-clear { align-self: flex-start; }
.rb-file-id-err {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-ink-error);
}
.rb-ds-list-note {
	min-width: 0;
	overflow-wrap: anywhere;
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
}
.rb-taint-warn {
	font-size: 12px; line-height: 1.45; color: var(--rb-fg-2); min-width: 0; overflow-wrap: anywhere;
	strong { color: var(--rb-fg); }
	ul { margin: 4px 0 0; padding-left: 16px; }
	code {
		font-family: var(--rb-mono); font-size: 11px; padding: 0 3px; border-radius: 3px;
		background: color-mix(in srgb, var(--warning-color) 16%, transparent);
	}
}
/* Connections: where each path leads */
.rb-config .rb-cfg-conns .rbc-kv { align-items: center; font-size: 13px; }
.rb-conn-v {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	min-width: 0;
	text-align: right;
	overflow-wrap: anywhere;
}
/* DE-7: a Decision's branches, one row each (the label and the separators read aloud and copy, they take no room) */
.rb-cfg-branches {
	display: flex;
	flex-direction: column;
	min-width: 0;
	font-size: 13px;
	color: var(--rb-fg);
	overflow-wrap: anywhere;
}
.rb-cfg-branches-label,
.rb-br-between {
	position: absolute;
	width: 1px;
	height: 1px;
	margin: -1px;
	overflow: hidden; /* rb-clip: read aloud and copied with the line, never shown: each branch has its own row */
	clip-path: inset(50%);
	white-space: pre-wrap;
}
.rb-config .rb-br-group { min-width: 0; }
.rb-br-target :deep(.rb-brk) { font-family: inherit; }
.rb-br-k {
	display: inline-flex;
	align-items: center;
	gap: 6px;
	flex: none;
	color: var(--rb-fg-2);
}
.rb-br-v {
	min-width: 0;
	text-align: right;
}
.rb-br-dot {
	display: inline-block;
	width: 8px;
	height: 8px;
	flex: none;
	border-radius: 999px;
}
.rb-br-dot--true {
	background: var(--rb-branch-true);
}
.rb-br-dot--false {
	background: var(--rb-branch-false);
}
.rb-br-dot--failure {
	background: var(--rb-branch-failure);
	border-radius: 2px;
}
.rb-br-dot--always {
	background: var(--rb-fg-3);
}
.rb-br-arrow,
.rb-br-sep {
	white-space: pre-wrap;
	color: var(--rb-fg-3);
}
.rb-br-empty {
	color: var(--rb-ink-warning);
}
.rb-br-hint {
	margin: 2px 0 0;
}
/* Output, for later blocks: each datapath and its type; an item field sits under its list */
.rb-config .rb-cfg-output {
	align-items: baseline;
	&.child .rb-cfg-output-path { padding-left: 12px; }
}
.rb-cfg-output-path { min-width: 0; overflow-wrap: anywhere; }
.rb-cfg-output-type { flex: none; text-align: right; text-transform: lowercase; }
/* the disclosures at the end: closed until opened */
.rb-cfg-disc {
	min-width: 0;
	border-top: 1px solid var(--rb-hair);
	padding-top: 10px;
}
.rb-cfg-disc-head {
	display: flex;
	align-items: center;
	gap: 6px;
	width: 100%;
	min-height: 24px;
	padding: 0;
	border: 0;
	background: none;
	color: var(--rb-fg-2);
	font: 600 12px/1.3 var(--font-family);
	text-align: left;
	cursor: pointer;
	&:hover { color: var(--rb-fg); }
	&:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; border-radius: 2px; }
}
.rb-cfg-disc-note { margin-left: auto; }
.rb-cfg-disc-body {
	display: flex;
	flex-direction: column;
	gap: 12px;
	min-width: 0;
	padding-top: 10px;
}
/* the block's documentation inside About: its Star and "Add to playbook" belong to the catalogue (here the block
   is already on the canvas and nothing listens to them), and its footer flows with the text rather than sticking */
.rb-cfg-about {
	:deep(.rb-doc) { min-height: 0; background: none; }
	:deep(.rb-doc-star),
	:deep(.rb-doc-btn.primary) { display: none; }
	:deep(.rb-doc-bar) { position: static; }
	/* in line with the settings around it, not inset a second time */
	:deep(.rb-doc-head) { padding: 0 0 12px; }
	:deep(.rb-doc-body) { padding: 12px 0; }
	:deep(.rb-doc-bar) { padding-inline: 0; }
}
.rb-adv-block {
	display: flex;
	flex-direction: column;
	gap: 4px;
	min-width: 0;
	/* SB-9: a looping datastore block that reads no item (the server's refusal, in its warning ink) */
	> .rb-ds-adv-warn {
		display: flex;
		align-items: flex-start;
		gap: 4px;
		margin: 2px 0 0;
		min-width: 0;
		font-size: 11px;
		line-height: 1.45;
		color: var(--rb-ink-warning);
		overflow-wrap: anywhere;
		> :first-child { flex-shrink: 0; margin-top: 2px; }
	}
}
.rb-chain-list {
	margin: 0;
	padding-left: 16px;
	font-size: 12px;
	line-height: 1.6;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
	code { padding: 0; background: none; font-family: var(--rb-mono); font-size: inherit; color: var(--rb-fg); }
}
/* CF-7: why some quick-picks are left out where the Decision sits (whole text, wraps) */
.rb-status-note {
	font-size: 11px;
	line-height: 1.45;
	color: var(--rb-fg-2);
	overflow-wrap: anywhere;
}
/* CF-7: the Decision's "how the block ended" quick-picks; a picked one says so with a check mark, not colour alone */
.rb-status-chips {
	display: flex;
	flex-wrap: wrap;
	gap: 6px;
}
.rb-conn-row {
	display: flex;
	align-items: center;
	gap: 4px;
	min-width: 0;
	> :first-child { flex: 1; min-width: 0; }
}
.rb-picker-overlay {
	position: absolute;
	inset: 0;
	z-index: 5;
	display: flex;
	flex-direction: column;
	background: var(--rb-pane);
}
.rb-picker-confirm {
	display: flex;
	flex-direction: column;
	gap: 10px;
	padding: 12px;
	font-size: 13px;
	line-height: 1.45;
	color: var(--rb-fg);
	overflow-wrap: anywhere;
	.rb-picker-confirm-actions { display: flex; gap: 8px; }
}
</style>
