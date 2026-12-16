from fastapi import APIRouter

from app.integrations.modules.routes.acronis import module_acronis_router
from app.integrations.modules.routes.cato import module_cato_router
from app.integrations.modules.routes.duo import module_duo_router
from app.integrations.modules.routes.huntress import module_huntress_router
from app.integrations.modules.routes.mimecast import module_mimecast_router
from app.integrations.modules.routes.sap_siem import module_sap_siem_router

router = APIRouter()

router.include_router(
    module_huntress_router,
    prefix="/integrations/modules/huntress",
    tags=["Huntress"],
)

router.include_router(
    module_mimecast_router,
    prefix="/integrations/modules/mimecast",
    tags=["Mimecast"],
)

router.include_router(
    module_sap_siem_router,
    prefix="/integrations/modules/sap_siem",
    tags=["SAP SIEM"],
)

router.include_router(
    module_duo_router,
    prefix="/integrations/modules/duo",
    tags=["DUO"],
)

router.include_router(
    module_cato_router,
    prefix="/integrations/modules/cato",
    tags=["Cato"],
)

router.include_router(
    module_acronis_router,
    prefix="/integrations/modules/acronis",
    tags=["Acronis"],
)
