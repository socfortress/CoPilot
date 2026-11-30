from typing import List
from typing import Optional

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import field_serializer
from pydantic import field_validator


class AuthKey(BaseModel):
    auth_key_name: str


class IntegrationWithAuthKeys(BaseModel):
    id: int
    integration_name: str
    description: str
    integration_details: str
    auth_keys: List[AuthKey]


class AvailableIntegrationsResponse(BaseModel):
    available_integrations: List[IntegrationWithAuthKeys]
    message: str
    success: bool


class AvailableIntegrationDetailResponse(BaseModel):
    available_integration: IntegrationWithAuthKeys
    message: str
    success: bool


class CreateIntegrationService(BaseModel):
    auth_type: str = Field(
        ...,
        description="The authentication type.",
        examples=["OAuth"],
    )
    config_key: str = Field(
        ...,
        description="The configuration key.",
        examples=["endpoint"],
    )
    config_value: str = Field(
        ...,
        description="The configuration value.",
        examples=["https://api.mimecast.com"],
    )


class CreateIntegrationAuthKeys(BaseModel):
    auth_key_name: str = Field(
        ...,
        description="The auth key.",
        examples=["username"],
    )
    auth_value: str = Field(
        ...,
        description="The auth value.",
        examples=["test-user"],
    )


class CustomerIntegrationCreate(BaseModel):
    customer_code: str = Field(
        ...,
        description="The customer code.",
        examples=["00002"],
    )
    customer_name: str = Field(
        ...,
        description="The customer name.",
        examples=["SOCFortress"],
    )
    integration_name: str = Field(
        ...,
        description="The integration name.",
        examples=["Mimecast"],
    )
    instance_name: Optional[str] = Field(
        None,
        description=(
            "Optional label distinguishing this configuration from other configurations of the same "
            "integration for the same customer (e.g. one per Microsoft 365 tenant). Leave unset for "
            "the customer's single/default instance."
        ),
        examples=["company.onmicrosoft.com"],
    )
    integration_config: CreateIntegrationService = Field(
        ...,
        description="The integration service.",
    )
    # integration_auth_key: CreateIntegrationAuthKeys = Field(
    #     ...,
    #     description="The integration metadata.",
    # )
    integration_auth_keys: List[CreateIntegrationAuthKeys] = Field(
        ...,
        description="The integration auth keys.",
    )


class CustomerIntegrationCreateResponse(BaseModel):
    message: str = Field(
        ...,
        description="The message.",
    )
    success: bool = Field(
        ...,
        description="The success status.",
    )
    additional_info: Optional[str] = Field(
        None,
        description="The additional information of manaul steps that need to be performed for the integration.",
    )


class CustomerIntegrationDeleteResponse(BaseModel):
    message: str = Field(
        ...,
        description="The message.",
    )
    success: bool = Field(
        ...,
        description="The success status.",
    )
    additional_info: Optional[str] = Field(
        None,
        description="The additional information of manaul steps that need to be performed for the integration.",
    )


# class IntegrationConfig(BaseModel):
#     config_id: int
#     config_value: str
#     config_key: str

# class IntegrationService(BaseModel):
#     auth_type: str
#     service_name: str
#     id: int

# class IntegrationSubscription(BaseModel):
#     id: int
#     customer_id: int
#     integration_service_id: int
#     integration_service: IntegrationService
#     integration_config: IntegrationConfig

# class CustomerIntegrations(BaseModel):
#     customer_code: str
#     id: int
#     customer_name: str
#     integration_subscriptions: List[IntegrationSubscription]

# class CustomerIntegrationsResponse(BaseModel):
#     available_integrations: List[CustomerIntegrations]
#     message: str
#     success: bool


# Auth key values are write-only: API responses carry `REDACTED_AUTH_VALUE` in place of the stored
# value, and an update that sends that placeholder (or nothing) back keeps it. Only the keys below are
# read back. Each names a tenant, account, application, host, port, URL, bucket, user or setting, and
# none authenticates on its own. Everything else is treated as a credential, a key added to the
# catalogue later included: a client secret, an API key or secret, a token, a password, the MDR
# collector UUID (the MDR server authenticates by it). GHSA-5pm9-cx3w-r93c.
# Mirrored by READABLE_AUTH_KEYS in frontend/src/components/customers/integrations/utils.ts.
READABLE_AUTH_KEYS = frozenset(
    {
        # Office365, Defender for Endpoint, Crowdstrike
        "TENANT_ID",
        "CLIENT_ID",
        "API_TYPE",
        # Mimecast
        "APP_ID",
        "EMAIL_ADDRESS",
        # SAP SIEM
        "API_DOMAIN",
        # CarbonBlack
        "API_URL",
        "API_ID",
        "ORGANIZATION_KEY",
        # Crowdstrike, Defender for Endpoint
        "BASE_URL",
        "SYSLOG_PORT",
        # DUO
        "API_HOSTNAME",
        # Darktrace
        "HOST",
        "PORT",
        # BitDefender
        "BASIC_AUTH_USERNAME",
        "WEBSERVER_HOSTNAME",
        "WEBSERVER_PORT",
        "GRAYLOG_PORT",
        # CATO
        "ACCOUNT_ID",
        "EVENT_TYPES",
        "EVENT_SUB_TYPES",
        # AWS
        "ACCESS_KEY_ID",
        "AWS_ACCOUNT_ID",
        "AWS_ACCOUNT_ALIAS",
        "AWS_ORGANIZATION_ID",
        "BUCKET_NAME",
        "SERVICES",
        "ONLY_LOGS_AFTER",
    },
)
REDACTED_AUTH_VALUE = "********"


def is_write_only_auth_key(auth_key_name: str) -> bool:
    """Whether an auth key's value is never read back through the API (see ``READABLE_AUTH_KEYS``)."""
    return auth_key_name not in READABLE_AUTH_KEYS


def is_unchanged_secret(auth_key_name: str, auth_value: Optional[str]) -> bool:
    """Whether an update leaves a write-only auth key as it is (blank, or the placeholder sent back)."""
    return is_write_only_auth_key(auth_key_name) and (auth_value or "").strip() in ("", REDACTED_AUTH_VALUE)


class IntegrationAuthKeys(BaseModel):
    id: int
    auth_key_name: str
    # Left out of `repr`, so a model that ends up in a log line doesn't carry the credential with it.
    auth_value: str = Field(repr=False)
    subscription_id: int

    model_config = ConfigDict(from_attributes=True)

    # Applied when the model is serialized (a response, `model_dump`): code that reads `auth_value`
    # off the model (the provisioning routes) still gets the real value.
    @field_serializer("auth_value")
    def redact_write_only_value(self, auth_value: str) -> str:
        if is_write_only_auth_key(self.auth_key_name) and auth_value:
            return REDACTED_AUTH_VALUE
        return auth_value


class IntegrationService(BaseModel):
    auth_type: str
    service_name: str
    id: int

    model_config = ConfigDict(from_attributes=True)


class IntegrationSubscription(BaseModel):
    id: int
    customer_id: int
    integration_service_id: int
    integration_service: IntegrationService
    integration_auth_keys: List[IntegrationAuthKeys]  # Changed from IntegrationConfig

    model_config = ConfigDict(from_attributes=True)


class CustomerIntegrations(BaseModel):
    customer_code: str
    id: int
    customer_name: str
    integration_subscriptions: List[IntegrationSubscription]
    integration_service_id: Optional[int] = Field(
        None,
        description="The integration service id.",
        examples=[1],
    )
    integration_service_name: Optional[str] = Field(
        ...,
        description="The integration service name.",
        examples=["Mimecast"],
    )
    instance_name: Optional[str] = Field(
        None,
        description="The instance label, when the customer has more than one configuration of this integration.",
        examples=["company.onmicrosoft.com"],
    )
    deployed: Optional[bool] = Field(
        None,
        description="The deployment status.",
        examples=[True],
    )

    model_config = ConfigDict(from_attributes=True)


class CustomerIntegrationsResponse(BaseModel):
    available_integrations: List[CustomerIntegrations]
    message: str
    success: bool


class DeleteCustomerIntegration(BaseModel):
    customer_code: str = Field(
        ...,
        description="The customer code.",
        examples=["00002"],
    )
    integration_name: str = Field(
        ...,
        description="The integration name.",
        examples=["Mimecast"],
    )
    instance_name: Optional[str] = Field(
        None,
        description=(
            "Which instance to delete when the customer has several configurations of this integration. "
            "May be omitted when there is exactly one."
        ),
        examples=["company.onmicrosoft.com"],
    )


class UpdateCustomerIntegration(BaseModel):
    integration_name: str = Field(
        ...,
        description="The integration name.",
        examples=["Mimecast"],
    )
    instance_name: Optional[str] = Field(
        None,
        description=(
            "Which instance to update when the customer has several configurations of this integration. "
            "May be omitted when there is exactly one."
        ),
        examples=["company.onmicrosoft.com"],
    )
    integration_auth_keys: List[CreateIntegrationAuthKeys] = Field(
        ...,
        description="The integration auth keys.",
    )


class CustomerIntegrationsMetaSchema(BaseModel):
    id: Optional[int] = None
    customer_code: str
    integration_name: str
    instance_name: Optional[str] = None
    graylog_input_id: Optional[str] = None
    graylog_index_id: str
    graylog_stream_id: str
    grafana_org_id: str
    grafana_dashboard_folder_id: str
    grafana_datasource_uid: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)

    @field_validator(
        "graylog_input_id",
        "graylog_index_id",
        "graylog_stream_id",
        "grafana_org_id",
        "grafana_dashboard_folder_id",
        "grafana_datasource_uid",
        mode="before",
    )
    @classmethod
    def coerce_external_ids_to_str(cls, value):
        """Grafana and Graylog hand back numeric IDs; these columns are varchars.

        Provisioning flows pass the raw Grafana folder ID (an `int`) straight through.
        Pydantic v1 coerced that to a string silently, v2 raises `string_type`, which
        blew up *after* the infrastructure had already been provisioned and left the
        integration deployed with no metadata row. Normalize here rather than at every
        provisioning call site.
        """
        if isinstance(value, int) and not isinstance(value, bool):
            return str(value)
        return value


class CustomerIntegrationsMetaResponse(BaseModel):
    message: str
    success: bool
    customer_integrations_meta: Optional[List[CustomerIntegrationsMetaSchema]] = Field(
        None,
        description="The customer integrations metadata.",
    )


class CustomerByAuthKeyResponse(BaseModel):
    """
    Response model for the get_customer_by_auth_key endpoint.
    """

    customer_code: str
    customer_name: str
    integration_name: str
    auth_key_name: str
    success: bool = True
    message: str = "Customer found successfully."


class UpdateMetaAutoRequest(BaseModel):
    customer_code: str = Field(..., description="Customer code identifier")
    integration_name: str = Field(..., description="Integration or network connector name")
    instance_name: Optional[str] = Field(None, description="Instance label, for multi-instance integrations")
    graylog_input_id: Optional[str] = Field(None, description="Graylog input ID")
    graylog_index_id: Optional[str] = Field(None, description="Graylog index ID")
    graylog_stream_id: Optional[str] = Field(None, description="Graylog stream ID")
    graylog_pipeline_id: Optional[str] = Field(None, description="Graylog pipeline ID (network connectors only)")
    graylog_content_pack_input_id: Optional[str] = Field(None, description="Graylog content pack input ID (network connectors only)")
    graylog_content_pack_stream_id: Optional[str] = Field(None, description="Graylog content pack stream ID (network connectors only)")
    grafana_org_id: Optional[str] = Field(None, description="Grafana organization ID")
    grafana_dashboard_folder_id: Optional[str] = Field(None, description="Grafana dashboard folder ID")
    grafana_datasource_uid: Optional[str] = Field(None, description="Grafana datasource UID (network connectors only)")


class UpdateMetaResponse(BaseModel):
    success: bool
    message: str
