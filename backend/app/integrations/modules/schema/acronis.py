from typing import Optional
from urllib.parse import urlsplit

from pydantic import BaseModel
from pydantic import ConfigDict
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

    @field_validator("time_range")
    @classmethod
    def at_most_a_day(cls, value: str) -> str:
        # The module refuses more than a day too, but only after the request is sent.
        minutes = int(value[1:-1]) * (60 if value.endswith("h") else 1)
        if not 0 < minutes <= 24 * 60:
            raise ValueError("time_range must be between one minute and 24 hours")
        return value


class AcronisAuthKeys(BaseModel):
    """The customer's Acronis API client, as stored in the integration's auth keys."""

    # A validation error would otherwise quote the input, and pydantic shortens it by its middle:
    # the end of CLIENT_SECRET would reach the log and the caller.
    model_config = ConfigDict(hide_input_in_errors=True)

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
    body with the real values and must never be logged. Validation errors never quote the input.
    """

    model_config = ConfigDict(hide_input_in_errors=True)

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
