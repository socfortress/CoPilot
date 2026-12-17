from enum import Enum
from typing import List
from typing import Optional

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field

from app.active_response.schema.sysmon_health import SysmonHealthApplyResult


class SysmonConfigDataStoreCreation(BaseModel):
    customer_code: str
    content_type: str = "application/xml"
    bucket_name: str = "sysmon-configs"


class SysmonConfigUploadResponse(BaseModel):
    success: bool
    message: str
    customer_code: str
    filename: str
    overwritten: bool


class SysmonConfigListResponse(BaseModel):
    success: bool
    message: str
    customer_codes: List[str]


class SysmonConfigContentResponse(BaseModel):
    success: bool
    message: str
    customer_code: str
    config_content: str


class SysmonConfigDeploymentResult(BaseModel):
    success: bool
    message: str
    customer_code: str
    worker_success: bool = False
    worker_message: Optional[str] = None
    error_detail: Optional[str] = None
    sysmon_health: Optional[SysmonHealthApplyResult] = Field(
        None,
        description="The Sysmon health apply run after a successful deploy (admins only), which enables the sysmon-reload wodle.",
    )
    sysmon_health_warning: Optional[str] = Field(
        None,
        description="Set when the endpoints will not (or may not) apply the deployed config yet, and why.",
    )


class InstallDirSource(str, Enum):
    """Where a customer's install folder comes from (app/active_response/services/sysmon_install_dir.py)."""

    CUSTOMER = "customer"  # the customer's own, set on the Sysmon Config page
    DEPLOYMENT = "deployment"  # this CoPilot's: SYSMON_INSTALL_DIR_NAME
    CUSTOMER_CODE = "customer_code"  # neither is set: the customer code


class SysmonDefaultConfigResponse(BaseModel):
    success: bool
    message: str
    present: bool = Field(..., description="Whether this CoPilot has a default Sysmon config.")
    config_content: Optional[str] = Field(None, description="The default, rendered for rendered_for when a customer code was given.")
    rendered_for: Optional[str] = Field(
        None,
        description=(
            "The customer the default was rendered for: each __INSTALLDIRNAME__ placeholder was replaced with install_dir. "
            "Unset when no customer code was given, when the default has no placeholder (it comes back as stored), or when "
            "the customer has no usable install folder (the placeholders stay in)."
        ),
    )
    install_dir: Optional[str] = Field(None, description="The install folder that replaced each placeholder. Set with rendered_for.")
    install_dir_source: Optional[InstallDirSource] = Field(None, description="Where install_dir comes from. Set with rendered_for.")
    install_dir_warnings: List[str] = Field(
        default_factory=list,
        description="Install folders that are set but were ignored, because they are no folder name the installer accepts.",
    )
    placeholders: int = Field(
        0,
        description="How many times __INSTALLDIRNAME__ occurs in the stored default. Each was replaced when rendered_for is set.",
    )


class SysmonDefaultConfigSaveRequest(BaseModel):
    config_content: str
    customer_code: Optional[str] = Field(
        None,
        description=(
            "The customer the content was rendered for. Without install_dir, the paths of the install folder named after its "
            "code are turned back into __INSTALLDIRNAME__."
        ),
    )
    install_dir: Optional[str] = Field(
        None,
        description=(
            "The install folder the content was rendered with (install_dir of GET /default-config): its "
            "\\Program Files\\<install_dir>\\ paths are turned back into __INSTALLDIRNAME__."
        ),
    )


class SysmonDefaultConfigSaveResponse(BaseModel):
    success: bool
    message: str
    placeholders: int = Field(..., description="How many times __INSTALLDIRNAME__ occurs in what was saved.")
    restored: int = Field(..., description="How many of the customer's install-folder paths were turned back into the placeholder.")


class SysmonInstallDir(BaseModel):
    """The install folder __INSTALLDIRNAME__ stands for in one customer's paths, and where it comes from."""

    customer_code: str
    install_dir: Optional[str] = Field(
        None,
        description="The folder each __INSTALLDIRNAME__ placeholder is filled with for this customer. Unset: none is usable.",
    )
    source: Optional[InstallDirSource] = Field(None, description="Where install_dir comes from.")
    customer_value: Optional[str] = Field(None, description="The customer's own install folder, as stored. Unset: it has none.")
    deployment_value: Optional[str] = Field(
        None,
        description="This CoPilot's install folder (SYSMON_INSTALL_DIR_NAME), when set and usable.",
    )
    warnings: List[str] = Field(
        default_factory=list,
        description="Install folders that are set but ignored, because they are no folder name the installer accepts.",
    )


class SysmonInstallDirResponse(BaseModel):
    success: bool
    message: str
    install_dir: SysmonInstallDir
    changed: bool = Field(False, description="Whether this request changed the customer's own install folder.")


class SysmonInstallDirUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    install_dir_name: Optional[str] = Field(
        ...,
        description=(
            "The customer's own install folder: letters, digits, '.', '_' and '-', at most 64 characters, not only dots. "
            "null or an empty string: none (this CoPilot's install folder, else the customer code)."
        ),
    )
