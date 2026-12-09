# Response Playbook Builder (`app/playbooks`)

A Splunk‑SOAR‑style, **analyst‑driven** visual response builder. An analyst composes a graph of vetted
nodes on a canvas, the alert's already‑extracted fields (host / user / IP / hash / …) pre‑fill the
inputs, they click **Launch**, and results flow back per node. There is **no automated launching** —
the analyst's click *is* the approval, and every action runs **as that analyst**, so the permission
guards CoPilot already enforces apply unchanged.

The frontend lives in `frontend/src/views/responseBuilder/` + `frontend/src/components/responseBuilder/`.

## Layout

```
app/playbooks/
  domain/nodes.py        the NODE REGISTRY — the vetted library of things a playbook may do
  services/
    executor.py          runs a graph (topological waves, as the analyst) + the approval flow
    runs.py              persists runs + per-node status (the builder polls these)
    library.py           built-in starter templates + CRUD for saved playbooks
    alert_context.py     pre-fills the builder from an alert (entities + hosts, with provenance)
    velociraptor_catalog.py    the analyst-collectable Velociraptor artifacts
    copilot_action_catalog.py  the SOCFortress CoPilot Actions catalogue
  routes/playbooks.py    the /api/playbooks API (thin: parse -> service -> shape)
                         (SB-17: GET /shuffle/datastore/categories and /shuffle/datastore/keys, a read-only
                         browse of the customer's Shuffle datastore: services/shuffle_datastore_browse.py)
  schema/playbooks.py    request/response shapes (Pydantic)
  models/                SQLModel tables: ResponsePlaybookRun/NodeRun, ResponsePlaybook
```

Wired in `backend/copilot.py` (`import` + `api_router.include_router`); migrations
`a1316a0b1c2d` / `a1316b1c2d3e` / `a1316c2d3e4f`.

## The node contract (the security seam)

A playbook composes **registry nodes and nothing else** — there is no arbitrary‑code node, so a graph
(even one loaded from a shared repo later) can only ever run building blocks reviewed here. Each
`NodeType` declares its `type`, `label`, `category`, `inputs`, `required_scopes`, `risk`, and a
`run(ctx, inputs)` coroutine. `run` is a thin wrapper over an existing CoPilot service, called with the
signed‑in analyst in `NodeContext`; **the node re‑applies the customer/tenant/host check its route would**,
then calls the service and returns a `NodeResult`. A node never grants a privilege the analyst lacks.

`risk` drives the engine and the UI:
- **`read`** — enrichment / read‑only collect. Runs inline.
- **`write`** — writes back to CoPilot (comment, status, tag, case, assignment, add‑IOC). Runs inline as
  the analyst; no approval (an analyst may already do these from the alert page).
- **`change`** — modifies an endpoint. **Never runs inline**: the engine records it `awaiting_approval`
  and an approver (admin/responder, checked by DB role) runs it. This is the backend gate for anything
  that touches a host.

## Node catalogue (as of this writing — the registry is the source of truth; see `GET /node-types`)

- **enrichment** (read): `virustotal_ioc`, `opencti_ioc`, `socfortress_intel`, `epss_cve`,
  `event_search`, `agent_info`, `agent_vulnerabilities`, `agent_sca`, `agent_packages`, `alert_details`,
  `host_cases`
- **logic** (read): `decision` (safe fixed‑operator comparison, gates its downstream branch),
  `extract` (pull the first IP/URL/domain/hash/email/CVE out of an upstream node's output — vetted,
  bounded extractors, no analyst regex)
- **action** (write, acts on the launched alert/case): `alert_comment`, `alert_status`, `alert_tag`,
  `alert_assign`, `alert_add_ioc`, `case_from_alert`, `case_comment`, `case_status`
- **endpoint** (read, admin/analyst via the analyst collect allowlist): `velociraptor_collect`
- **response** (change, admin/responder, behind approval): `velociraptor_quarantine`,
  `velociraptor_command`, `copilot_action` (a vetted SOCFortress remediation script on a host)

## The execution engine (`services/executor.py`)

`launch_run` persists a run and schedules it in the background (the route returns a run id at once);
the builder polls `GET /runs/{id}`. `execute_run` runs the graph in **topological waves**:

- **Bindings.** A node input is a literal, an `EntityRef` (`{"entity": "ip"}` → the run's entities), or a
  `NodeRef` (`{"node": "n1", "path": "a.b"}` → an upstream node's output, dotted path into its data). A
  `NodeRef` *and* a canvas edge both make a node depend on its source, so the engine runs it only after
  the source is done — this is what lets you chain `event_search → extract → virustotal`.
- **Branching.** A false `decision` returns `blocked`; nodes wired downstream of a `blocked`/`skipped`
  node are `skipped` (the branch is closed).
- **Isolation.** Each node runs in its own DB session; one bad node becomes an `error` result beside the
  others, never sinking the run. A cycle or unresolvable ref is settled as an `error`.
- **Dry run.** Resolves and records what *would* run, calling no service.
- **Approval.** `approve_node` runs a pending `change` node **as the approver** (who must hold the role),
  with a guarded claim so exactly one approver executes it; `deny_run_node` settles it unrun. Both audit
  (`playbook.approve` / `playbook.deny`); launch audits `playbook.run`.

## Adding a node

1. Write `async def _run_x(ctx, inputs) -> NodeResult` in `domain/nodes.py`. Re‑apply the service's
   customer/host check (`customer_access_handler.check_customer_access` / `enforce_hostname_access`), do
   lazy imports of the service, and return `NodeResult(status, summary, data)`.
2. `_register(NodeType(type="x", label=…, category=…, risk=…, run=_run_x, inputs=[…]))`.
3. Add a test to `backend/tests/test_playbooks.py` (registration + the refuse paths; a happy path with
   the service monkeypatched). The palette, forms and result view render from the registry, so a
   read‑only node with entity/literal/select inputs needs **no** frontend change.

## Tests

`backend/tests/test_playbooks.py` — pure, no network, no database. The node registry, the executor
(topological order, NodeRef threading, dry run, cycles, decision branching), the approval flow (run‑as‑
approver, role check, race), the catalogues, and alert‑context extraction, all with their one I/O call
monkeypatched. Run: `pytest tests/test_playbooks.py -q`.
