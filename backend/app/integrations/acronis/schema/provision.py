from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from pydantic import BaseModel
from pydantic import Field
from pydantic import model_validator


class ProvisionAcronisRequest(BaseModel):
    customer_code: str = Field(..., description="The customer code.", examples=["00002"])
    time_interval: int = Field(5, ge=1, le=1440, description="Minutes between collections.", examples=[5])
    integration_name: str = Field("Acronis", description="The integration name.", examples=["Acronis"])

    # The integration is always Acronis, whatever the body says.
    @model_validator(mode="before")
    @classmethod
    def set_integration_name(cls, values: Dict[str, Any]) -> Dict[str, Any]:
        if isinstance(values, dict):
            values["integration_name"] = "Acronis"
        return values


class ProvisionAcronisResponse(BaseModel):
    success: bool
    message: str


class StreamRule(BaseModel):
    field: str
    type: int
    inverted: bool
    value: str


class AcronisEventStream(BaseModel):
    title: str = Field(..., description="Title of the stream")
    description: str = Field(..., description="Description of the stream")
    index_set_id: str = Field(..., description="ID of the associated index set")
    rules: List[StreamRule] = Field(..., description="List of rules for the stream")
    matching_type: str = Field(..., description="Matching type for the rules")
    remove_matches_from_default_stream: bool = Field(..., description="Whether to remove matches from the default stream")
    content_pack: Optional[str] = Field(None, description="Associated content pack, if any")
