"""Correlation services: the I/O and adapters around the pure domain.

The domain (``app.correlation.domain``) knows nothing about CoPilot, Graylog or the indexer.
These services feed it: turning the Graylog events CoPilot has already processed into the
domain's ``AlertFacts`` (``ingest``), building per-customer identity graphs from the agent
and inventory data (later), and persisting results. Nothing here changes an alert or any
existing CoPilot behaviour -- the engine reads downstream of alert creation.
"""
