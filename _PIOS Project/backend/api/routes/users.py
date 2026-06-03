from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.db.session import SessionLocal

router = APIRouter()


def get_db():
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("/")
def me(db: Session = Depends(get_db)):
    # placeholder; single-user for v1.0
    return {"ok": True}

