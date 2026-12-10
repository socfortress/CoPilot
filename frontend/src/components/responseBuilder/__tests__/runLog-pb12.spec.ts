/**
 * PB-12: the Debugger's "Inputs received" reads what the run recorded (the run row's `resolved_inputs`), never the
 * canvas's bindings edited since; only an older run that recorded nothing falls back to resolving the bindings.
 */
import { describe, expect, it } from "vitest"
import { entryInputs } from "../runLog"

const RUN = { entities: { host: "edited-host" }, resultsById: {} }

describe("entryInputs (PB-12)", () => {
	it("prefers the run row's recorded value over the canvas binding edited since", () => {
		const row = {
			node_id: "cmd",
			resolved_inputs: { hostname: "web-01" },
			input_sources: { hostname: { kind: "literal", untrusted: false } }
		}
		const node = { bindings: { hostname: "db-02" }, result: { data: {} } }
		expect(entryInputs(row, node, RUN)).toEqual([{ name: "hostname", value: "web-01", kind: "literal" }])
	})

	it("reads a recorded value with no recorded source as 'recorded'", () => {
		const row = { node_id: "cmd", resolved_inputs: { hostname: "web-01" } }
		expect(entryInputs(row, { bindings: { hostname: { entity: "host" } } }, RUN)).toEqual([
			{ name: "hostname", value: "web-01", kind: "recorded" }
		])
	})

	it("shows a capped value's preview and its cut note", () => {
		const row = { resolved_inputs: { body: { truncated: true, preview: "abc", bytes: 9000 } } }
		expect(entryInputs(row, null, RUN)).toEqual([{ name: "body", value: "abc (cut · whole value is 9,000 bytes)", kind: "recorded" }])
	})

	it("keeps a change's pending inputs first", () => {
		const row = { resolved_inputs: { hostname: "web-01" }, data: { pending_inputs: { hostname: "web-09" } } }
		expect(entryInputs(row, { bindings: { hostname: "db-02" } }, RUN)).toEqual([{ name: "hostname", value: "web-09", kind: "pending" }])
	})

	it("lists an inner sub-playbook block's recorded inputs (no canvas block)", () => {
		const row = { node_id: "sp/x", resolved_inputs: { ioc: "1.2.3.4" }, input_sources: { ioc: { kind: "entity", entity_type: "ip" } } }
		expect(entryInputs(row, null, RUN)).toEqual([{ name: "ioc", value: "1.2.3.4", kind: "entity" }])
	})

	it("falls back to the bindings for a row that recorded nothing (an older run)", () => {
		const row = { node_id: "cmd", status: "ok" }
		expect(entryInputs(row, { bindings: { hostname: { entity: "host" } }, result: { data: {} } }, RUN)).toEqual([
			{ name: "hostname", value: "edited-host", kind: "entity" }
		])
		expect(entryInputs(null, null, RUN)).toEqual([])
	})
})
