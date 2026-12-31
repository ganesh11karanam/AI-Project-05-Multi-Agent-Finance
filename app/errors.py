# Developer: Ganesh Karanam
# Code owner: Ganesh Karanam
# Attribution date: 2026-12-27

import logging
from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class DomainError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 422, details: Optional[dict[str, Any]] = None):
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: DomainError):
        logger.info("domain_error", extra={"error_code": exc.code, "path": request.url.path, "correlation_id": request.headers.get("X-Correlation-ID")})
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
        return JSONResponse(status_code=exc.status_code, headers=headers, content={"error": {"code": exc.code, "message": exc.message, "details": exc.details, "correlation_id": request.headers.get("X-Correlation-ID")}})

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content=jsonable_encoder({"error": {"code": "REQUEST_VALIDATION_ERROR", "message": "Request validation failed.", "details": exc.errors(), "correlation_id": request.headers.get("X-Correlation-ID")}}))

    @app.exception_handler(Exception)
    async def unexpected_error_handler(request: Request, exc: Exception):
        logger.exception("unhandled_request_error", extra={"path": request.url.path, "correlation_id": request.headers.get("X-Correlation-ID")})
        return JSONResponse(status_code=500, content={"error": {"code": "INTERNAL_ERROR", "message": "An unexpected error occurred.", "details": {}, "correlation_id": request.headers.get("X-Correlation-ID")}})
