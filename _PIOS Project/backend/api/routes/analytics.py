from fastapi import APIRouter

router = APIRouter()


@router.get("/")
def analytics():
    return {"ok": True}

