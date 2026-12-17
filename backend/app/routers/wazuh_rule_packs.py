from fastapi import APIRouter

from app.wazuh_rule_packs.routes.wazuh_rule_packs import wazuh_rule_packs_router

# Instantiate the APIRouter
router = APIRouter()

# The SOCFortress Wazuh rule packs (#1447): the signed release and each pack against the manager
router.include_router(wazuh_rule_packs_router, prefix="/wazuh_rule_packs", tags=["Wazuh Rule Packs"])
