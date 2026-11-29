import re
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from pydantic import BaseModel
from pydantic import Field
from pydantic import field_validator
from pydantic import model_validator

#: A host name or IPv4 address, nothing else: GravityZone is told to push to
#: ``https://<WEBSERVER_HOSTNAME>:<WEBSERVER_PORT>/api``, so a scheme, port or path typed into the
#: host name would build a URL GravityZone can never reach.
HOSTNAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,251}[A-Za-z0-9])?")


class ProvisionBitdefenderRequest(BaseModel):
    customer_code: str = Field(
        ...,
        description="The customer code.",
        examples=["00001"],
    )
    integration_name: str = Field(
        "Bitdefender",
        description="The integration name.",
        examples=["BitDefender"],
    )
    hot_data_retention: Optional[int] = Field(
        30,
        examples=[30],
        description="Number of days to retain hot data",
    )
    index_replicas: Optional[int] = Field(
        0,
        examples=[1],
        description="Number of replicas for the customer's Graylog instance",
    )

    # ensure the `integration_name` is always set to "Bitdefender"
    @model_validator(mode="before")
    @classmethod
    def set_integration_name(cls, values: Dict[str, Any]) -> Dict[str, Any]:
        values["integration_name"] = "BitDefender"
        return values


class ProvisionBitdefenderResponse(BaseModel):
    success: bool
    message: str
    compose_file: Optional[str] = Field(
        None,
        description="The connector's docker compose file on the CoPilot host: start it before sending the push settings.",
    )
    receiver_url: Optional[str] = Field(
        None,
        description="Where GravityZone will push events: the connector, as GravityZone must reach it.",
    )
    warnings: List[str] = Field(default_factory=list, description="Steps that did not complete and need a hand.")


class BitdefenderPushSettingsRequest(BaseModel):
    customer_code: str = Field(..., description="The customer code.", examples=["00001"])


class BitdefenderPushSettingsResponse(BaseModel):
    success: bool
    message: str
    receiver_url: str = Field(..., description="The URL GravityZone now pushes events to.")


class ProvisionBitdefenderAuthKeys(BaseModel):
    BASIC_AUTH_USERNAME: str = Field(
        ...,
        description="The basic auth username.",
        examples=["admin"],
    )
    BASIC_AUTH_PASSWORD: str = Field(
        ...,
        description="The basic auth password.",
        examples=["password"],
    )
    WEBSERVER_HOSTNAME: str = Field(
        ...,
        description="The webserver hostname.",
        examples=["firehose.socfortress.co"],
    )
    WEBSERVER_PORT: str = Field(
        ...,
        description="The webserver port.",
        examples=["3200"],
    )
    GRAYLOG_PORT: str = Field(
        ...,
        description="The Graylog port.",
        examples=["10514"],
    )
    API_KEY: str = Field(
        ...,
        description="The API key.",
        examples=["api_key"],
    )

    @field_validator("WEBSERVER_HOSTNAME")
    @classmethod
    def _hostname(cls, value: str) -> str:
        value = value.strip()
        if not HOSTNAME.fullmatch(value):
            raise ValueError("must be a host name or IP address only, without https://, a port or a path")
        return value

    @field_validator("WEBSERVER_PORT", "GRAYLOG_PORT")
    @classmethod
    def _port(cls, value: str) -> str:
        value = value.strip()
        if not value.isascii() or not value.isdigit() or not 1 <= int(value) <= 65535:
            raise ValueError("must be a port number from 1 to 65535")
        return str(int(value))


class BitdefenderCustomerDetails(BaseModel):
    customer_name: str = Field(
        ...,
        description="The customer name.",
        examples=["Customer 1"],
    )
    customer_code: str = Field(
        ...,
        description="The customer code.",
        examples=["00002"],
    )
    protocal_type: str = Field(
        ...,
        description="The protocal type.",
        examples=["TCP"],
    )
    syslog_port: int = Field(
        ...,
        description="The syslog port.",
        examples=[514],
    )
    hot_data_retention: int = Field(
        ...,
        examples=[30],
        description="Number of days to retain hot data",
    )
    index_replicas: int = Field(
        ...,
        examples=[1],
        description="Number of replicas for the customer's Graylog instance",
    )
