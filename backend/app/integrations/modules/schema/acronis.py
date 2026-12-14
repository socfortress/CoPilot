from typing import Optional
from urllib.parse import urlsplit

from pydantic import BaseModel
from pydantic import Field
from pydantic import SecretStr
from pydantic import field_validator


class InvokeAcronisRequest(BaseModel):
    customer_code: str = Field(..., description="The customer code.", examples=["00002"])
    integration_name: str = Field("Acronis", description="The integration name.", examples=["Acronis"])
    time_range: str = Field(
        "-1440m",
        description="How far back to read: -<n>m or -<n>h, at most 24 hours.",
        pattern=r"^-[0-9]{1,4}[mh]$",
        examples=["-15m"],
    )


class AcronisAuthKeys(BaseModel):
    """The customer's Acronis API client, as stored in the integration's auth keys."""

    BASE_URL: str = Field(..., description="The customer's Acronis data center.", examples=["https://us5-cloud.acronis.com"])
    CLIENT_ID: str = Field(..., min_length=1, description="The API client id.")
    CLIENT_SECRET: SecretStr = Field(..., description="The API client secret.")

    @field_validator("BASE_URL")
    @classmethod
    def https_host_only(cls, value: str) -> str:
        # The client secret is sent to this address: an https host and nothing else. The message
        # never repeats the value.
        parts = urlsplit(value.strip())
        try:
            port = parts.port
        except ValueError:
            port = -1
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or port is not None
            or parts.path not in ("", "/")
            or parts.query
            or parts.fragment
        ):
            raise ValueError("must be the Acronis data center as https://<host>")
        return f"https://{parts.hostname}"


class InvokeAcronisResponse(BaseModel):
    success: bool = Field(..., description="The success status.", examples=[True])
    message: str = Field(..., description="The message.", examples=["Acronis events collected successfully."])
    incidents: Optional[int] = Field(None, description="EDR incidents shipped.")
    detections: Optional[int] = Field(None, description="EDR detections shipped.")
    alerts: Optional[int] = Field(None, description="Alerts shipped.")


class CollectAcronis(BaseModel):
    """The payload posted to the copilot-acronis-module container.

    The credentials are `SecretStr`, so logging the payload masks them. `to_wire()` builds the JSON
    body with the real values and must never be logged.
    """

    integration: str = Field("acronis", pattern=r"^acronis$")
    customer_code: str
    graylog_host: str
    graylog_port: str
    wazuh_indexer_host: str
    wazuh_indexer_username: str
    wazuh_indexer_password: SecretStr
    base_url: str
    client_id: str
    client_secret: SecretStr
    time_range: str

    def to_wire(self) -> dict:
        payload = self.model_dump()
        for field in ("wazuh_indexer_password", "client_secret"):
            payload[field] = getattr(self, field).get_secret_value()
        return payload
