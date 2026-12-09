from datetime import datetime
from enum import Enum
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import field_validator

from app.agents.asset_context.utils.criticality import requested_levels
from app.agents.asset_context.utils.text import tag_filters


class WazuhVulnerabilityData(BaseModel):
    """Schema for processing raw Wazuh vulnerability data from Elasticsearch"""

    cve_id: str = Field(..., alias="id")
    severity: str
    title: str = Field(..., alias="description")
    references: Optional[str] = Field(None, alias="reference")
    detected_at: datetime
    published_at: Optional[datetime] = None
    base_score: Optional[float] = Field(None, alias="base")
    package_name: Optional[str] = None
    package_version: Optional[str] = None
    package_architecture: Optional[str] = None
    model_config = ConfigDict(populate_by_name=True)


class AgentVulnerabilityOut(BaseModel):
    """Output schema for agent vulnerabilities"""

    id: int
    cve_id: str
    severity: str
    title: str
    references: Optional[str] = None
    status: str
    discovered_at: datetime
    remediated_at: Optional[datetime] = None
    epss_score: Optional[str] = None
    epss_percentile: Optional[str] = None
    package_name: Optional[str] = None
    agent_id: str
    customer_code: Optional[str] = None


class AgentVulnerabilitiesResponse(BaseModel):
    """Response schema for agent vulnerabilities"""

    vulnerabilities: List[AgentVulnerabilityOut]
    success: bool
    message: str
    total_count: int


class VulnerabilitySyncRequest(BaseModel):
    """Request schema for syncing vulnerabilities - all fields optional"""

    customer_code: Optional[str] = Field(None, description="Optional customer code filter")
    agent_name: Optional[str] = Field(None, description="Optional specific agent name")
    force_refresh: bool = Field(False, description="Force refresh of existing vulnerabilities")


class VulnerabilitySyncResponse(BaseModel):
    """Response schema for vulnerability sync operations"""

    success: bool
    message: str
    synced_count: int
    errors: List[str] = []


class VulnerabilityStatsResponse(BaseModel):
    """Response schema for vulnerability statistics"""

    total_vulnerabilities: int
    critical_count: int
    high_count: int
    medium_count: int
    low_count: int
    by_customer: dict = {}
    success: bool
    message: str


class VulnerabilityDeleteResponse(BaseModel):
    """Response schema for vulnerability delete operations"""

    success: bool
    message: str
    deleted_count: int
    errors: List[str] = []


class VulnerabilitySearchRequest(BaseModel):
    """Request schema for searching vulnerabilities from Wazuh indexer"""

    customer_code: Optional[str] = Field(None, description="Filter by customer code")
    agent_name: Optional[str] = Field(None, description="Filter by agent hostname")
    severity: Optional[str] = Field(None, description="Filter by severity (Critical, High, Medium, Low)")
    page: int = Field(1, description="Page number for pagination", ge=1)
    page_size: int = Field(50, description="Number of vulnerabilities per page", ge=1, le=1000)
    cve_id: Optional[str] = Field(None, description="Filter by specific CVE ID")
    package_name: Optional[str] = Field(None, description="Filter by package name")


class VulnerabilitySort(str, Enum):
    """The order of findings (#1424), highest or newest first. Ties go by the ones in brackets."""

    EPSS = "epss"  # (criticality, CVSS)
    CRITICALITY = "criticality"  # (EPSS, CVSS)
    CVSS = "cvss"  # (EPSS, criticality)
    DETECTED_AT = "detected_at"


class VulnerabilitySearchItem(BaseModel):
    """One finding: a CVE in a package on an agent. With ``group_by=cve``, one CVE: its finding on the
    most critical host, with ``hosts``, ``hosts_by_criticality`` and its newest ``detected_at``."""

    cve_id: str
    severity: str
    title: str
    agent_id: Optional[str] = None
    agent_name: str
    customer_code: Optional[str] = None
    criticality: Optional[str] = Field(None, description="The agent's criticality; null when nobody has set it")
    hosts: Optional[int] = None
    hosts_by_criticality: Optional[Dict[str, int]] = Field(None, description="Hosts at each level, and not_set")
    references: Optional[str] = None
    detected_at: datetime
    published_at: Optional[datetime] = None
    base_score: Optional[float] = None
    package_name: Optional[str] = None
    package_version: Optional[str] = None
    package_architecture: Optional[str] = None
    epss_score: Optional[str] = None
    epss_percentile: Optional[str] = None


class VulnerabilityCounts(BaseModel):
    """What the search and its summary both answer: findings, or CVEs with ``group_by=cve``."""

    total_count: int = 0
    critical_count: int = 0
    high_count: int = 0
    medium_count: int = 0
    low_count: int = 0
    epss_enabled: bool = True
    epss_date: Optional[str] = Field(None, description="The day of the EPSS scores used; null while CoPilot has none")
    agents_without_criticality: int = Field(0, description="Agents the criticality filter left out because nobody has set theirs")
    success: bool = True
    message: str = ""


class VulnerabilitySearchResponse(VulnerabilityCounts):
    """Response schema for vulnerability search results with pagination"""

    vulnerabilities: List[VulnerabilitySearchItem] = []
    page: int
    page_size: int
    total_pages: int = 0
    has_next: bool = False
    has_previous: bool = False
    filters_applied: dict = {}


class VulnerabilityTopPackage(BaseModel):
    """A package by the highest EPSS score among its CVEs"""

    package_name: str
    epss_score: str
    base_score: Optional[float] = None
    findings: int
    agents: int
    critical_count: int
    high_count: int


class VulnerabilitySummaryResponse(VulnerabilityCounts):
    """The numbers over everything the filters match"""

    cves: int = 0
    agents: int = 0
    packages: int = 0
    customers: int = 0
    top_packages: List[VulnerabilityTopPackage] = []


class VulnerabilityReportGenerateRequest(BaseModel):
    customer_code: str
    report_name: Optional[str] = None  # Auto-generate if not provided
    agent_name: Optional[str] = None
    severity: Optional[str] = None
    cve_id: Optional[str] = None
    package_name: Optional[str] = None
    criticality: Optional[List[str]] = None  # Low, Medium, High, Critical, or not_set for none
    tags: Optional[List[str]] = None  # every one of them: key or key=value, added by a person or automatic
    epss_min: Optional[float] = Field(None, ge=0, le=1, allow_inf_nan=False)
    sort_by: VulnerabilitySort = VulnerabilitySort.DETECTED_AT
    include_epss: bool = False
    # A Tags column, last (#1434). Off unless asked for: tags are the SOC's, which the Customer Portal never
    # shows, and a report may be handed to the customer.
    include_tags: bool = False

    @field_validator("criticality")
    @classmethod
    def _known_levels(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        return requested_levels(value) or None

    @field_validator("tags")
    @classmethod
    def _tag_filters(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        return tag_filters(value) or None


class VulnerabilityReportResponse(BaseModel):
    id: int
    report_name: str
    customer_code: str
    file_name: str
    file_size: int
    generated_at: datetime
    generated_by: int
    total_vulnerabilities: int
    critical_count: int
    high_count: int
    medium_count: int
    low_count: int
    filters_applied: Dict[str, Any]
    status: str
    error_message: Optional[str] = None
    download_url: Optional[str] = None


class VulnerabilityReportListResponse(BaseModel):
    reports: List[VulnerabilityReportResponse]
    total_count: int
    success: bool
    message: str


class VulnerabilityReportGenerateResponse(BaseModel):
    success: bool
    message: str
    report: Optional[VulnerabilityReportResponse] = None
    error: Optional[str] = None
