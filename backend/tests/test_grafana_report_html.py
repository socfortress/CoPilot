"""The Grafana report's page. The backend's own browser opens it from disk and prints it, and an analyst chooses the
company's name, the time range's words and the logo: markup in them could frame a file of the backend's into the PDF.

Run with: cd backend && python -m pytest tests/test_grafana_report_html.py
"""

from html.parser import HTMLParser

import pytest
from pydantic import ValidationError

from app.connectors.grafana.schema.reporting import GenerateReportRequest
from app.connectors.grafana.schema.reporting import RequestPanel
from app.connectors.grafana.services.reporting import generate_html

LOGO = "data:image/png;base64,iVBORw0KGgo+/w=="


class Page(HTMLParser):
    """The page's tags, the logo's attributes and the cover's text, as a browser reads them."""

    def __init__(self, html: str):
        super().__init__()
        self.tags, self.logo, self.text = [], {}, []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if dict(attrs).get("class") == "cover-logo":
            self.logo = dict(attrs)

    def handle_data(self, data):
        self.text.append(data.strip())


def report(**named) -> str:
    fields = {"company_name": "SOC Fortress", "timerange_text": "Last 7 days", "logo_base64": LOGO, "timerange": "7d", "rows": [], **named}
    panel = {"panel_id": 1, "org_id": 1, "dashboard_title": "t", "dashboard_uid": "u", "panel_width": 1, "panel_height": 1}
    return generate_html([RequestPanel(**panel, row_id=1, panel_base64="AA==")], GenerateReportRequest(**fields))


def test_the_report_shows_what_it_is_given():
    html = report(company_name="Smith & Sons")
    page = Page(html)
    assert page.logo["src"] == LOGO
    assert {"Smith & Sons", "Last 7 days"} <= set(page.text)
    assert 'src="data:image/png;base64,AA=="' in html


def test_markup_in_what_it_is_given_stays_text():
    frame = '<iframe src="file:///etc/hostname"></iframe>'
    page = Page(report(company_name=frame, timerange_text=frame))
    assert page.tags == Page(report()).tags
    assert page.text.count(frame) == 2


@pytest.mark.parametrize(
    "logo",
    [
        "file:///etc/hostname",
        "http://192.0.2.1/logo.png",
        "//192.0.2.1/logo.png",
        "data:text/html;base64,PGI+",
        f'{LOGO}" onerror="x',
        f"{LOGO}\n",
    ],
)
def test_the_logo_is_an_image_in_the_request_never_an_address(logo):
    """The backend's browser would ask that address, or read that file."""
    with pytest.raises(ValidationError):
        report(logo_base64=logo)


def test_a_logo_can_be_left_out():
    assert Page(report(logo_base64="")).logo["src"] == ""
