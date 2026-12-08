"""Uniform API errors: {"detail": {"message": ..., "stage": ..., "service": ...}} — the UI shows the stage."""
from fastapi import HTTPException

from .sources.http import SourceError


def api_error(status: int, message: str, stage: str | None = None, service: str | None = None, **extra) -> HTTPException:
    return HTTPException(status_code=status, detail={"message": message, "stage": stage, "service": service, **extra})


def from_source_error(e: SourceError, stage: str) -> HTTPException:
    return api_error(502, f"{e.service}: {e.message}", stage=stage, service=e.service)
