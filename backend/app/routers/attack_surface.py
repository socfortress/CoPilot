from fastapi import APIRouter

from app.attack_surface.routes.attack_surface import attack_surface_router

# External attack surface scanning (#1468)
router = APIRouter()

router.include_router(attack_surface_router, prefix="/attack_surface", tags=["attack surface"])
