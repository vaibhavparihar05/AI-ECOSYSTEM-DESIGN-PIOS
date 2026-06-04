from fastapi import APIRouter

router = APIRouter()


@router.get("/", tags=["documents"])
def list_documents():
    return []

