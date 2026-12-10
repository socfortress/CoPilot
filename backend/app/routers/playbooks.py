from fastapi import APIRouter

from app.playbooks.routes.playbooks import playbooks_router

# Instantiate the APIRouter
router = APIRouter()

# Include the response-playbook builder routes
router.include_router(playbooks_router, prefix="/playbooks", tags=["Response Playbooks"])
