from datetime import datetime
from typing import List
from typing import Optional

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class CustomerRequestBody(BaseModel):
    customer_code: str = Field(..., description="Unique code for the customer")
    customer_name: str = Field(..., description="Name of the customer")
    contact_last_name: str = Field(..., description="Last name of the contact person")
    contact_first_name: str = Field(..., description="First name of the contact person")

    parent_customer_code: Optional[str] = Field(
        None,
        description="Code for the parent customer",
    )
    phone: Optional[str] = Field(None, description="Phone number")
    address_line1: Optional[str] = Field(None, description="First line of the address")
    address_line2: Optional[str] = Field(None, description="Second line of the address")
    city: Optional[str] = Field(None, description="City")
    state: Optional[str] = Field(None, description="State")
    postal_code: Optional[str] = Field(None, description="Postal Code")
    country: Optional[str] = Field(None, description="Country")
    customer_type: Optional[str] = Field(None, description="Type of the customer")
    logo_file: Optional[str] = Field(None, description="Logo file for the customer")
    is_provisioned: Optional[bool] = Field(None, description="Whether the customer has been provisioned")
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "customer_code": "CUST123",
                "customer_name": "Sample Customer",
                "contact_last_name": "Doe",
                "contact_first_name": "John",
                "phone": "123-456-7890",
                "address_line1": "123 Main St",
                "address_line2": "Apt 4",
                "city": "Anytown",
                "state": "CA",
                "postal_code": "12345",
                "country": "USA",
                "customer_type": "Enterprise",
                "logo_file": "logo.png",
                "is_provisioned": True,
            },
        },
    )


class CustomerOut(BaseModel):
    """A customer as the API returns it.

    ``CustomerRequestBody`` is what creating or updating a customer must satisfy. A
    response has to show whatever the row holds: the contact names are nullable
    columns, and one row without them (manual SQL, an import, an older version) used
    to fail the validation of every list it appeared in.
    """

    customer_code: str
    customer_name: str
    contact_last_name: Optional[str] = None
    contact_first_name: Optional[str] = None
    parent_customer_code: Optional[str] = None
    phone: Optional[str] = None
    address_line1: Optional[str] = None
    address_line2: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    postal_code: Optional[str] = None
    country: Optional[str] = None
    customer_type: Optional[str] = None
    logo_file: Optional[str] = None
    is_provisioned: Optional[bool] = None
    model_config = ConfigDict(from_attributes=True)


class CustomerResponse(BaseModel):
    customer: Optional[CustomerOut] = None
    success: bool
    message: str


class CustomersResponse(BaseModel):
    customers: list[CustomerOut]
    success: bool
    message: str


############# Customer Meta
class CustomerMetaRequestBody(BaseModel):
    customer_meta_graylog_index: str = Field(
        ...,
        description="Graylog index for the customer",
    )
    customer_meta_graylog_stream: str = Field(
        ...,
        description="Graylog stream for the customer",
    )
    customer_meta_grafana_org_id: str = Field(
        ...,
        description="Grafana organization for the customer",
    )
    customer_meta_wazuh_group: str = Field(
        ...,
        description="Wazuh group for the customer",
    )
    customer_meta_index_retention: str = Field(
        ...,
        description="Index retention for the customer",
    )
    customer_meta_wazuh_registration_port: str = Field(
        ...,
        description="Wazuh registration port for the customer",
    )
    customer_meta_wazuh_log_ingestion_port: str = Field(
        ...,
        description="Wazuh log ingestion port for the customer",
    )
    customer_meta_wazuh_api_port: str = Field(
        ...,
        description="Wazuh API port for the customer",
    )
    customer_meta_wazuh_auth_password: str = Field(
        ...,
        description="Wazuh auth password for the customer",
    )
    customer_meta_portainer_stack_id: Optional[int] = Field(
        None,
        description="Portainer stack ID for the customer",
    )
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "customer_meta_graylog_index": "graylog_index",
                "customer_meta_graylog_stream": "graylog_stream",
                "customer_meta_grafana_org_id": "grafana_org",
                "customer_meta_wazuh_group": "wazuh_group",
                "customer_meta_index_retention": "30D",
                "customer_meta_wazuh_registration_port": "1514",
                "customer_meta_wazuh_log_ingestion_port": "1515",
                "customer_meta_wazuh_auth_password": "wazuh_password",
            },
        },
    )


class CustomerMetaOut(BaseModel):
    """Customer meta as the API returns it: the columns that are nullable in the table are optional here."""

    customer_meta_graylog_index: str
    customer_meta_graylog_stream: str
    customer_meta_grafana_org_id: str
    customer_meta_wazuh_group: str
    customer_meta_index_retention: Optional[str] = None
    customer_meta_wazuh_registration_port: Optional[str] = None
    customer_meta_wazuh_log_ingestion_port: Optional[str] = None
    customer_meta_wazuh_api_port: Optional[str] = None
    customer_meta_wazuh_auth_password: Optional[str] = None
    customer_meta_portainer_stack_id: Optional[int] = None
    model_config = ConfigDict(from_attributes=True)


class CustomerMetaResponse(BaseModel):
    customer_meta: Optional[CustomerMetaOut] = None
    success: bool
    message: str


############# Customer Full Response
class CustomerFullResponse(BaseModel):
    customer: Optional[CustomerOut] = None
    customer_meta: Optional[CustomerMetaOut] = None
    success: bool
    message: str


############# Agent Model #############
class AgentModel(BaseModel):
    id: Optional[int] = None
    os: Optional[str] = None
    label: Optional[str] = None
    wazuh_last_seen: Optional[datetime] = None
    velociraptor_last_seen: Optional[datetime] = None
    velociraptor_agent_version: Optional[str] = None
    ip_address: Optional[str] = None
    agent_id: Optional[str] = None
    hostname: Optional[str] = None
    critical_asset: Optional[bool] = None
    # Low, Medium, High or Critical; None for Not set (#1410). critical_asset stays beside it.
    criticality: Optional[str] = None
    velociraptor_id: Optional[str] = None
    wazuh_agent_version: Optional[str] = None
    customer_code: Optional[str] = None
    # Both fields mirror columns on `Agents` and drive UI badges (ONLINE/OFFLINE, Quarantined).
    # Omitting them made every agent in the customer Agents tab render as OFFLINE because the
    # frontend compares an undefined `wazuh_agent_status` against "active" (issue #956).
    wazuh_agent_status: Optional[str] = None
    quarantined: Optional[bool] = None
    model_config = ConfigDict(from_attributes=True)


class AgentsResponse(BaseModel):
    agents: Optional[List[AgentModel]] = Field([], description="List of agents")
    success: bool
    message: str


class DeleteCustomerResponse(BaseModel):
    """
    Response model for customer deletion.
    """

    success: bool
    message: str
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "success": True,
                "message": "Customer 'customer_code' deleted successfully",
            },
        },
    )
