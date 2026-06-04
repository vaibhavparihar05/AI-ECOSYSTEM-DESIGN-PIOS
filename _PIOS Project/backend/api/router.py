from fastapi import APIRouter

from backend.api.routes import auth, goals, documents, applications, analytics, users

api_router = APIRouter(prefix="")

api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(goals.router, prefix="/goals", tags=["goals"])
api_router.include_router(documents.router, prefix="/documents", tags=["documents"])
api_router.include_router(applications.router, prefix="/applications", tags=["applications"])
api_router.include_router(analytics.router, prefix="/analytics", tags=["analytics"])

