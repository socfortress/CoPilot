"""Names that lead to a vendor's shared platform (#1468).

A name whose CNAME chain ends at one of these is served by the vendor's own hosts, which many of its
customers share. The end customer can't approve probing them, so their addresses are never
port-scanned: such a name is only looked at over HTTP and TLS, by name, as a browser would.

Only platforms whose addresses belong to the vendor are listed. A cloud provider's name for a machine or
a load balancer of the customer's own (``*.cloudapp.azure.com``, ``*.elb.amazonaws.com``) isn't one, and
cdncheck already tells CDNs and web application firewalls by their addresses.
"""

import re
from typing import Iterable
from typing import Optional

#: The end of a name -> the vendor.
PLATFORMS = {
    # Web apps and pages
    "amplifyapp.com": "aws",
    "appspot.com": "google",
    "awsapprunner.com": "aws",
    "azurecontainerapps.io": "azure",
    "azurestaticapps.net": "azure",
    "azurewebsites.net": "azure",
    "azure-api.net": "azure",
    "bitbucket.io": "atlassian",
    "firebaseapp.com": "google",
    "ghost.io": "ghost",
    "github.io": "github",
    "gitlab.io": "gitlab",
    "googlehosted.com": "google",
    "herokuapp.com": "heroku",
    "herokudns.com": "heroku",
    "herokussl.com": "heroku",
    "myshopify.com": "shopify",
    "netlify.app": "netlify",
    "netlify.com": "netlify",
    "onrender.com": "render",
    "pages.dev": "cloudflare",
    "run.app": "google",
    "squarespace.com": "squarespace",
    "unbouncepages.com": "unbounce",
    "vercel-dns.com": "vercel",
    "vercel.app": "vercel",
    "web.app": "google",
    "webflow.com": "webflow",
    "webflow.io": "webflow",
    "wixdns.net": "wix",
    "wordpress.com": "wordpress",
    "workers.dev": "cloudflare",
    "wpengine.com": "wpengine",
    # Storage
    "blob.core.windows.net": "azure",
    "web.core.windows.net": "azure",
    # Identity and access
    "auth0.com": "okta",
    "msappproxy.net": "microsoft",
    "okta.com": "okta",
    "onelogin.com": "onelogin",
    # Mail, office and collaboration
    "lync.com": "microsoft",
    "messagelabs.com": "broadcom",
    "mimecast.com": "mimecast",
    "office.com": "microsoft",
    "office365.com": "microsoft",
    "outlook.com": "microsoft",
    "pphosted.com": "proofpoint",
    "sharepoint.com": "microsoft",
    "zoho.com": "zoho",
    "zoom.us": "zoom",
    # Support, documentation and status pages
    "atlassian.net": "atlassian",
    "freshdesk.com": "freshworks",
    "gitbook.io": "gitbook",
    "helpscoutdocs.com": "helpscout",
    "intercom.help": "intercom",
    "readme.io": "readme",
    "readthedocs.io": "readthedocs",
    "service-now.com": "servicenow",
    "statuspage.io": "atlassian",
    "zendesk.com": "zendesk",
    # Marketing, sales and events
    "createsend.com": "campaignmonitor",
    "cvent.com": "cvent",
    "eloqua.com": "oracle",
    "exacttarget.com": "salesforce",
    "force.com": "salesforce",
    "hs-sites.com": "hubspot",
    "hubspot.net": "hubspot",
    "mailgun.org": "mailgun",
    "mktoweb.com": "adobe",
    "pardot.com": "salesforce",
    "salesforce.com": "salesforce",
    "sendgrid.net": "twilio",
}

#: AWS's storage and API gateways, whose names carry the region before the end.
_AWS_SHARED = re.compile(r"(?:^|\.)(?:s3[a-z0-9-]*|execute-api)(?:(?:\.dualstack)?\.[a-z]{2}(?:-[a-z]+)+-[0-9])?\.amazonaws\.com")


def platform_of(names: Iterable[str]) -> Optional[str]:
    """The vendor whose platform one of ``names`` is on: a name, and its CNAME chain."""
    for name in names:
        labels = name.split(".")
        for at in range(1, len(labels) - 1):
            vendor = PLATFORMS.get(".".join(labels[at:]))
            if vendor:
                return vendor
        if name.endswith(".amazonaws.com") and _AWS_SHARED.search(name):
            return "aws"
    return None
