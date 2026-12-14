from fastapi import APIRouter

from app.integrations.acronis.routes.provision import (
    integration_acronis_provision_scheduler_router,
)

router = APIRouter()

router.include_router(
    integration_acronis_provision_scheduler_router,
    prefix="/acronis",
    tags=["acronis"],
)
