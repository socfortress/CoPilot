from fastapi import APIRouter

from app.agents.asset_context.routes.asset_context import asset_context_router
from app.agents.asset_context.routes.criticality_rules import criticality_rules_router
from app.agents.routes.agents import agents_router
from app.agents.sca.routes.sca import sca_router
from app.agents.vulnerabilities.routes.vulnerabilities import vulnerabilities_router
from app.agents.wazuh.syscollector.routes.packages import packages_router

# Instantiate the APIRouter
router = APIRouter()

# Include the Wazuh Manager related routes
router.include_router(agents_router, prefix="/agents", tags=["agents"])
# After the agents routes, so none of its paths can shadow one of theirs (#1410).
router.include_router(asset_context_router, prefix="/agents", tags=["agents"])
router.include_router(criticality_rules_router, prefix="/criticality_rules", tags=["agents"])
router.include_router(vulnerabilities_router, prefix="/vulnerabilities", tags=["vulnerabilities"])
router.include_router(sca_router, prefix="/sca", tags=["sca"])
router.include_router(packages_router, prefix="/syscollector", tags=["syscollector"])
