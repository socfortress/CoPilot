# CoPilot Correlation Engine — Design

Status: in `main` (#1439). The domain, persistence, REST surface and the alert page's
Correlation tab are built and tested; the scheduled run (`services/runner.py`, job
`invoke_correlation_engine`, hourly) is built and **off unless `CORRELATION_ENGINE_ENABLED`**.
This document is the single design reference; `CLAUDE.md` carries the load-bearing operational
notes.

## 1. What it is, and what it is not

CoPilot already turns raw telemetry into **alerts** via CoPilot Searches (Graylog event
definitions over Wazuh/Sysmon, O365, Suricata, …). Those alerts arrive one at a time, at
whatever rate the fleet produces them — on the measured lab stream, 13k alerts over 40 days
across two customers, 83% of them Wazuh level 12/14 (all "Critical"), one rule (92920) 93% of
a catch-all that was itself 76% of the volume. Severity cannot rank that, and an analyst
cannot read it alert-by-alert.

The correlation engine is a **deterministic layer on top of CoPilot Searches**. It runs
*downstream* of alert creation and never changes it:

1. reads the alerts CoPilot already created,
2. **links** the ones that belong together into **incidents**,
3. **scores** each incident and says *why*,
4. and — the core goal — runs **related and newly-authored searches around each alert**
   (scoped to its host/user/IP within a time window) and attaches the hits.

It is **not** Talon. Talon is the AI analyst that renders intent verdicts and investigates.
The correlation engine is the deterministic cross-alert **linking + scoring + automation**
layer that *gates and feeds* Talon: it decides what is worth an investigation, assembles the
context (the incident + the hunt around it), and hands that over. It renders no verdicts, runs
no model, and makes no outbound change. Think of it as the SIEM-correlation tier a Splunk ES
"notable event" + risk-based-alerting pipeline occupies — built from CoPilot's own rule corpus
and field conventions rather than a separate query language.

Determinism is a design rule, not an accident: the same alerts in always produce the same
incidents, scores and follow-ups out (stable sorts everywhere, no wall-clock in the pure
layer). That makes a replay over weeks reproducible and a scheduler tick auditable.

## 2. Layout

```
backend/app/correlation/
  domain/            pure, no I/O — the whole algorithm
    normalize.py       canonicalize host/user/ip/mac/hash/path; IP scope; shared-account test
    entities.py        EntityType, Role, Entity, AlertFacts (one alert as received)
    profiles.py        one SourceProfile per source shape; Family, SeedKind
    extract.py         AlertFacts -> ExtractedAlert (entities, detection, tactics, actor, family)
    identity.py        per-customer IdentityGraph: host/agent/MAC merge; IP resolves at a time
    groups.py          Layer 1 — repeat collapse (customer+asset+detection+actor, bounded span)
    noise.py           fleet/recurring/tooling vs rare, from fleet base rates
    linking.py         Layers 2-4 — strong/co-occurrence/campaign links; bounded assembly -> Incident
    scoring.py         IncidentScore: severity+detections+tactics+families+rarity+edr - noise, with factors
    followup.py        choose related searches (explicit > story > forward-tactic) + enrichment candidates
    pivot.py           Lucene entity-scope clause across every source's fields + time window
    serialize.py       incident/group/link/score -> JSON-safe records (+ SCHEMA_VERSION)
    narrative.py       one-sentence incident summary + headline + ATT&CK coverage (matrix-free)
    fingerprint.py     stable corr-<hex> identity for an incident's shape (cross-run continuity)
    coverage.py        corpus coverage analyzer over the correlation: blocks
    engine.py          correlate(): the whole pipeline over a batch
  services/          I/O — DB, indexer, object store
    ingest.py          a processed gl-events doc -> AlertFacts
    identity_source.py build IdentityGraph from agents + wazuh-states-inventory-* + EDR rosters
    collect.py         read processed gl-events, fetch originals, build facts
    followup.py        build_corpus (rules_cache + MITRE), run_followups (scope + run, fail open)
    handoff.py         build_handoff: the bounded Talon hand-off payload for one incident
    tick.py            run_tick: collect -> correlate -> hunt -> (hand-off) -> persist
    persistence.py     schema-free MinIO store for incidents + follow-up runs
  routes/ + schema/  read-only REST surface at /api/correlation (runs, incidents)
```

The domain layer imports nothing from services; services compose the domain and own every
side effect. This is the clean split `soc_management` uses and the rest of the backend
approximates.

## 3. Entity model

An alert enters as `AlertFacts` (`entities.py`): `alert_id`, `customer_code`, `title`,
`seen_at` (the event's own naive-UTC time, **not** `alert_creation_time`, which ingest moves),
the flat `event` document in Graylog's naming, and the two keys that tie it to CoPilot —
`search_id` (the CoPilot Search that fired, from the event definition's `RULE_ID`) and
`copilot_alert_id` (the alert it became; several occurrences share one when ingest merged
them into an open alert).

`extract()` reads facts through one `SourceProfile` (`profiles.py`, one per source shape:
Wazuh/Sysmon, syslog, O365, Suricata, Cisco, pfSense, Sophos, Trellix, …) into an
`ExtractedAlert`: a `Family` (WAZUH/EDR/NETWORK/CLOUD/…), a `Detection` (its identity — the
CoPilot Search when known, else title±rule, since a catch-all title is told apart by the rule
beneath it), a tuple of `Entity` (type + normalized value + role + source field), the ATT&CK
`tactics`/`techniques`, the `actor` (the process that acted, path-normalized), an optional
`SeedKind` (THREAT vs housekeeping), and `severity`.

`Entity` carries a normalized `value` (`normalize.py` lowercases hosts, strips user domains to
aliases, scopes IPs public/private, canonicalizes paths/hashes) and a `Role`
(SUBJECT/PARENT/TARGET/SOURCE/DESTINATION) so "the host it happened on" and "the host it talked
to" never blur.

## 4. The pipeline (`engine.correlate`)

Pure, keyed by customer code for identities and critical assets:

1. **extract** every fact through the profiles.
2. **noise model** (`noise.py`) from a first grouping pass: prevalence is a property of the
   alerts (how many assets/days/counts per signature), so one pass builds it. A signature
   that fires on much of the fleet, or every day, is FLEET/RECURRING; a security/management
   agent doing its job is TOOLING; everything else RARE. Built from the batch for a replay
   and for the scheduled run, which re-reads the trailing week each hour for that reason; a
   run over a short window must be passed a trailing baseline's model instead (`noise=`),
   or it looks like it has no history and nothing reads as noise.
3. **group repeats** (`groups.py`, Layer 1): one detection, by one actor, on one asset, within
   a bounded span (8h gap / 24h max; background signatures fold to 72h/7d). This is most of the
   reduction — ~15× on the measured stream. The actor is in the key so a credential stealer on
   `mstsc.exe` is not hidden inside the all-day scanner hits for the same rule.
4. **link** (`linking.py`, Layers 2-4):
   - **strong** (exact keys, no window): process-GUID lineage, logon session, shared uncommon
     file — but only between *different* detections (a long-lived process keeps its GUID for
     days; linking a noisy signature's daily groups through it rebuilds the background incident
     the span cap exists to cut).
   - **co-occurrence** (windowed): different detections on one subject whose onsets fall within
     `window`; `cross_source` when two sensor families saw it; the weaker `user_window` is one
     non-shared account on two assets. Never from a noisy group.
   - **campaign** (windowed): one non-noisy signature, or one rare file/domain/public address,
     on several assets. Same-rule-on-many-hosts is usually the opposite of a campaign (the
     fleet's noisiest rules reach the most hosts), which is why the noise model gates this layer.
5. **assemble** (`linking.assemble`): union-find, strongest links first then earliest, refusing
   any link that would stretch an incident past its span cap (24h, 72h for strong). The cap is
   what keeps a chain of individually reasonable links from becoming a week-long incident.
   Returns `Incident`s and the links it refused (shown as "related", never merged).
6. **score** (`scoring.py`): see §5.

Output is a `Correlation` (alerts, groups, noise model, links, refused links, incidents,
`{incident_id: IncidentScore}`).

## 5. Scoring

Severity alone cannot rank this stream, so `score_incident` adds everything severity does not
see, each point carrying a `ScoreFactor` that names it (for the analyst, and for Talon):

- base **severity** of the most severe alert;
- **+ per extra detection** that agrees (capped);
- **+ ATT&CK tactic progression** — tactics that *different* detections add (one Wazuh rule
  mapped to two tactics at once is one step, not two);
- **+ sensor families** that independently saw it;
- **+ strong link**, **+ campaign** (more for 3+ assets — two assets looks like one AD change
  logged on two DCs), **+ rare for this customer**, **+ EDR reported a threat**,
  **+ critical asset**;
- **− all background** / **− all tooling** (drives the fleet's noise down and out).

Clamped to 0-100, banded Critical/High/Medium/Low. The bands are the hand-off gate: what a
scheduler tick would escalate to Talon, and the order an analyst works a queue in.

## 6. The `correlation:` block (in `socfortress/CoPilot-Search-Queries`)

A new **top-level, optional** key on a rule. CoPilot's loader tolerates it (`yaml.safe_load`
then `rule.get(...)` field-by-field, no strict schema), so it is invisible to everything that
doesn't read it. Two sections, both consumed by `followup.py`:

```yaml
correlation:
  window: 1h
  related_rules:                 # existing CoPilot Searches to run around an alert from this rule
    - id: windows-lateral-rdp-001
      name: WINDOWS - LATERAL MOVEMENT - RDP
      reason: same analytic story (Ransomware); look for lateral movement after this
  enrichment_searches:           # NEW ad-hoc queries AUTHORED for this rule and run scoped
    - name: All Sysmon activity on this host in the window
      query: data_win_system_eventID:*
      pivot_on: [host]
      window: 2h
    - name: Network connections from this host
      query: data_win_system_eventID:3
      pivot_on: [host]
```

`related_rules` reuses the corpus; `enrichment_searches` is the differentiator — the engine
**creates** searches on top of the alert, not only invoking existing rules. Selection
(`domain.followup.select_followups`) ranks explicit > same analytic story > forward kill-chain
tactic sharing a data source, drops the firing rule itself and slow `full_log`-regex rules, and
caps the set. Enrichment searches always run (they are explicit on the rule).
`services.followup.run_followups` scopes each candidate to the incident's entities
(`pivot.scope_clause` across every source's field names), applies per-search `pivot_on`/`window`
overrides, runs it against the alert indices with a per-pivot timeout, and **fails open** — one
slow or malformed pivot never sinks the hunt. All 3,057 corpus rules now carry
`enrichment_searches` (+11,838 searches); 2,130 also carry `related_rules` (+14,533).

## 7. Persistence (`services/persistence.py`) — schema-free, like File Analysis

No new DB schema, no Alembic migration. An incident and the hunt around it are key lookups, so
they are JSON objects in MinIO (bucket `correlation`), tenant-isolated by key prefix:

```
{cc}/runs/{run_id}/manifest.json                    run manifest (counts, incident ids, alert id range)
{cc}/runs/{run_id}/alerts.json                      CoPilot alert id -> incident id, for the alert page
{cc}/runs/{run_id}/incidents/{incident_id}.json     full incident record (+ embedded follow-up)
{cc}/runs/{run_id}/incidents/{incident_id}.sum.json light summary row for listing
```

The manifest is written last: a run without one never finished, and no reader lists it.

A **run** is one `correlate(...)` invocation (a replay or a scheduler tick); incidents are
numbered within a run, so `run_id` (a sortable UTC timestamp) namespaces them. A follow-up hunt
is per incident, so it is embedded in that incident's record — one object carries both.

Record shapes are pure (`domain/serialize.py`): enums as values, datetimes as ISO strings, only
the identifying fields (never the alert documents), and `copilot_alert_ids` on every group and
incident so the UI/Talon can link straight back to the real CoPilot alerts. `SCHEMA_VERSION` is
bumped when the shape changes; a reader treats a mismatch as a miss, exactly like File
Analysis's `ENGINE_VERSION`.

The store takes an injectable `ObjectStore` (`put_json`/`get_json`/`list_prefix`/`list_dirs`/
`remove`): `InMemoryObjectStore` keeps the tests hermetic (no MinIO, no network);
`MinioObjectStore` reuses CoPilot's data-store session with the same retry/backoff and
miss-as-None semantics as `file_analysis.state_store`. `CorrelationStore` composes them:
`save_run`, `load_incident`, `list_incidents`, `list_runs`, `load_manifest`, `delete_run`, plus
what the scheduled run needs:

- `find_incident_for_alert` (the alert page): newest run first, a run whose alert id range leaves
  the alert out is skipped unread, the others answer from `alerts.json` (one object; a run stored
  before the index is read summary by summary). Runs are listed one level deep (`list_dirs`,
  MinIO's non-recursive listing), never object by object, and read 16 at a time.
- `latest_followups`: the hunts of a customer's newest run, by what they searched, for reuse.
- `prune_runs`: retention. The newest three runs, then the newest of each UTC day for the
  retention period (30 days); an unfinished run older than 6 h goes; a run id the engine didn't
  make (a replay's) is never touched. A run is a snapshot of its whole window, so one a day is
  enough to find an alert's incident after the alert has left the window.

## 8. Wiring plan

- **Ingest** (`services/ingest.py`): a processed `gl-events` doc → `AlertFacts` (maps `RULE_ID`
  → `search_id`, `COPILOT_ALERT_ID` → `copilot_alert_id`). Read-only.
- **Identity** (`services/identity_source.py`): build each customer's `IdentityGraph` from the
  `agents` table + `wazuh-states-inventory-*` + EDR rosters, rebuilt for each run. The inventory
  indices are named after the Wazuh cluster and a document names its agent but no customer, so
  only the customer's own agents' documents are read, by exact (Wazuh id, name) pair.
- **Collect** (`services/collect.py`): read processed `gl-events`, fetch each original from the
  indexer (the wildcard+exclusion pattern `*,-.*,-gl-events*,-wazuh-states-*…`, never a long
  index list — it overflows the HTTP line), build facts. Light on the indexer, backs off when
  unreachable.
- **Run modes**: a **replay** over a history window (`tick.collect_and_run_tick`) and the
  **scheduled run** (`runner.run_engine`, built): every hour, off unless
  `CORRELATION_ENGINE_ENABLED`, each customer in turn re-correlates its trailing week
  (`CORRELATION_ENGINE_WINDOW_DAYS`, 7), so the noise model comes from the batch as in a replay
  (a week is long enough for FLEET and RECURRING) and incidents that span the hour boundary are
  never cut in two. Both call `correlate` (in a thread: it is pure CPU), then the follow-up hunt
  per incident worth it (band ≥ Medium), then `CorrelationStore.save_run`. One replica runs at a
  time (a MySQL named lock); a customer's failure never stops the others.
- **Every hunt is its customer's**: the alert indices hold every customer's logs and a host
  name, user or address is no tenant key, so each search is ANDed with the customer's
  `document_access.customer_filter_for` clause, and an incident without one is not hunted. The
  corpus is the catalog plus the customer's own custom rules.
- **Hunts are reused and capped**: `plan_hunt` works out a hunt's searches first; their digest
  (`HuntPlan.inputs`: every search's rule, query, scope and window, the customer's filter, the
  sample size, `HUNT_VERSION`) finds the same hunt in the customer's newest run, which is kept
  when it ran after its last window closed and settled (30 min) without an indexer error. The
  rest run most urgent first, at most `CORRELATION_ENGINE_MAX_HUNTS` (25) per customer and run;
  the others wait for a later run. So re-correlating the week every hour searches only around
  what is new or still open.
- **REST surface** (built — `routes/correlation.py`, wired in `copilot.py`; admin/analyst,
  every `{customer_code}` route tenant-checked): `GET /api/correlation/{cc}/runs`,
  `.../runs/{run_id}`, `.../runs/{run_id}/incidents`, `.../incidents/{id}`, `.../triage`, and
  `/{cc}/alert/{alert_id}` (the incident an alert is in, plus whether the scheduled run is on
  here, its window and interval, so the alert page never promises a run that won't come) —
  thin reads over the store (an injectable `ObjectStore`, so tests are hermetic). No write
  route: the engine writes, the UI reads.
- **Hand-off to Talon**: an incident at/over the escalation band, with its follow-up hits, is
  the context Talon is handed — the engine decides *what* to investigate; Talon investigates.
  `services/handoff.py:build_handoff` builds that bounded payload (`correlation.handoff.v1`), and
  `run_tick(build_handoffs=True)` returns one per hunted incident. The engine prepares it; it
  never calls Talon (a guardrail).

## 9. Non-negotiables

- **Read-only on production/lab** except the isolated `corr-ruletest-*` test index and local
  git commits. Never write `gl-events*`/`wazuh-*`/real alert indices, never provision to
  Graylog, never create/modify CoPilot alerts, never trigger Talon.
- **Every hunt is its customer's**: each search carries the customer's filter; no filter, no
  hunt. A hunt never searches every customer's logs.
- **Opt-in load**: the scheduled run reads the indexer for every customer every hour, so a
  deployment turns it on (`CORRELATION_ENGINE_ENABLED`); the events read, the hunts run and the
  runs kept are bounded.
- **Deterministic**: stable sorts, no wall-clock in the pure layer; same input → same output.
- **Schema-free persistence**: MinIO objects, no new table, no migration.
- **Fail open on the hunt**: one bad pivot never sinks the follow-up run; the incident still
  stands.

## 10. Tests

`backend/tests/test_correlation_*.py` (run the files explicitly — `-k correlation` pulls
unrelated files that error at import on a pre-existing sniffio/anyio quirk). Hermetic (no DB,
no network): the indexer, the object store and the scheduled run's database reads are faked
(`test_correlation_tick.py`, `test_correlation_runner.py` for the run, its reuse, cap, retention
and tenancy). `correlation_support.py` builds
events in the flat shape the SOCFortress pipelines produce; `correlation_fixtures.py` replicates
true log structures (a genuine Sysmon EventID 1, Tetragon process_exec, O365, Suricata, auditd)
so profiles, extraction and lineage are exercised without live volume.

## 11. Sources and the continuous-enhancement modules

**Source profiles** (`domain/profiles.py`), by endpoint standard: **Windows — Sysmon** (the
Windows event log via Wazuh); **Linux — Tetragon** (Cilium eBPF: `process_exec`/`kprobe`/`exit`,
with `exec_id` giving Linux the same process-lineage linking Sysmon's process GUID gives Windows)
and **auditd** (secondary; `data_audit_exe` as the actor). Network/cloud (Suricata, Cisco, pfSense,
Office 365) and EDR (Sophos, Trellix) are supported but secondary. Adding a source is one more
`SourceProfile`; the `PROCESS` normalizer accepts both a Sysmon GUID and a namespaced Tetragon
`exec_id`.

**Modules added after the core pipeline** (all pure unless noted): `narrative.py` (incident
narrative, headline, ATT&CK `mitre_coverage` — matrix-free, kill-chain ordered), `fingerprint.py`
(`corr-<hex>` shape identity for cross-run continuity, persisted on the record as schema v2),
`coverage.py` (corpus coverage over the `correlation:` blocks — a morning-review/API artifact),
`services/handoff.py` (the Talon hand-off payload), `services/tick.py` (the orchestration, with
an optional hand-off step), and the `routes/`+`schema/` read API. Every one is covered by
`test_correlation_*.py` and keeps the suite green.
