"""Correlation engine: turning the alert stream into incidents (#1316).

An alert says one thing happened; an incident says what is going on. The engine sits
downstream of alert creation and never changes it: it reads alerts after CoPilot has
created them and links the ones that belong together, scores the result, and leaves the
alert rows exactly as ingest wrote them.

Layout follows the split ``soc_management`` uses:

- ``domain/`` — pure rules, no I/O: normalizing identifiers, reading entities out of an
  event (one profile per source), resolving them to assets, grouping repeats, linking
  groups into incidents, the noise model and the score. Everything here is unit-testable
  without a database, an indexer or a clock.

The services (consuming new alerts, cross-source pivots, persistence) and routes are built
on top of the domain; see ``design/correlation-engine/DESIGN.md``.
"""
