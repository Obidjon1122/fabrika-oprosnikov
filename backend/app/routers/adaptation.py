"""Adaptation panel API: current parameters, history of changes, reset."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import adaptation
from ..db import get_db
from ..errors import api_error

router = APIRouter(prefix="/api", tags=["adaptation"])


@router.get("/adaptation")
def get_adaptation(db: Session = Depends(get_db)):
    return adaptation.overview(db)


class ResetIn(BaseModel):
    scope: str = "all"


@router.post("/adaptation/reset")
def reset(body: ResetIn, db: Session = Depends(get_db)):
    if body.scope not in adaptation.RESET_SCOPES:
        raise api_error(400, f"Неизвестная область сброса: {body.scope}")
    counts = adaptation.reset(db, body.scope)
    return {"reset": counts, **adaptation.overview(db)}
