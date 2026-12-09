from app.playbooks.routes.playbooks import playbooks_router
from fastapi import APIRouter

# Instantiate the APIRouter
router = APIRouter()

# Include the response-playbook builder routes
router.include_router(playbooks_router, prefix="/playbooks", tags=["Response Playbooks"])
