from fastapi import APIRouter

from app.correlation.routes.correlation import correlation_router

# Instantiate the APIRouter
router = APIRouter()

# Include the correlation engine read routes
router.include_router(correlation_router, prefix="/correlation", tags=["Correlation Engine"])
