"""Static analysis endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Query, UploadFile
from pydantic import ValidationError

from app.api.deps import SettingsDep, StaticAnalysisServiceDep
from app.core.exceptions import InvalidSourceError, SourceTooLargeError
from app.schemas.analysis import AnalysisOptions, StaticAnalysisReport, StaticAnalysisRequest
from app.schemas.common import ErrorResponse

router = APIRouter(prefix="/analysis", tags=["analysis"])

_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    413: {"model": ErrorResponse, "description": "Source exceeds the size limit"},
    422: {"model": ErrorResponse, "description": "Invalid source or request"},
}


@router.post(
    "/static",
    response_model=StaticAnalysisReport,
    responses=_ERROR_RESPONSES,
    summary="Run static analysis on Python source code",
)
def analyze_static(
    request: StaticAnalysisRequest, service: StaticAnalysisServiceDep
) -> StaticAnalysisReport:
    """Analyse source supplied in the JSON body. The code is never executed."""
    return service.analyze(request)


@router.post(
    "/static/upload",
    response_model=StaticAnalysisReport,
    responses=_ERROR_RESPONSES,
    summary="Run static analysis on an uploaded .py file",
)
def analyze_static_upload(
    file: Annotated[UploadFile, File(description="A UTF-8 encoded Python source file.")],
    service: StaticAnalysisServiceDep,
    settings: SettingsDep,
    enable_ruff: Annotated[bool | None, Query()] = None,
    enable_pylint: Annotated[bool | None, Query()] = None,
) -> StaticAnalysisReport:
    """Analyse an uploaded file. Reads at most ``max_source_bytes + 1`` bytes."""
    raw = file.file.read(settings.max_source_bytes + 1)
    if len(raw) > settings.max_source_bytes:
        raise SourceTooLargeError(
            f"Uploaded file exceeds the limit of {settings.max_source_bytes} bytes."
        )
    try:
        source = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InvalidSourceError("Uploaded file is not valid UTF-8 text.") from exc
    try:
        request = StaticAnalysisRequest(
            filename=file.filename or "upload.py",
            source_code=source,
            options=AnalysisOptions(enable_ruff=enable_ruff, enable_pylint=enable_pylint),
        )
    except ValidationError as exc:
        reasons = "; ".join(str(err["msg"]) for err in exc.errors())
        raise InvalidSourceError(reasons) from exc
    return service.analyze(request)
