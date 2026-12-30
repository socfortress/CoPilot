"""The sandbox for templates people write (`app/template_sandbox.py`), and the case reports that use it.

Run with: cd backend && python -m pytest tests/test_template_sandbox.py
"""

import os
from datetime import datetime
from enum import Enum
from typing import Any
from typing import Dict
from typing import List

import pytest
from docx import Document
from jinja2 import StrictUndefined
from jinja2.exceptions import SecurityError
from jinja2.exceptions import UndefinedError
from pydantic import BaseModel

from app.incidents.services.reports import render_document_with_context
from app.incidents.services.reports_pdf import render_html_template
from app.template_sandbox import TemplateSandbox
from app.template_sandbox import plain_data


class Level(str, Enum):
    HIGH = "High"


class Child(BaseModel):
    name: str


class Parent(BaseModel):
    name: str
    level: Level = Level.HIGH
    when: datetime = datetime(2026, 12, 30, 8, 15)
    children: List[Child] = []
    bag: Dict[str, Any] = {}


def _render(source: str, **context: Any) -> str:
    return TemplateSandbox(undefined=StrictUndefined).from_string(source).render(**context)


# ── the sandbox ───────────────────────────────────────────────────────────────


def test_a_models_fields_can_be_read():
    parent = Parent(name="acme", children=[Child(name="web-01")])
    assert _render("{{ p.name }} {{ p.level.value }} {{ p.children[0].name }}", p=parent) == "acme High web-01"


@pytest.mark.parametrize("method", ["parse_raw", "parse_file", "model_validate_json", "model_construct", "model_dump", "json", "copy"])
@pytest.mark.parametrize(
    "way",
    ["{{ p.METHOD }}", "{{ p['METHOD'] }}", "{{ p | attr('METHOD') }}", "{{ [p] | map(attribute='METHOD') | first }}"],
)
def test_nothing_of_a_model_but_its_fields(method, way):
    with pytest.raises(SecurityError):
        _render(way.replace("METHOD", method), p=Parent(name="acme"))


@pytest.mark.parametrize("way", ["{{ c.format('{0}', 1) }}", "{{ c['format']('{0}', 1) }}", "{{ (c | attr('format'))('{0}', 1) }}"])
def test_nothing_at_all_of_a_class(way):
    """`str.format` from the class `str` isn't the guarded one a text has."""
    with pytest.raises(SecurityError):
        _render(way, c=str)


def test_what_templates_normally_do_still_works():
    source = (
        "{% set seen = namespace(n=0) %}{% for x in xs if x %}{% set seen.n = seen.n + 1 %}{{ loop.index }}:{{ x.upper() }} {% endfor %}"
        "{{ seen.n }} {{ '%s-%s' | format('a', 'b') }} {{ '{:>4}'.format(7) }} {{ d.items() | list | length }} {{ dict(a=1).a }}"
    )
    assert _render(source, xs=["a", "", "b"], d={"k": 1}) == "1:A 2:B 2 a-b    7 1 1"


# ── plain data ────────────────────────────────────────────────────────────────


def test_plain_data_is_the_fields_at_any_depth():
    parent = Parent(name="acme", children=[Child(name="web-01")], bag={"child": Child(name="db-01"), "pair": (Child(name="x"), 1)})
    assert plain_data(parent) == {
        "name": "acme",
        "level": Level.HIGH,
        "when": datetime(2026, 12, 30, 8, 15),
        "children": [{"name": "web-01"}],
        "bag": {"child": {"name": "db-01"}, "pair": [{"name": "x"}, 1]},
    }


def test_plain_data_is_a_copy():
    bag = {"iocs": ["192.0.2.1"]}
    copy = plain_data(bag)
    copy["iocs"].append("192.0.2.2")
    assert bag == {"iocs": ["192.0.2.1"]}


# ── case reports ──────────────────────────────────────────────────────────────

CASE = {
    "case": {
        "name": "Phishing <finance>",
        "id": 7,
        "case_creation_time": datetime(2026, 12, 30, 8, 15),
        "alerts": [{"alert_name": "A & B"}],
    },
}
REPORT = "{{ case.name }} #{{ case.id }} {{ case.case_creation_time.strftime('%d.%m.%Y') }}"


def _docx(tmp_path, text: str) -> str:
    path = tmp_path / "template.docx"
    document = Document()
    document.add_paragraph(text)
    document.save(str(path))
    return str(path)


def test_a_word_report_renders(tmp_path):
    rendered = render_document_with_context(_docx(tmp_path, REPORT), CASE)
    try:
        assert Document(rendered).paragraphs[0].text == "Phishing <finance> #7 30.12.2026"
    finally:
        os.remove(rendered)


def test_an_html_report_renders(tmp_path):
    path = tmp_path / "template.html"
    path.write_text("<h1>" + REPORT + "</h1>{% for a in case.alerts %}{{ a.alert_name }}{% endfor %}")
    rendered = render_html_template(str(path), CASE)
    try:
        with open(rendered) as f:
            assert f.read() == "<h1>Phishing &lt;finance&gt; #7 30.12.2026</h1>A &amp; B"
    finally:
        os.remove(rendered)


@pytest.mark.parametrize("attack", ["{{ case.__class__.__mro__ }}", "{{ cycler.__init__.__globals__.os }}", "{{ dict.fromkeys([1]) }}"])
def test_a_report_template_is_held_by_the_sandbox(tmp_path, attack):
    path = tmp_path / "template.html"
    path.write_text(attack)
    for render in (lambda: render_html_template(str(path), CASE), lambda: render_document_with_context(_docx(tmp_path, attack), CASE)):
        with pytest.raises((SecurityError, UndefinedError)):
            render()
