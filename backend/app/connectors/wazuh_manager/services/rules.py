from dataclasses import dataclass
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple
from typing import Union

import httpx

# import pcre2
import xmltodict
from fastapi import HTTPException
from loguru import logger

from app.connectors.wazuh_manager.schema.rules import RuleDisable
from app.connectors.wazuh_manager.schema.rules import RuleDisableResponse
from app.connectors.wazuh_manager.schema.rules import RuleEnable
from app.connectors.wazuh_manager.schema.rules import RuleEnableResponse
from app.connectors.wazuh_manager.schema.rules import RuleExcludeRequest
from app.connectors.wazuh_manager.schema.rules import RuleExcludeResponse
from app.connectors.wazuh_manager.schema.rules import WazuhRuleFileContentResponse
from app.connectors.wazuh_manager.schema.rules import WazuhRuleFilesResponse
from app.connectors.wazuh_manager.schema.rules import WazuhRuleFileUploadResponse
from app.connectors.wazuh_manager.schema.rules import WazuhRulesResponse
from app.connectors.wazuh_manager.utils.universal import restart_wazuh_manager_service
from app.connectors.wazuh_manager.utils.universal import send_get_request
from app.connectors.wazuh_manager.utils.universal import send_put_request


async def get_wazuh_rules(**params) -> WazuhRulesResponse:
    """
    Fetch Wazuh rules from the Wazuh Manager API.

    Args:
        **params: All query parameters passed directly to the API

    Returns:
        WazuhRulesResponse: Structured response with rules data
    """
    # Filter out None values
    clean_params = {k: v for k, v in params.items() if v is not None}

    # Handle list parameters
    if "rule_ids" in clean_params and isinstance(clean_params["rule_ids"], list):
        clean_params["rule_ids"] = ",".join(map(str, clean_params["rule_ids"]))
    if "select" in clean_params and isinstance(clean_params["select"], list):
        clean_params["select"] = ",".join(clean_params["select"])
    if "filename" in clean_params and isinstance(clean_params["filename"], list):
        clean_params["filename"] = ",".join(clean_params["filename"])

    try:
        response = await send_get_request(endpoint="/rules", params=clean_params)

        if not response.get("success"):
            raise HTTPException(status_code=500, detail="Failed to fetch rules from Wazuh API")

        # Extract data from nested response structure
        wazuh_data = response.get("data", {}).get("data", {})
        rules = wazuh_data.get("affected_items", [])
        total_items = wazuh_data.get("total_affected_items", len(rules))

        logger.info(f"Retrieved {len(rules)} of {total_items} Wazuh rules")

        return WazuhRulesResponse(
            success=True,
            message=f"Successfully retrieved {len(rules)} rules",
            results=rules,
            total_items=total_items,
        )

    except Exception as e:
        logger.error(f"Error fetching Wazuh rules: {e}")
        raise HTTPException(status_code=500, detail=f"Error fetching rules: {str(e)}")


async def get_wazuh_rule_files(**params) -> WazuhRuleFilesResponse:
    """
    Fetch Wazuh rule files from the Wazuh Manager API.

    Args:
        **params: All query parameters passed directly to the API

    Returns:
        WazuhRuleFilesResponse: Structured response with rule files data

    Raises:
        HTTPException: If there's an error fetching the rule files
    """
    # Filter out None values and prepare parameters
    clean_params = {k: v for k, v in params.items() if v is not None}

    # Handle list parameters that need to be joined as comma-separated strings
    if "filename" in clean_params and isinstance(clean_params["filename"], list):
        clean_params["filename"] = ",".join(clean_params["filename"])
    if "select" in clean_params and isinstance(clean_params["select"], list):
        clean_params["select"] = ",".join(clean_params["select"])

    logger.debug(f"Requesting Wazuh rule files with params: {clean_params}")

    try:
        response = await send_get_request(endpoint="/rules/files", params=clean_params)

        # Check if the API request was successful
        if not response.get("success"):
            error_detail = response.get("message", "Failed to fetch rule files from Wazuh API")
            logger.error(f"Wazuh API error: {error_detail}")
            raise HTTPException(status_code=500, detail=error_detail)

        # Extract data from nested response structure
        wazuh_data = response.get("data", {}).get("data", {})
        rule_files = wazuh_data.get("affected_items", [])
        total_items = wazuh_data.get("total_affected_items", len(rule_files))

        logger.info(f"Retrieved {len(rule_files)} of {total_items} Wazuh rule files")

        return WazuhRuleFilesResponse(
            success=True,
            message=f"Successfully retrieved {len(rule_files)} rule files",
            results=rule_files,
            total_items=total_items,
        )

    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
    except Exception as e:
        logger.error(f"Error fetching Wazuh rule files: {e}")
        raise HTTPException(status_code=500, detail=f"Error fetching rule files: {str(e)}")


async def get_wazuh_rule_file_content(filename: str, **params) -> WazuhRuleFileContentResponse:
    """
    Fetch the content of a specific Wazuh rule file from the Wazuh Manager API.

    Args:
        filename: The name of the rule file to fetch content for
        **params: All query parameters passed directly to the API

    Returns:
        WazuhRuleFileContentResponse: Structured response with rule file content

    Raises:
        HTTPException: If there's an error fetching the rule file content
    """
    # Filter out None values and prepare parameters
    clean_params = {k: v for k, v in params.items() if v is not None}

    # Check if raw content is requested
    is_raw = clean_params.get("raw", False)

    logger.debug(f"Requesting Wazuh rule file content for '{filename}' with params: {clean_params}")

    try:
        # Handle raw response differently
        if is_raw:
            # For raw requests, we need to use a modified approach
            # Use only the raw parameter to trigger the special handling in send_get_request
            raw_params = {"raw": True}
            response = await send_get_request(endpoint=f"/rules/files/{filename}", params=raw_params)

            # Check if the API request was successful
            if not response.get("success"):
                error_detail = response.get("message", f"Failed to fetch raw rule file content for {filename}")
                logger.error(f"Wazuh API error: {error_detail}")

                # Handle specific errors
                if "not found" in error_detail.lower():
                    raise HTTPException(status_code=404, detail=f"Rule file '{filename}' not found")
                else:
                    raise HTTPException(status_code=500, detail=error_detail)

            # For raw responses, the content is in response["data"]
            content = response.get("data", "")
            logger.info(f"Retrieved raw content for rule file '{filename}' ({len(content)} characters)")

            return WazuhRuleFileContentResponse(
                success=True,
                message=f"Successfully retrieved raw content for rule file '{filename}'",
                filename=filename,
                content=content,
                is_raw=True,
                total_items=None,
            )

        # Handle structured response (non-raw)
        response = await send_get_request(endpoint=f"/rules/files/{filename}", params=clean_params)

        # Check if the API request was successful
        if not response.get("success"):
            error_detail = response.get("message", f"Failed to fetch rule file content for {filename}")
            logger.error(f"Wazuh API error: {error_detail}")

            # Handle specific errors
            if "not found" in error_detail.lower():
                raise HTTPException(status_code=404, detail=f"Rule file '{filename}' not found")
            else:
                raise HTTPException(status_code=500, detail=error_detail)

        # Handle structured response
        wazuh_data = response.get("data", {}).get("data", {})
        affected_items = wazuh_data.get("affected_items", [])
        total_items = wazuh_data.get("total_affected_items", len(affected_items))

        if not affected_items:
            raise HTTPException(status_code=404, detail=f"No content found for rule file '{filename}'")

        # Extract the content from the first affected item
        content = affected_items[0] if affected_items else {}

        logger.info(f"Retrieved structured content for rule file '{filename}' with {total_items} affected items")

        return WazuhRuleFileContentResponse(
            success=True,
            message=f"Successfully retrieved content for rule file '{filename}'",
            filename=filename,
            content=content,
            is_raw=False,
            total_items=total_items,
        )

    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
    except Exception as e:
        logger.error(f"Error fetching Wazuh rule file content for '{filename}': {e}")
        raise HTTPException(status_code=500, detail=f"Error fetching rule file content: {str(e)}")


async def update_wazuh_rule_file(
    filename: str,
    file_content: bytes,
    pretty: Optional[bool] = False,
    wait_for_complete: Optional[bool] = False,
    overwrite: Optional[bool] = False,
    relative_dirname: Optional[str] = None,
) -> WazuhRuleFileUploadResponse:
    """
    Upload or update a Wazuh rule file.

    Args:
        filename: Name of the rule file
        file_content: Binary content of the rule file
        pretty: Show results in human-readable format
        wait_for_complete: Disable timeout response
        overwrite: Whether to overwrite the file if it exists
        relative_dirname: Relative directory name

    Returns:
        WazuhRuleFileUploadResponse: Response indicating success/failure

    Raises:
        HTTPException: If there's an error uploading the file
    """
    # Prepare parameters
    params = {}
    if pretty is not None:
        params["pretty"] = str(pretty).lower()
    if wait_for_complete is not None:
        params["wait_for_complete"] = str(wait_for_complete).lower()
    if overwrite is not None:
        params["overwrite"] = str(overwrite).lower()
    if relative_dirname is not None:
        params["relative_dirname"] = relative_dirname

    logger.info(f"Uploading/updating rule file: {filename}")
    logger.debug(f"Request params: {params}")

    try:
        # Send PUT request with binary data
        response = await send_put_request(
            endpoint=f"/rules/files/{filename}",
            data=file_content,
            params=params,
            binary_data=True,
            debug=True,
        )

        # Check if the API request was successful
        if not response.get("success"):
            error_detail = response.get("message", "Failed to upload rule file to Wazuh API")
            status_code = response.get("status_code", 500)
            logger.error(f"Wazuh API error: {error_detail}")
            raise HTTPException(status_code=status_code, detail=error_detail)

        # Extract data from response
        wazuh_data = response.get("data", {}).get("data", {})
        total_items = wazuh_data.get("total_affected_items", 1)

        logger.info(f"Successfully uploaded/updated rule file: {filename}")

        return WazuhRuleFileUploadResponse(
            success=True,
            message=f"Successfully uploaded/updated rule file: {filename}",
            filename=filename,
            details=wazuh_data,
            total_items=total_items,
        )

    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
    except Exception as e:
        logger.error(f"Error uploading rule file {filename}: {e}")
        raise HTTPException(status_code=500, detail=f"Error uploading rule file: {str(e)}")


# Wazuh's own rules live under ruleset/. Its API refuses to change them (error 1210), and a copy of one written
# elsewhere changes nothing while the built-in file is loaded: Wazuh keeps the first definition of a rule ID it loads, and
# it loads ruleset/rules first.
# So CoPilot disables only rules in custom rule files (#1462, checked on a Wazuh 4.14.7 manager).
BUILT_IN_DIR = "ruleset"


@dataclass(frozen=True)
class RuleLocation:
    """Where a rule is defined on the manager: its file, and that file's directory relative to Wazuh's (``etc/rules``)."""

    rule_id: str
    filename: str
    relative_dirname: str

    @property
    def path(self) -> str:
        return f"{self.relative_dirname}/{self.filename}"

    @property
    def built_in(self) -> bool:
        return self.relative_dirname.split("/")[0] == BUILT_IN_DIR


class BuiltInRuleError(HTTPException):
    """A rule of Wazuh's own ruleset: CoPilot refuses to disable it, and has nothing of its own to put back."""

    def __init__(self, location: RuleLocation):
        super().__init__(
            status_code=409,
            detail=(
                f"Rule {location.rule_id} is defined in a built-in rule file ({location.path}), and CoPilot disables only "
                "rules in custom rule files: Wazuh's API won't change a built-in file, and a copy of the rule elsewhere changes "
                'nothing while that file is loaded. To lower the rule, copy it into a file in etc/rules with overwrite="yes" '
                "and the new level."
            ),
        )


class RuleNotFoundError(HTTPException):
    """The manager lists no rule with this ID: nothing to disable, and nothing to put back."""

    def __init__(self, rule_id: str):
        super().__init__(
            status_code=404,
            detail=(
                f"Rule {rule_id} not found. Make sure the rule ID is correct within the Wazuh Manager. A rule file uploaded in "
                "the last 10 seconds isn't listed yet."
            ),
        )


def _affected_items(response: Optional[Dict[str, Any]]) -> Optional[List[Dict[str, Any]]]:
    """The items of a Wazuh API answer that ``send_get_request`` got, or None when there is no usable answer."""
    if not response or not response.get("success"):
        return None
    data = (response.get("data") or {}).get("data")
    if not isinstance(data, dict) or not isinstance(data.get("affected_items"), list):
        return None
    return data["affected_items"]


async def fetch_rule_location(rule_id: str) -> RuleLocation:
    """
    Where the manager defines ``rule_id``.

    Raises:
        HTTPException: 502 when the manager can't be read; 404 when it has no such rule (``RuleNotFoundError``); 409
            when the rule has a definition in a built-in file (``BuiltInRuleError``), or is defined in more than one
            file: Wazuh uses the first it loads, or one marked ``overwrite="yes"``, and CoPilot doesn't tell which. A
            built-in file excluded in ossec.conf counts too: Wazuh's API marks every file of an excluded name
            ``disabled`` (4.14.7), so it can't tell which one is loaded. The API also lists a rule file only up to 10
            seconds after it is created (its cache of rule file names, ``wazuh.rbac.utils.RESOURCES_CACHE``).
    """
    response = await send_get_request(endpoint="/rules", params={"rule_ids": rule_id})
    items = _affected_items(response)
    locations = [
        RuleLocation(rule_id=rule_id, filename=item.get("filename"), relative_dirname=item.get("relative_dirname")) for item in items or []
    ]
    if items is None or any(not loc.filename or not loc.relative_dirname for loc in locations):
        logger.error(f"Reading rule {rule_id} from the Wazuh manager failed: {(response or {}).get('message', 'no answer')}")
        raise HTTPException(status_code=502, detail=f"Could not read rule {rule_id} from the Wazuh manager.")
    if not locations:
        raise RuleNotFoundError(rule_id)
    for location in locations:
        if location.built_in:
            raise BuiltInRuleError(location)
    if len(locations) > 1:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Rule {rule_id} is defined in more than one file ({', '.join(loc.path for loc in locations)}), and CoPilot "
                "can't tell which one Wazuh uses, so it changes none of them."
            ),
        )
    return locations[0]


async def fetch_file_content(location: RuleLocation) -> Any:
    """
    The rule file that holds ``location``'s rule, as the manager's API reads it (its ``group`` blocks).

    Raises:
        HTTPException: 502 when the manager can't be read; 404 when it has no such file.
    """
    response = await send_get_request(
        endpoint=f"/rules/files/{location.filename}",
        params={"relative_dirname": location.relative_dirname},
    )
    items = _affected_items(response)
    if items is None:
        logger.error(f"Reading {location.path} from the Wazuh manager failed: {(response or {}).get('message', 'no answer')}")
        raise HTTPException(status_code=502, detail=f"Could not read {location.path} from the Wazuh manager.")
    if not items or "group" not in items[0]:
        raise HTTPException(
            status_code=404,
            detail=f"File {location.path} not found. Make sure the file name is correct within the Wazuh Manager.",
        )
    return items[0]["group"]


async def set_rule_level(
    file_content: Any,
    rule_id: str,
    new_level: str,
) -> Tuple[str, Any]:
    """
    Sets the level of a rule identified by its ID in the given file content.

    Args:
        file_content (Any): The content of the file containing the rules.
        rule_id (str): The ID of the rule to set the level for.
        new_level (str): The new level to set for the rule.

    Returns:
        Tuple[str, Any]: A tuple containing the previous level of the rule and the modified file content.
    """
    previous_level = None
    try:
        if isinstance(file_content, dict):
            file_content = [file_content]
        for group_block in file_content:
            rule_block = group_block.get("rule", None)
            if rule_block:
                if isinstance(rule_block, dict):
                    rule_block = [rule_block]
                for rule in rule_block:
                    if rule["@id"] == rule_id:
                        previous_level = rule["@level"]
                        rule["@level"] = new_level
                        break
    except (KeyError, TypeError) as e:
        raise HTTPException(status_code=500, detail=f"Failed to set rule level: {e}")
    return previous_level, file_content


async def convert_to_xml(
    updated_file_content: Union[Dict[str, str], List[Dict[str, str]]],
) -> str:
    """
    Converts the updated file content to XML format.

    Args:
        updated_file_content (Union[Dict[str, str], List[Dict[str, str]]]): The updated file content.

    Returns:
        str: The XML content.

    Raises:
        HTTPException: If there is an error converting to XML.
    """
    xml_content_list = []
    try:
        for group in updated_file_content:
            xml_dict = {"group": group}
            xml_content = xmltodict.unparse(xml_dict, pretty=True)
            xml_content = xml_content.replace(
                '<?xml version="1.0" encoding="utf-8"?>',
                "",
            )
            xml_content_list.append(xml_content)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to convert to XML: {e}")
    xml_content = "\n".join(xml_content_list)
    xml_content = xml_content.strip()
    return xml_content


async def upload_updated_rule(location: RuleLocation, xml_content: str) -> Dict[str, Any]:
    """
    Writes the rule file back where it is (``relative_dirname``: without it the API writes ``etc/rules``). The API takes a
    rule file only as ``application/octet-stream`` (JSON was a 415) and only from Wazuh 4.6 on with ``relative_dirname``.

    Raises:
        HTTPException: 502 when the manager doesn't accept the file, with its reason when it gives one.
    """
    response = await send_put_request(
        endpoint=f"/rules/files/{location.filename}",
        data=xml_content.encode("utf-8"),
        params={"overwrite": "true", "relative_dirname": location.relative_dirname},
        binary_data=True,
    )
    data = ((response or {}).get("data") or {}).get("data") or {}
    if response and response.get("success") and data.get("total_affected_items"):
        logger.info(f"Uploaded {location.path} to the Wazuh manager")
        return response
    # Wazuh's own words for a refusal; never a transport error's text, which names the manager's address.
    failed = (data.get("failed_items") or [{}])[0] or {}
    reason = ((failed.get("error") or {}).get("message") or (response or {}).get("error_detail") or "")[:300]
    logger.error(f"Uploading {location.path} to the Wazuh manager failed: {(response or {}).get('message') or reason or 'no answer'}")
    raise HTTPException(
        status_code=502,
        detail=f"The Wazuh manager did not accept the updated {location.path}." + (f" Wazuh: {reason}" if reason else ""),
    )


async def process_rule(rule, rule_action_func, ResponseModel):
    """
    Changes a rule in its file on the manager and restarts it (the whole cluster when there is one).

    Args:
        rule: The rule to be processed.
        rule_action_func: Changes the rule in the file's content; answers the rule's level before, None when not found.
        ResponseModel: The response model class.

    Returns:
        An instance of ResponseModel with the previous level, success status, and a message. The change is made even
        when the restart fails, so that is said in the message rather than raised: the rule is in its new level from
        the manager's next restart.
    """
    location = await fetch_rule_location(rule.rule_id)
    file_content = await fetch_file_content(location)
    previous_level, updated_file_content = await rule_action_func(file_content, rule.rule_id)
    if previous_level is None:
        raise HTTPException(
            status_code=502,
            detail=f"The Wazuh manager lists rule {rule.rule_id} in {location.path}, but that file has no such rule. Nothing was changed.",
        )
    xml_content = await convert_to_xml(updated_file_content)
    await upload_updated_rule(location, xml_content)
    message = f"Rule {rule.rule_id} successfully processed in file {location.path}."
    restart = await restart_wazuh_manager_service()
    if not (restart or {}).get("success"):
        logger.error(f"Wazuh manager restart after changing rule {rule.rule_id} failed: {(restart or {}).get('message', 'no answer')}")
        message += " The Wazuh manager did not restart: the change takes effect at its next restart."
    return ResponseModel(
        previous_level=previous_level,
        success=True,
        message=message,
    )


async def disable_rule(rule: RuleDisable) -> RuleDisableResponse:
    """
    Disable a rule by setting its level to "1".

    Args:
        rule (RuleDisable): The rule to be disabled.

    Returns:
        RuleDisableResponse: The response indicating the success or failure of the operation.

    Raises:
        HTTPException: 409 for a built-in rule (``BuiltInRuleError``): CoPilot doesn't change those.
    """

    async def process(fc, rid):
        return await set_rule_level(fc, rid, "1")

    return await process_rule(rule, process, RuleDisableResponse)


async def enable_rule(rule: RuleEnable, previous_level: str) -> RuleEnableResponse:
    """
    Enable a rule with the given parameters.

    Args:
        rule (RuleEnable): The rule to enable.
        previous_level (str): The previous level of the rule.

    Returns:
        RuleEnableResponse: The response indicating the success or failure of enabling the rule. A built-in rule is
        answered without writing anything: CoPilot never changes one (``disable_rule`` refuses), so nothing is to be put
        back, and the caller drops its record. So is a rule the manager lists no more (its file deleted, or the rule taken
        out of it): the re-enable job keeps its record, and an admin's request to enable it is how that record goes.
    """

    async def process(fc, rid):
        return await set_rule_level(fc, rid, previous_level)

    try:
        return await process_rule(rule, process, RuleEnableResponse)
    except BuiltInRuleError:
        return RuleEnableResponse(
            success=True,
            message=f"Rule {rule.rule_id} is defined in a built-in rule file, which CoPilot never changes: there was nothing to put back.",
        )
    except RuleNotFoundError:
        return RuleEnableResponse(
            success=True,
            message=f"The Wazuh manager lists no rule {rule.rule_id}: there was nothing to put back.",
        )


################# ! EXCLUDE RULE ! #################
async def post_to_copilot_ai_module(data: RuleExcludeRequest) -> RuleExcludeResponse:
    """
    Send a POST request to the copilot-ai-module Docker container.

    Args:
        data (CollectHuntress): The data to send to the copilot-ai-module Docker container.
    """
    logger.info(f"Sending POST request to http://copilot-ai-module/wazuh-rule-exclusion with data: {data.model_dump()}")
    # raise HTTPException(status_code=501, detail="Not Implemented Yet")
    async with httpx.AsyncClient() as client:
        data = await client.post(
            "http://copilot-ai-module/wazuh-rule-exclusion",
            json=data.model_dump(),
            timeout=120,
        )
    return RuleExcludeResponse(**data.json())
