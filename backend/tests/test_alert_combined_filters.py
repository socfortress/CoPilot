"""``GET /incidents/db_operations/alerts/filter``: combined criteria, a date range, and one
visibility for the page and its count (#1245).

The count used to skip tag RBAC that the page applied, so ``total_filtered`` could count
alerts the user cannot see (phantom pages, and a hint of what is hidden). Mocked
session; no database. The SQL runs for real in tests/e2e/alert_filters_e2e.py.

Run with: cd backend && python -m pytest tests/test_alert_combined_filters.py
"""

import asyncio
import os
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest

os.environ.setdefault("JWT_SECRET", "test-only-secret-not-the-compromised-default")

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import literal  # noqa: E402

import app.incidents.routes.db_operations as routes  # noqa: E402
import app.incidents.services.db_operations as dbo  # noqa: E402
from app.time_utils import to_naive_utc  # noqa: E402

USER = SimpleNamespace(id=7, username="acme.viewer", role_id=4)


def _sql(clauses) -> str:
    return " AND ".join(str(clause.compile(compile_kwargs={"literal_binds": True})) for clause in clauses)


# ── criteria ──────────────────────────────────────────────────────────────


def test_no_criteria_add_no_clause():
    assert dbo._alert_criteria() == []


def test_every_criterion_combines():
    clauses = dbo._alert_criteria(
        alert_title="login",
        status="OPEN",
        source="wazuh",
        asset_name="web-01",
        tags=["phishing", "vip"],
        date_from=datetime(2026, 10, 1),
        date_to=datetime(2026, 10, 13, 23, 59, 59),
    )
    sql = _sql(clauses)
    assert len(clauses) == 7
    assert "alert_name LIKE '%login%'" in sql
    assert "status IN ('OPEN')" in sql and "source = 'wazuh'" in sql and "asset_name = 'web-01'" in sql
    assert "tag IN ('phishing', 'vip')" in sql  # any of the tags
    assert "alert_creation_time >= '2026-10-01 00:00:00'" in sql
    assert "alert_creation_time <= '2026-10-13 23:59:59'" in sql


# ── severity (#1322) ──────────────────────────────────────────────────────


def test_severity_matches_any_of_the_levels():
    with patch.dict(os.environ, {"DEFAULT_ALERT_SEVERITY": "Informational"}):
        sql = _sql(dbo._alert_criteria(severity=["Critical", "Medium"]))
    assert "severity IN ('Critical', 'Medium')" in sql
    assert "IS NULL" not in sql  # the default level was not asked for


def test_the_default_level_includes_alerts_whose_source_gave_no_severity():
    """NULL reads as the deployment default everywhere (``severity_of``); the filter agrees."""
    with patch.dict(os.environ, {"DEFAULT_ALERT_SEVERITY": ""}):  # unset: High
        sql = _sql(dbo._alert_criteria(severity=["Critical", "High"]))
    assert "severity IN ('Critical', 'High') OR incident_management_alert.severity IS NULL" in sql


def test_the_null_slice_follows_the_configured_default():
    with patch.dict(os.environ, {"DEFAULT_ALERT_SEVERITY": "Medium"}):
        assert "IS NULL" not in _sql(dbo._alert_criteria(severity=["High"]))
        assert "IS NULL" in _sql(dbo._alert_criteria(severity=["Medium"]))


def test_severity_combines_with_the_other_criteria():
    clauses = dbo._alert_criteria(status="OPEN", verdict="UNTRIAGED", severity=["Critical"])
    sql = _sql(clauses)
    assert len(clauses) == 3
    assert "status IN ('OPEN')" in sql and "verdict IS NULL" in sql and "severity IN ('Critical')" in sql


def test_the_alert_response_carries_the_effective_severity():
    def alert(severity):
        return SimpleNamespace(
            id=1,
            alert_creation_time=datetime(2026, 10, 1),
            time_closed=None,
            alert_name="x",
            alert_description="x",
            status="OPEN",
            customer_code="ACME",
            source="office365",
            assigned_to=None,
            escalated=False,
            severity=severity,
            verdict=None,
            verdict_reason=None,
            verdict_note=None,
            verdict_by=None,
            verdict_at=None,
        )

    with patch.dict(os.environ, {"DEFAULT_ALERT_SEVERITY": "Medium"}):
        assert dbo.build_alert_out(alert("Critical")).severity == "Critical"
        assert dbo.build_alert_out(alert(None)).severity == "Medium"


# ── unassigned, several statuses, escalated, linked to a case (#1331) ──────


def test_unassigned_matches_alerts_nobody_is_assigned():
    sql = _sql(dbo._alert_criteria(assigned_to="UNASSIGNED"))
    assert "assigned_to IS NULL OR incident_management_alert.assigned_to = ''" in sql


def test_a_username_still_matches_exactly():
    assert "assigned_to = 'alice'" in _sql(dbo._alert_criteria(assigned_to="alice"))


def test_several_statuses_match_any_of_them():
    sql = _sql(dbo._alert_criteria(status=["OPEN", "IN_PROGRESS", "PENDING_CUSTOMER"]))
    assert "status IN ('OPEN', 'IN_PROGRESS', 'PENDING_CUSTOMER')" in sql


@pytest.mark.parametrize("value, clause", [(True, "escalated IS true"), (False, "escalated IS false")])
def test_escalated_both_ways(value, clause):
    assert clause in _sql(dbo._alert_criteria(escalated=value))


def test_linked_to_case_both_ways():
    linked = _sql(dbo._alert_criteria(linked_to_case=True))
    unlinked = _sql(dbo._alert_criteria(linked_to_case=False))
    assert "incident_management_alert.id IN (SELECT incident_management_casealertlink.alert_id" in linked
    assert "incident_management_alert.id NOT IN (SELECT incident_management_casealertlink.alert_id" in unlinked


def test_the_new_criteria_combine_with_the_others():
    clauses = dbo._alert_criteria(
        assigned_to="UNASSIGNED",
        status=["OPEN", "IN_PROGRESS"],
        escalated=False,
        linked_to_case=False,
        severity=["Critical"],
    )
    assert len(clauses) == 5


def test_a_range_may_be_open_on_either_side():
    assert "alert_creation_time >=" in _sql(dbo._alert_criteria(date_from=datetime(2026, 10, 1)))
    assert "alert_creation_time <=" in _sql(dbo._alert_criteria(date_to=datetime(2026, 10, 1)))


def test_aware_times_become_naive_utc_like_the_column():
    rome = timezone(timedelta(hours=2))
    assert to_naive_utc(datetime(2026, 10, 1, 0, 0, tzinfo=rome)) == datetime(2026, 9, 30, 22, 0)
    assert to_naive_utc(datetime(2026, 10, 1, 9, 0)) == datetime(2026, 10, 1, 9, 0)
    assert to_naive_utc(None) is None


# ── the count shares the page's visibility ────────────────────────────────


def test_the_count_applies_the_visibility_it_is_given():
    session = AsyncMock()
    session.execute = AsyncMock(return_value=MagicMock(scalar_one=MagicMock(return_value=3)))
    marker = literal("VISIBILITY") == literal("VISIBILITY")

    total = asyncio.run(dbo.alerts_total_multiple_filters(db=session, status="OPEN", visibility=[marker]))

    assert total == 3
    sql = str(session.execute.await_args.args[0].compile(compile_kwargs={"literal_binds": True}))
    assert "'VISIBILITY' = 'VISIBILITY'" in sql and "status IN ('OPEN')" in sql


def test_the_page_uses_the_given_visibility_instead_of_its_own_tag_check():
    session = AsyncMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = []
    session.execute = AsyncMock(return_value=result)
    marker = literal("VISIBILITY") == literal("VISIBILITY")

    with patch.object(dbo.tag_access_handler, "build_alert_query_filters", AsyncMock()) as own_tag_check:
        asyncio.run(dbo.list_alerts_multiple_filters(db=session, user=USER, visibility=[marker]))

    own_tag_check.assert_not_awaited()
    sql = str(session.execute.await_args.args[0].compile(compile_kwargs={"literal_binds": True}))
    assert "'VISIBILITY' = 'VISIBILITY'" in sql


def test_tag_visibility_compiles_inside_a_query_that_joins_the_tag_table():
    """A tag-restricted analyst's EXISTS clauses must correlate on Alert only.

    The filtered list joins AlertToTag for its tag criterion; auto-correlation took
    that table out of the subquery too and every such list failed with
    "returned no FROM clauses" (found by tests/e2e/alert_filters_e2e.py).
    """
    restricted = {"accessible_tags": {5}, "include_untagged": True, "default_tag_id": None}
    with (
        patch.object(dbo.customer_access_handler, "resolve_effective_customers", AsyncMock(return_value=["ACME"])),
        patch.object(dbo.tag_access_handler, "build_alert_query_filters", AsyncMock(return_value=restricted)),
    ):
        visibility = asyncio.run(dbo.alert_visibility_filters_for_user(USER, AsyncMock()))

    query = (
        dbo.select(dbo.Alert)
        .join(dbo.AlertToTag, dbo.AlertToTag.alert_id == dbo.Alert.id, isouter=True)
        .join(dbo.AlertTag, dbo.AlertToTag.tag_id == dbo.AlertTag.id, isouter=True)
        .where(*visibility)
    )
    sql = str(query.compile(compile_kwargs={"literal_binds": True}))
    assert sql.count("FROM incident_management_alert_to_tag") == 2  # one per EXISTS


# ── the route ─────────────────────────────────────────────────────────────


def _call(**params):
    defaults = dict(
        assigned_to=None,
        alert_title=None,
        customer_codes=None,
        source=None,
        asset_name=None,
        status=None,
        tags=None,
        ioc_value=None,
        verdict=None,
        verdict_reason=None,
        severity=None,
        escalated=None,
        linked_to_case=None,
        date_from=None,
        date_to=None,
        alert_name=None,
        opened_from=None,
        opened_before=None,
        priority=None,
        sort_by=routes.AlertSortBy.ID,
        page=1,
        page_size=25,
        order="desc",
        current_user=USER,
        db=AsyncMock(),
    )
    return asyncio.run(routes.list_alerts_multiple_filters_endpoint(**{**defaults, **params}))


def _patched(visibility):
    listed = AsyncMock(return_value=[])
    counted = AsyncMock(return_value=0)
    patches = [
        patch.object(routes, "alert_visibility_filters_for_user", AsyncMock(return_value=visibility)),
        patch.object(routes, "list_alerts_multiple_filters", listed),
        patch.object(routes, "alerts_total_multiple_filters", counted),
        patch.object(routes, "alert_status_counts_for_user", AsyncMock(return_value=dbo.StatusCounts())),
    ]
    return patches, listed, counted


def _run_with(visibility, **params):
    patches, listed, counted = _patched(visibility)
    for p in patches:
        p.start()
    try:
        response = _call(**params)
    finally:
        for p in patches:
            p.stop()
    return response, listed, counted


def test_page_and_count_get_the_same_visibility_and_criteria():
    visibility = ["<customers and tags>"]
    _, listed, counted = _run_with(visibility, status=[routes.AlertStatus.OPEN], tags=["vip"], date_from=datetime(2026, 10, 1))

    for call in (listed, counted):
        kwargs = call.await_args.kwargs
        assert kwargs["visibility"] is visibility
        assert (kwargs["status"], kwargs["tags"], kwargs["date_from"]) == (["OPEN"], ["vip"], datetime(2026, 10, 1))


def test_severity_reaches_page_and_count_as_plain_levels():
    _, listed, counted = _run_with([], severity=[routes.CaseSeverity.CRITICAL, routes.CaseSeverity.LOW])
    for call in (listed, counted):
        assert call.await_args.kwargs["severity"] == ["Critical", "Low"]


def test_no_severity_filter_reaches_the_services_as_none():
    _, listed, counted = _run_with([], status=[routes.AlertStatus.OPEN])
    assert listed.await_args.kwargs["severity"] is None and counted.await_args.kwargs["severity"] is None


def test_statuses_escalated_and_linked_reach_page_and_count():
    _, listed, counted = _run_with(
        [],
        assigned_to="UNASSIGNED",
        status=[routes.AlertStatus.OPEN, routes.AlertStatus.PENDING_CUSTOMER],
        escalated=True,
        linked_to_case=False,
    )
    for call in (listed, counted):
        kwargs = call.await_args.kwargs
        assert kwargs["assigned_to"] == "UNASSIGNED"
        assert kwargs["status"] == ["OPEN", "PENDING_CUSTOMER"]
        assert (kwargs["escalated"], kwargs["linked_to_case"]) == (True, False)


def test_the_route_turns_aware_dates_into_naive_utc():
    rome = timezone(timedelta(hours=2))
    _, listed, _ = _run_with([], date_from=datetime(2026, 10, 1, 0, 0, tzinfo=rome))
    assert listed.await_args.kwargs["date_from"] == datetime(2026, 9, 30, 22, 0)


def test_a_user_who_sees_nothing_gets_an_empty_page_without_querying():
    response, listed, counted = _run_with(None, status=[routes.AlertStatus.OPEN])
    assert (response.alerts, response.total_filtered) == ([], 0)
    listed.assert_not_awaited()
    counted.assert_not_awaited()


def test_the_opened_window_and_exact_name_reach_page_and_count_as_naive_utc():
    """The portal's Activity page (#1284) links here with the window it counted in."""
    rome = timezone(timedelta(hours=2))
    _, listed, counted = _run_with(
        [],
        alert_name="Brute force",
        opened_from=datetime(2026, 10, 1, 2, 0, tzinfo=rome),
        opened_before=datetime(2026, 10, 31, tzinfo=timezone.utc),
    )
    for call in (listed, counted):
        kwargs = call.await_args.kwargs
        assert kwargs["alert_name"] == "Brute force"
        assert (kwargs["opened_from"], kwargs["opened_before"]) == (datetime(2026, 10, 1, 0, 0), datetime(2026, 10, 31, 0, 0))


@pytest.mark.parametrize("before", [datetime(2026, 10, 1), datetime(2026, 9, 1)])
def test_an_empty_or_reversed_opened_window_is_refused(before):
    with pytest.raises(HTTPException) as exc:
        _call(opened_from=datetime(2026, 10, 1), opened_before=before)
    assert exc.value.status_code == 422


def test_a_reversed_range_is_refused():
    with pytest.raises(HTTPException) as exc:
        _call(date_from=datetime(2026, 10, 13), date_to=datetime(2026, 10, 1))
    assert exc.value.status_code == 422


def test_priorities_reach_page_and_count_as_numbers_and_the_sort_only_the_page():
    """#1412: the list and its total are filtered by the same priorities; only the page is sorted."""
    _, listed, counted = _run_with(
        [],
        priority=[routes.AlertPriority.P3, routes.AlertPriority.P1],
        sort_by=routes.AlertSortBy.PRIORITY,
    )
    assert listed.await_args.kwargs["priority"] == [1, 3]
    assert counted.await_args.kwargs["priority"] == [1, 3]
    assert listed.await_args.kwargs["sort_by"] == "priority"
    assert "sort_by" not in counted.await_args.kwargs


def test_no_priority_filter_reaches_the_services_as_none_and_the_sort_stays_by_id():
    _, listed, counted = _run_with([])
    assert listed.await_args.kwargs["priority"] is None and counted.await_args.kwargs["priority"] is None
    assert listed.await_args.kwargs["sort_by"] == "id"
